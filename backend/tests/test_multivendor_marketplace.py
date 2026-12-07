"""Comprehensive multi-vendor COD marketplace automated tests covering all 20 required scenarios."""

from __future__ import annotations

from decimal import Decimal
import os
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.middleware.auth import auth_rate_limiter, checkout_rate_limiter  # noqa: E402
from app.models import Inventory, InventoryMovement, SellerLedgerEntry  # noqa: E402
from app.utils.seed import seed_database  # noqa: E402


@pytest.fixture()
def mv_env():
    """Isolated DB with full multi-vendor seed data."""
    test_db_url = os.environ.get("TEST_DATABASE_URL")
    if test_db_url:
        engine = create_engine(test_db_url, pool_pre_ping=True)
    else:
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_connection, _):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        seed_database(db)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    auth_rate_limiter.reset()
    checkout_rate_limiter.reset()

    with TestClient(fastapi_app) as client:
        yield client, SessionLocal

    fastapi_app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _login(client: TestClient, email: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_01_to_05_buyer_seller_registration_approval_and_product_approval(mv_env) -> None:
    """Scenarios 1-5: Buyer reg, Seller reg, unapproved seller blocked, Seller approval, Product creation & approval."""
    client, _ = mv_env
    admin_headers = _auth(_login(client, "admin@novamart.com", "Admin@12345"))

    # 1. Buyer registration
    buyer_reg = client.post(
        "/api/auth/register",
        json={"full_name": "Maya Buyer", "email": "maya@example.com", "password": "Password@123"},
    )
    assert buyer_reg.status_code == 201
    assert buyer_reg.json()["user"]["role"] == "customer"

    # 2. Seller registration
    seller_reg = client.post(
        "/api/sellers/register",
        json={
            "full_name": "Liam Vendor",
            "email": "liam@vendor.com",
            "phone": "+1-555-8800",
            "password": "Password@123",
            "business_name": "Liam Crafts LLC",
            "business_type": "company",
            "business_address": "101 Craft Way",
            "city": "Denver",
            "store_name": "Liam Artisan Studio",
            "delivery_mode_preference": "hybrid",
        },
    )
    assert seller_reg.status_code == 201, seller_reg.text
    seller_id = seller_reg.json()["seller"]["id"]
    assert seller_reg.json()["seller"]["status"] == "pending"
    seller_headers = _auth(seller_reg.json()["auth"]["access_token"])

    # Unapproved seller CANNOT create products
    cats = client.get("/api/categories").json()
    cat_id = cats[0]["id"]
    blocked_prod = client.post(
        "/api/seller/products",
        json={"category_id": cat_id, "name": "Draft Item", "sku": "LIAM-001", "price": "50.00", "stock_quantity": 10},
        headers=seller_headers,
    )
    assert blocked_prod.status_code == 403

    # Upload KYC doc
    doc = client.post(
        "/api/sellers/me/documents",
        data={"document_type": "business_license"},
        files={"file": ("license.pdf", b"%PDF-1.4 sample", "application/pdf")},
        headers=seller_headers,
    )
    assert doc.status_code == 201

    # 3. Admin approves seller
    approve = client.post(f"/api/admin/sellers/{seller_id}/approve", json={}, headers=admin_headers)
    assert approve.status_code == 200
    assert approve.json()["status"] == "approved"
    assert approve.json()["store"]["is_active"] is True

    # 4. Approved seller creates product (starts pending approval)
    created_prod = client.post(
        "/api/seller/products",
        json={
            "category_id": cat_id,
            "name": "Handcrafted Leather Wallet",
            "sku": "LIAM-001",
            "price": "60.00",
            "stock_quantity": 15,
            "delivery_mode": "seller",
        },
        headers=seller_headers,
    )
    assert created_prod.status_code == 201, created_prod.text
    prod_id = created_prod.json()["id"]
    assert created_prod.json()["approval_status"] == "pending"

    # Pending product is NOT visible on public storefront yet
    assert client.get(f"/api/products/{prod_id}").status_code == 404

    # 5. Admin approves product -> now visible on storefront
    prod_approve = client.post(f"/api/admin/products/{prod_id}/approve", headers=admin_headers)
    assert prod_approve.status_code == 200
    assert prod_approve.json()["approval_status"] == "approved"
    assert client.get(f"/api/products/{prod_id}").status_code == 200


def test_06_to_16_multivendor_cart_splitting_hybrid_delivery_cod_reconciliation_commission_settlement(mv_env) -> None:
    """Scenarios 6-16: Multi-seller cart, COD-only checkout, parent+seller split, inventory reservation,
    platform delivery, seller delivery, COD collection, handover with variance, reconciliation, commission,
    append-only seller ledger, and settlement payout."""
    client, SessionLocal = mv_env
    buyer_headers = _auth(_login(client, "customer@novamart.com", "Customer@12345"))
    admin_headers = _auth(_login(client, "admin@novamart.com", "Admin@12345"))
    seller1_headers = _auth(_login(client, "seller@novamart.com", "Seller@12345"))
    seller2_headers = _auth(_login(client, "seller2@novamart.com", "Seller@12345"))
    delivery_headers = _auth(_login(client, "delivery@novamart.com", "Delivery@12345"))

    # Find one non-variant product from Seller 1 (Solstice Lamp, $74) and one from Seller 2 (Precision Trimmer, $54)
    p1 = client.get("/api/products/search?q=Solstice").json()["items"][0]
    p2 = client.get("/api/products/search?q=Precision Titanium").json()["items"][0]
    assert p1["seller_id"] != p2["seller_id"]
    p1_initial = p1["available_stock"]
    p2_initial = p2["available_stock"]

    # 6. Multi-seller cart
    assert client.post("/api/cart/items", json={"product_id": p1["id"], "quantity": 1}, headers=buyer_headers).status_code == 201
    cart_resp = client.post("/api/cart/items", json={"product_id": p2["id"], "quantity": 2}, headers=buyer_headers)
    assert cart_resp.status_code == 201
    cart = cart_resp.json()
    assert len(cart["seller_groups"]) == 2

    # Non-COD payment method is rejected
    bad_pay = client.post(
        "/api/orders",
        json={
            "customer_name": "Alex Morgan",
            "customer_email": "customer@novamart.com",
            "customer_phone": "+1-555-0142",
            "shipping_address": "742 Evergreen Terrace",
            "shipping_city": "Austin",
            "shipping_postal_code": "78701",
            "payment_method": "card",
        },
        headers=buyer_headers,
    )
    assert bad_pay.status_code == 400

    # 7-10. Multi-vendor COD checkout with hybrid preferences (Seller 1 = platform, Seller 2 = seller)
    checkout = client.post(
        "/api/orders",
        json={
            "customer_name": "Alex Morgan",
            "customer_email": "customer@novamart.com",
            "customer_phone": "+1-555-0142",
            "shipping_address": "742 Evergreen Terrace",
            "shipping_city": "Austin",
            "shipping_postal_code": "78701",
            "payment_method": "cod",
            "delivery_preferences": {
                str(p1["seller_id"]): "platform",
                str(p2["seller_id"]): "seller",
            },
        },
        headers=buyer_headers,
    )
    assert checkout.status_code == 201, checkout.text
    order = checkout.json()
    assert len(order["seller_orders"]) == 2
    so1 = next(s for s in order["seller_orders"] if s["seller_id"] == p1["seller_id"])
    so2 = next(s for s in order["seller_orders"] if s["seller_id"] == p2["seller_id"])
    assert so1["delivery_mode"] == "platform"
    assert so2["delivery_mode"] == "seller"
    assert Decimal(so1["cod_amount"]) + Decimal(so2["cod_amount"]) == Decimal(order["total_amount"])

    # Verify inventory reserved (and InventoryMovement logged)
    with SessionLocal() as db:
        inv1 = db.scalar(select(Inventory).where(Inventory.product_id == p1["id"]))
        assert inv1.reserved_quantity == 1
        assert inv1.quantity - inv1.reserved_quantity == p1_initial - 1
        mv_count = db.query(InventoryMovement).filter(InventoryMovement.movement_type == "reserve").count()
        assert mv_count == 2

    # Each seller ONLY sees their own seller order
    s1_orders = client.get("/api/seller/orders", headers=seller1_headers).json()
    s2_orders = client.get("/api/seller/orders", headers=seller2_headers).json()
    assert [o["id"] for o in s1_orders] == [so1["id"]]
    assert [o["id"] for o in s2_orders] == [so2["id"]]

    # 11. Platform Delivery flow for Seller 1
    agents = client.get("/api/admin/delivery/agents", headers=admin_headers).json()
    partners = client.get("/api/admin/delivery/partners", headers=admin_headers).json()
    shp1_id = so1["shipments"][0]["id"]
    assign = client.post(
        f"/api/admin/shipments/{shp1_id}/assign",
        json={"delivery_partner_id": partners[0]["id"], "delivery_agent_id": agents[0]["id"]},
        headers=admin_headers,
    )
    assert assign.status_code == 200
    assert assign.json()["status"] == "assigned"

    # Delivery staff picks up & delivers
    assert client.patch(f"/api/delivery/shipments/{shp1_id}/status", json={"status": "picked_up"}, headers=delivery_headers).status_code == 200
    deliv1 = client.patch(f"/api/delivery/shipments/{shp1_id}/status", json={"status": "delivered", "recipient_name": "Alex Morgan"}, headers=delivery_headers)
    assert deliv1.status_code == 200
    assert deliv1.json()["status"] == "delivered"

    # CRITICAL: Delivery does NOT mark COD collected or financially settled!
    so1_after_deliv = client.get(f"/api/seller/orders/{so1['id']}", headers=seller1_headers).json()
    assert so1_after_deliv["status"] == "delivered"
    assert so1_after_deliv["payment_collection_status"] == "pending"
    assert so1_after_deliv["settlement_status"] == "unsettled"

    # 12. Seller-Managed Delivery flow for Seller 2
    ship2 = client.post(
        f"/api/seller/orders/{so2['id']}/ship",
        json={"courier_name": "Apex Local Riders", "tracking_number": "APX-5501"},
        headers=seller2_headers,
    )
    assert ship2.status_code == 200
    assert ship2.json()["status"] == "shipped"
    deliv2 = client.post(f"/api/seller/orders/{so2['id']}/deliver", json={"recipient_name": "Alex Morgan"}, headers=seller2_headers)
    assert deliv2.status_code == 200
    assert deliv2.json()["status"] == "delivered"

    # 13. COD Collection (Platform delivery agent for SO1, Seller courier for SO2)
    cod1 = client.post(
        f"/api/delivery/shipments/{shp1_id}/cod-collect",
        json={"collected_amount": so1["cod_amount"]},
        headers=delivery_headers,
    )
    assert cod1.status_code == 200
    cod1_id = cod1.json()["cod_collection_id"]

    cod2 = client.post(
        f"/api/seller/orders/{so2['id']}/cod-collect",
        json={"collected_amount": so2["cod_amount"]},
        headers=seller2_headers,
    )
    assert cod2.status_code == 200
    cod2_id = cod2.json()["cod_collection_id"]

    # 14. Cash Handover (simulate $1.00 shortage variance recorded!)
    shortage_amt = str(Decimal(so1["cod_amount"]) - Decimal("1.00"))
    hnd = client.post(
        "/api/cod/handovers",
        json={"cod_collection_ids": [cod1_id], "handed_over_amount": shortage_amt, "notes": "Shortage of $1.00"},
        headers=delivery_headers,
    )
    assert hnd.status_code == 201
    assert hnd.json()["variance_amount"] == "-1.00"
    assert client.post(f"/api/admin/cod/handovers/{hnd.json()['id']}/verify", headers=admin_headers).status_code == 200

    # 15. Cash Reconciliation -> appends immutable ledger entries (credit COD sale + debit 10% commission)
    rec1 = client.post(f"/api/admin/cod/reconcile/{cod1_id}", json={}, headers=admin_headers)
    assert rec1.status_code == 200
    assert rec1.json()["status"] == "reconciled"
    rec2 = client.post(f"/api/admin/cod/reconcile/{cod2_id}", json={}, headers=admin_headers)
    assert rec2.status_code == 200

    # Verify append-only seller ledger & commission calculation
    ledger1 = client.get("/api/seller/ledger", headers=seller1_headers).json()
    assert Decimal(ledger1["current_balance"]) == Decimal(so1["seller_net_amount"])
    assert len(ledger1["entries"]) == 2  # credit_cod_sale + debit_commission

    # 16. Seller Settlement & Payout
    stl = client.post(
        "/api/admin/settlements",
        json={"seller_id": p1["seller_id"], "payout_method": "bank_transfer"},
        headers=admin_headers,
    )
    assert stl.status_code == 201, stl.text
    stl_id = stl.json()["id"]
    assert stl.json()["net_payout_amount"] == so1["seller_net_amount"]

    paid = client.post(
        f"/api/admin/settlements/{stl_id}/pay",
        json={"payout_reference": "WIRE-2026-991"},
        headers=admin_headers,
    )
    assert paid.status_code == 200
    assert paid.json()["status"] == "paid"

    # Ledger now has 3 entries and balance is 0.00!
    ledger1_after = client.get("/api/seller/ledger", headers=seller1_headers).json()
    assert Decimal(ledger1_after["current_balance"]) == Decimal("0.00")
    assert len(ledger1_after["entries"]) == 3


def test_17_to_20_rbac_cross_seller_isolation_failed_delivery_and_cancellation(mv_env) -> None:
    """Scenarios 17-20: Unauthorized API access, cross-seller data isolation, failed delivery stock restore, order cancellation."""
    client, _ = mv_env
    buyer_headers = _auth(_login(client, "customer@novamart.com", "Customer@12345"))
    admin_headers = _auth(_login(client, "admin@novamart.com", "Admin@12345"))
    seller1_headers = _auth(_login(client, "seller@novamart.com", "Seller@12345"))
    seller2_headers = _auth(_login(client, "seller2@novamart.com", "Seller@12345"))
    delivery_headers = _auth(_login(client, "delivery@novamart.com", "Delivery@12345"))
    support_headers = _auth(_login(client, "support@novamart.com", "Support@12345"))

    # 17. Unauthorized API access across roles
    assert client.get("/api/admin/sellers", headers=buyer_headers).status_code == 403
    assert client.get("/api/admin/sellers", headers=seller1_headers).status_code == 403
    assert client.get("/api/admin/cod/collections", headers=delivery_headers).status_code == 403
    assert client.get("/api/admin/settlements", headers=support_headers).status_code == 403
    assert client.get("/api/cart", headers=seller1_headers).status_code == 403
    assert client.get("/api/cart", headers=delivery_headers).status_code == 403
    assert client.get("/api/cart", headers=support_headers).status_code == 403

    # 18. Cross-seller data access prevention
    s1_products = client.get("/api/seller/products", headers=seller1_headers).json()
    s1_prod_id = s1_products[0]["id"]
    assert client.get(f"/api/seller/products/{s1_prod_id}", headers=seller2_headers).status_code == 403
    assert client.put(f"/api/seller/products/{s1_prod_id}", json={"price": "1.00"}, headers=seller2_headers).status_code == 403
    assert client.delete(f"/api/seller/products/{s1_prod_id}", headers=seller2_headers).status_code == 403

    s1_inv = client.get("/api/seller/inventory", headers=seller1_headers).json()[0]
    assert client.patch(f"/api/seller/inventory/{s1_inv['id']}", json={"quantity": 999}, headers=seller2_headers).status_code == 403

    # 19. Failed delivery restores inventory
    trimmer = client.get("/api/products/search?q=Precision Titanium").json()["items"][0]
    orig_stock = trimmer["available_stock"]
    client.post("/api/cart/items", json={"product_id": trimmer["id"], "quantity": 2}, headers=buyer_headers)
    order_fail = client.post(
        "/api/orders",
        json={
            "customer_name": "Alex Morgan",
            "customer_email": "customer@novamart.com",
            "customer_phone": "+1-555-0142",
            "shipping_address": "742 Evergreen Terrace",
            "shipping_city": "Austin",
            "shipping_postal_code": "78701",
            "payment_method": "cod",
            "delivery_preferences": {str(trimmer["seller_id"]): "seller"},
        },
        headers=buyer_headers,
    ).json()
    so_fail = order_fail["seller_orders"][0]
    assert client.get(f"/api/products/{trimmer['id']}").json()["available_stock"] == orig_stock - 2

    # Seller 1 cannot access Seller 2's order!
    assert client.get(f"/api/seller/orders/{so_fail['id']}", headers=seller1_headers).status_code == 403

    # Seller 2 ships, then marks delivery failed -> stock fully restored!
    assert client.post(f"/api/seller/orders/{so_fail['id']}/ship", json={"courier_name": "Local", "tracking_number": "FAIL-1"}, headers=seller2_headers).status_code == 200
    failed = client.post(f"/api/seller/orders/{so_fail['id']}/fail-delivery", json={"reason": "Customer refused parcel"}, headers=seller2_headers)
    assert failed.status_code == 200
    assert failed.json()["status"] == "delivery_failed"
    assert client.get(f"/api/products/{trimmer['id']}").json()["available_stock"] == orig_stock

    # 20. Order cancellation releases reserved inventory
    lamp = client.get("/api/products/search?q=Solstice").json()["items"][0]
    lamp_stock = lamp["available_stock"]
    client.post("/api/cart/items", json={"product_id": lamp["id"], "quantity": 3}, headers=buyer_headers)
    order_cancel = client.post(
        "/api/orders",
        json={
            "customer_name": "Alex Morgan",
            "customer_email": "customer@novamart.com",
            "customer_phone": "+1-555-0142",
            "shipping_address": "742 Evergreen Terrace",
            "shipping_city": "Austin",
            "shipping_postal_code": "78701",
            "payment_method": "cod",
        },
        headers=buyer_headers,
    ).json()
    assert client.get(f"/api/products/{lamp['id']}").json()["available_stock"] == lamp_stock - 3
    cancelled = client.post(f"/api/orders/{order_cancel['id']}/cancel", headers=buyer_headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert client.get(f"/api/products/{lamp['id']}").json()["available_stock"] == lamp_stock

    # Bonus: Support Ticket + Escalation + Seller Staff + Audit Logs verification
    tkt = client.post(
        "/api/support/tickets",
        json={"subject": "COD receipt question", "message": "Need duplicate receipt", "order_id": order_cancel["id"]},
        headers=buyer_headers,
    )
    assert tkt.status_code == 201
    tkt_id = tkt.json()["id"]
    esc = client.patch(
        f"/api/support/tickets/{tkt_id}",
        json={"is_escalated": True, "escalation_reason": "Billing inquiry"},
        headers=support_headers,
    )
    assert esc.status_code == 200
    assert esc.json()["status"] == "escalated"

    logs = client.get("/api/rbac/audit-logs", headers=admin_headers)
    assert logs.status_code == 200
    assert len(logs.json()) >= 5
