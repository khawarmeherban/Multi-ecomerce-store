"""Phase 5 comprehensive security, edge-case, and transactional integrity tests."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app.config import get_settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.middleware.auth import auth_rate_limiter, checkout_rate_limiter  # noqa: E402
from app.models import Coupon, Inventory, Product  # noqa: E402
from app.utils.seed import seed_database  # noqa: E402


@pytest.fixture()
def test_env():
    """Provision an isolated database seeded with initial data."""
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
        def _enable_sqlite_fk(dbapi_connection, _):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

    with TestingSessionLocal() as seed_db:
        seed_database(seed_db)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    auth_rate_limiter.reset()
    checkout_rate_limiter.reset()

    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal

    fastapi_app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_jwt_tampering_expiration_and_rate_limiting(test_env) -> None:
    client, _ = test_env
    settings = get_settings()

    # Tampered token
    bad = client.get("/api/auth/me", headers=_auth("not.a.valid.jwt"))
    assert bad.status_code == 401

    # Expired token
    expired_payload = {
        "sub": "2",
        "role": "customer",
        "iat": datetime.now(timezone.utc) - timedelta(hours=2),
        "exp": datetime.now(timezone.utc) - timedelta(hours=1),
    }
    expired_token = jwt.encode(expired_payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    exp_resp = client.get("/api/auth/me", headers=_auth(expired_token))
    assert exp_resp.status_code == 401

    # Rate limit triggers after 25 attempts on /api/auth/login
    for _ in range(25):
        r = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
        assert r.status_code == 401
    limited = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert limited.status_code == 429


def test_rbac_blocks_customer_across_all_admin_routes(test_env) -> None:
    client, _ = test_env
    cust_token = _login(client, "customer@novamart.com", "Customer@12345")
    headers = _auth(cust_token)

    admin_checks = [
        ("GET", "/api/admin/dashboard"),
        ("GET", "/api/admin/reports"),
        ("GET", "/api/admin/categories"),
        ("POST", "/api/admin/categories"),
        ("GET", "/api/admin/products"),
        ("POST", "/api/admin/products"),
        ("GET", "/api/admin/inventory"),
        ("GET", "/api/admin/orders"),
        ("GET", "/api/admin/customers"),
        ("GET", "/api/admin/coupons"),
        ("GET", "/api/admin/reviews"),
    ]
    for method, path in admin_checks:
        resp = client.request(method, path, headers=headers)
        assert resp.status_code == 403, f"Expected 403 for {method} {path}, got {resp.status_code}"


def test_idor_address_and_sqli_and_upload_validation(test_env) -> None:
    client, _ = test_env
    cust_a_token = _login(client, "customer@novamart.com", "Customer@12345")
    cust_b_reg = client.post(
        "/api/auth/register",
        json={"full_name": "Bob Buyer", "email": "bob@example.com", "password": "Password@123"},
    )
    cust_b_token = cust_b_reg.json()["access_token"]

    # Customer A's address cannot be edited or deleted by Customer B
    addr_id = client.get("/api/addresses", headers=_auth(cust_a_token)).json()[0]["id"]
    assert client.put(f"/api/addresses/{addr_id}", json={"city": "Hacked"}, headers=_auth(cust_b_token)).status_code == 404
    assert client.delete(f"/api/addresses/{addr_id}", headers=_auth(cust_b_token)).status_code == 404

    # SQL injection search string safely returns 0 results without error
    sqli = client.get("/api/products/search?q=' OR 1=1 --")
    assert sqli.status_code == 200
    assert sqli.json()["items"] == []

    # Invalid file extension rejected on admin image upload
    admin_token = _login(client, "admin@novamart.com", "Admin@12345")
    prod_id = client.get("/api/products?page_size=1").json()["items"][0]["id"]
    bad_upload = client.post(
        f"/api/admin/products/{prod_id}/images",
        files={"file": ("payload.svg", b"<svg onload=alert(1)>", "image/svg+xml")},
        headers=_auth(admin_token),
    )
    assert bad_upload.status_code == 400


def test_atomic_checkout_rollback_tamper_resistance_and_historical_price(test_env) -> None:
    client, SessionLocal = test_env
    cust_token = _login(client, "customer@novamart.com", "Customer@12345")
    admin_token = _login(client, "admin@novamart.com", "Admin@12345")

    # Select two non-variant products (ids/skus: HK-DEC-006 = $74.00, BP-GRM-008 = $54.00)
    lamp = client.get("/api/products/search?q=Solstice").json()["items"][0]
    trimmer = client.get("/api/products/search?q=Precision Titanium").json()["items"][0]
    lamp_initial_stock = lamp["available_stock"]

    client.post("/api/cart/items", json={"product_id": lamp["id"], "quantity": 1}, headers=_auth(cust_token))
    client.post("/api/cart/items", json={"product_id": trimmer["id"], "quantity": 2}, headers=_auth(cust_token))

    # Drop trimmer stock to 1 right before checkout -> whole order must fail & roll back!
    with SessionLocal() as db:
        inv = db.query(Inventory).filter(Inventory.product_id == trimmer["id"]).first()
        inv.quantity = 1
        db.commit()

    failed_order = client.post(
        "/api/orders",
        json={
            "customer_name": "Alex Morgan",
            "customer_email": "customer@novamart.com",
            "customer_phone": "+1-555-0142",
            "shipping_address": "742 Evergreen Terrace",
            "shipping_city": "Austin",
            "shipping_postal_code": "78701",
            "payment_method": "cod",
            "total_amount": "0.01",  # Tamper attempt ignored
        },
        headers=_auth(cust_token),
    )
    assert failed_order.status_code == 409

    # Verify lamp stock was NOT decremented (atomic rollback)
    lamp_after_fail = client.get(f"/api/products/{lamp['id']}").json()
    assert lamp_after_fail["available_stock"] == lamp_initial_stock

    # Fix trimmer cart quantity to 1 and place order with tampered total_amount in payload
    cart = client.get("/api/cart", headers=_auth(cust_token)).json()
    trimmer_cart_item = next(i for i in cart["items"] if i["product_id"] == trimmer["id"])
    client.put(f"/api/cart/items/{trimmer_cart_item['id']}", json={"quantity": 1}, headers=_auth(cust_token))

    placed = client.post(
        "/api/orders",
        json={
            "customer_name": "Alex Morgan",
            "customer_email": "customer@novamart.com",
            "customer_phone": "+1-555-0142",
            "shipping_address": "742 Evergreen Terrace",
            "shipping_city": "Austin",
            "shipping_postal_code": "78701",
            "payment_method": "cod",
            "total_amount": "0.01",  # Must be ignored by server
        },
        headers=_auth(cust_token),
    )
    assert placed.status_code == 201
    order_data = placed.json()
    # Lamp ($74.00) + Trimmer ($54.00) = $128.00 -> free shipping (>= $100)
    assert order_data["subtotal"] == "128.00"
    assert order_data["shipping_cost"] == "0.00"
    assert order_data["total_amount"] == "128.00"

    # Admin raises lamp price AFTER order -> historical order price must remain $74.00
    upd_price = client.put(
        f"/api/admin/products/{lamp['id']}",
        json={"price": "199.00"},
        headers=_auth(admin_token),
    )
    assert upd_price.status_code == 200
    reloaded_order = client.get(f"/api/orders/{order_data['id']}", headers=_auth(cust_token)).json()
    lamp_order_item = next(i for i in reloaded_order["items"] if i["product_id"] == lamp["id"])
    assert lamp_order_item["unit_price"] == "74.00"
    assert reloaded_order["total_amount"] == "128.00"


def test_coupon_category_and_inactive_product_edge_cases(test_env) -> None:
    client, SessionLocal = test_env
    cust_token = _login(client, "customer@novamart.com", "Customer@12345")
    admin_token = _login(client, "admin@novamart.com", "Admin@12345")

    # Add expired coupon and check rejection
    with SessionLocal() as db:
        db.add(
            Coupon(
                code="EXPIRED50",
                discount_type="fixed",
                discount_value=Decimal("50.00"),
                min_order_amount=Decimal("10.00"),
                valid_until=datetime.now(timezone.utc) - timedelta(days=1),
                is_active=True,
            )
        )
        db.commit()

    lamp = client.get("/api/products/search?q=Solstice").json()["items"][0]
    client.post("/api/cart/items", json={"product_id": lamp["id"], "quantity": 1}, headers=_auth(cust_token))

    exp_coupon = client.post("/api/cart/coupon", json={"code": "EXPIRED50"}, headers=_auth(cust_token))
    assert exp_coupon.status_code == 400

    # SAVE20 requires $150 minimum; cart is $74 -> rejected
    min_coupon = client.post("/api/cart/coupon", json={"code": "SAVE20"}, headers=_auth(cust_token))
    assert min_coupon.status_code == 400

    # Category deletion blocked when products or subcategories exist; circular parent blocked
    cats = client.get("/api/admin/categories", headers=_auth(admin_token)).json()
    electronics = next(c for c in cats if c["slug"] == "electronics")
    assert client.delete(f"/api/admin/categories/{electronics['id']}", headers=_auth(admin_token)).status_code == 409
    assert client.put(
        f"/api/admin/categories/{electronics['id']}",
        json={"parent_id": electronics["id"]},
        headers=_auth(admin_token),
    ).status_code == 400

    # Deactivated product is 404 publicly, 200 in admin detail endpoint
    client.put(f"/api/admin/products/{lamp['id']}", json={"is_active": False}, headers=_auth(admin_token))
    assert client.get(f"/api/products/{lamp['id']}").status_code == 404
    assert client.get(f"/api/admin/products/{lamp['id']}", headers=_auth(admin_token)).status_code == 200
