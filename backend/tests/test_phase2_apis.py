"""Phase 2 end-to-end API integration tests for auth, catalog, cart, wishlist, orders, and admin."""

import os
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app import main as app_main  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.middleware.auth import auth_rate_limiter, checkout_rate_limiter  # noqa: E402
from app.utils.seed import seed_database  # noqa: E402


@pytest.fixture()
def test_env():
    """Provision an isolated database seeded with initial store data and a TestClient."""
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


def _login(client: TestClient, email: str, password: str, headers: dict | None = None) -> str:
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers=headers or {},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_failure_does_not_expose_database_error(test_env, monkeypatch) -> None:
    client, _ = test_env

    def fail_health_check():
        raise RuntimeError("private database connection string")

    monkeypatch.setattr(app_main, "check_database_connection", fail_health_check)
    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unhealthy", "database": "disconnected"}
    assert "private database connection string" not in response.text


def test_auth_registration_login_profile_and_rbac(test_env) -> None:
    client, _ = test_env

    # Register new customer
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Jordan Lee",
            "email": "jordan@example.com",
            "phone": "+1-555-0199",
            "password": "Password@123",
        },
    )
    assert reg.status_code == 201
    data = reg.json()
    assert data["user"]["role"] == "customer"
    assert data["user"]["email"] == "jordan@example.com"
    customer_token = data["access_token"]

    # Duplicate email blocked
    dup = client.post(
        "/api/auth/register",
        json={
            "full_name": "Jordan Two",
            "email": "jordan@example.com",
            "password": "Password@123",
        },
    )
    assert dup.status_code == 409

    # Wrong password blocked
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "jordan@example.com", "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401

    # Profile read & update
    me = client.get("/api/auth/me", headers=_auth_header(customer_token))
    assert me.status_code == 200
    assert me.json()["full_name"] == "Jordan Lee"

    upd = client.put(
        "/api/auth/me",
        json={"full_name": "Jordan M. Lee", "phone": "+1-555-0200"},
        headers=_auth_header(customer_token),
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Jordan M. Lee"

    # Password change
    chg = client.post(
        "/api/auth/change-password",
        json={"current_password": "Password@123", "new_password": "NewPassword@456"},
        headers=_auth_header(customer_token),
    )
    assert chg.status_code == 200
    new_token = _login(client, "jordan@example.com", "NewPassword@456")
    assert new_token

    # Customer cannot access admin dashboard
    forbidden = client.get("/api/admin/dashboard", headers=_auth_header(new_token))
    assert forbidden.status_code == 403

    # Unauthenticated cannot access protected endpoints
    unauth = client.get("/api/orders")
    assert unauth.status_code == 401

    # Admin login succeeds and accesses dashboard
    admin_token = _login(client, "admin@novamart.com", "Admin@12345")
    dash = client.get("/api/admin/dashboard", headers=_auth_header(admin_token))
    assert dash.status_code == 200
    assert dash.json()["total_products"] == 12
    admin_headers = _auth_header(admin_token)
    assert client.get("/api/cart", headers=admin_headers).status_code == 403
    assert client.get("/api/wishlist", headers=admin_headers).status_code == 403
    assert client.get("/api/orders", headers=admin_headers).status_code == 403


def test_addresses_crud_and_default_switching(test_env) -> None:
    client, _ = test_env
    token = _login(client, "customer@novamart.com", "Customer@12345")
    headers = _auth_header(token)

    created = client.post(
        "/api/addresses",
        json={
            "label": "Office",
            "full_name": "Alex Morgan",
            "phone": "+1-555-0142",
            "address_line1": "100 Congress Ave",
            "city": "Austin",
            "state": "TX",
            "postal_code": "78701",
            "country": "United States",
            "is_default": True,
        },
        headers=headers,
    )
    assert created.status_code == 201
    addr_id = created.json()["id"]

    listed = client.get("/api/addresses", headers=headers)
    assert listed.status_code == 200
    defaults = [a for a in listed.json() if a["is_default"]]
    assert len(defaults) == 1
    assert defaults[0]["id"] == addr_id

    deleted = client.delete(f"/api/addresses/{addr_id}", headers=headers)
    assert deleted.status_code == 200


def test_categories_products_search_filter_sort_and_pagination(test_env) -> None:
    client, _ = test_env

    cats = client.get("/api/categories")
    assert cats.status_code == 200
    tree = cats.json()
    assert len(tree) == 6
    electronics = next(c for c in tree if c["slug"] == "electronics")
    assert electronics["product_count"] == 2
    assert len(electronics["subcategories"]) == 2
    admin_token = _login(client, "admin@novamart.com", "Admin@12345")
    admin_category_products = client.get(
        f"/api/admin/products?category_id={electronics['id']}",
        headers=_auth_header(admin_token),
    )
    assert admin_category_products.status_code == 200
    assert admin_category_products.json()["meta"]["total_items"] == 2

    # Filter by root category includes subcategory products
    cat_products = client.get(f"/api/categories/{electronics['id']}/products")
    assert cat_products.status_code == 200
    assert cat_products.json()["meta"]["total_items"] == 2

    # Search
    search_resp = client.get("/api/products/search?q=AeroSound")
    assert search_resp.status_code == 200
    items = search_resp.json()["items"]
    assert len(items) == 1
    product_id = items[0]["id"]

    # Price filter & sort
    filtered = client.get("/api/products?min_price=50&max_price=120&sort=price_asc&page=1&page_size=5")
    assert filtered.status_code == 200
    prices = [float(p["effective_price"]) for p in filtered.json()["items"]]
    assert prices == sorted(prices)
    assert all(50 <= p <= 120 for p in prices)

    # Product details & related
    detail = client.get(f"/api/products/{product_id}")
    assert detail.status_code == 200
    d_json = detail.json()
    assert len(d_json["images"]) >= 1
    assert len(d_json["variants"]) == 2

    related = client.get(f"/api/products/{product_id}/related")
    assert related.status_code == 200


def test_cart_guest_merge_coupons_and_stock_validation(test_env) -> None:
    client, _ = test_env

    # Fetch headphones product ($199.99 discounted price)
    search_resp = client.get("/api/products/search?q=AeroSound")
    product = search_resp.json()["items"][0]
    detail = client.get(f"/api/products/{product['id']}").json()
    variant = detail["variants"][0]

    # Guest adds 1 unit to session cart
    guest_headers = {"X-Session-ID": "guest-sess-abc"}
    add_guest = client.post(
        "/api/cart/items",
        json={"product_id": product["id"], "variant_id": variant["id"], "quantity": 1},
        headers=guest_headers,
    )
    assert add_guest.status_code == 201
    assert add_guest.json()["item_count"] == 1

    # Customer logs in with X-Session-ID -> merges cart
    token = _login(client, "customer@novamart.com", "Customer@12345", headers=guest_headers)
    merged_cart = client.get("/api/cart", headers=_auth_header(token)).json()
    assert merged_cart["item_count"] == 1
    cart_item_id = merged_cart["items"][0]["id"]

    # Stock limit enforced
    too_many = client.put(
        f"/api/cart/items/{cart_item_id}",
        json={"quantity": 99},
        headers=_auth_header(token),
    )
    assert too_many.status_code == 409

    # Apply WELCOME10 coupon (10% off $199.99 = $20.00; shipping free >= $100)
    coupon_resp = client.post(
        "/api/cart/coupon",
        json={"code": "welcome10"},
        headers=_auth_header(token),
    )
    assert coupon_resp.status_code == 200
    c_data = coupon_resp.json()
    assert c_data["coupon_code"] == "WELCOME10"
    assert c_data["subtotal"] == "199.99"
    assert c_data["discount_amount"] == "20.00"
    assert c_data["shipping_cost"] == "0.00"
    assert c_data["total_amount"] == "179.99"


def test_wishlist_checkout_order_isolation_and_cancellation(test_env) -> None:
    client, _ = test_env
    token = _login(client, "customer@novamart.com", "Customer@12345")
    headers = _auth_header(token)

    # Pick a product with variants
    kettle = client.get("/api/products/search?q=BaristaCraft").json()["items"][0]
    kettle_detail = client.get(f"/api/products/{kettle['id']}").json()
    variant = kettle_detail["variants"][0]
    initial_stock = variant["available_stock"]

    # Wishlist add -> move to cart
    wl = client.post(
        "/api/wishlist/items",
        json={"product_id": kettle["id"], "variant_id": variant["id"]},
        headers=headers,
    )
    assert wl.status_code == 201
    wl_item_id = wl.json()["items"][0]["id"]

    moved = client.post(f"/api/wishlist/items/{wl_item_id}/move-to-cart", headers=headers)
    assert moved.status_code == 200
    assert moved.json()["item_count"] == 1

    # Place COD order (totals computed on server)
    order_resp = client.post(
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
        headers=headers,
    )
    assert order_resp.status_code == 201, order_resp.text
    order = order_resp.json()
    assert order["status"] == "pending"
    assert order["payment_method"] == "cod"
    assert order["total_amount"] == "102.98"  # $94.99 + $7.99 shipping

    # Stock decremented
    after_order_detail = client.get(f"/api/products/{kettle['id']}").json()
    after_variant = next(v for v in after_order_detail["variants"] if v["id"] == variant["id"])
    assert after_variant["available_stock"] == initial_stock - 1

    # Cart cleared
    assert client.get("/api/cart", headers=headers).json()["item_count"] == 0

    # Verified purchase review works
    review_resp = client.post(
        f"/api/products/{kettle['id']}/reviews",
        json={"rating": 5, "title": "Fantastic kettle", "comment": "Heats quickly and pours smoothly."},
        headers=headers,
    )
    assert review_resp.status_code == 201
    assert review_resp.json()["is_verified_purchase"] is True

    # Another customer cannot read this order (IDOR check)
    other_reg = client.post(
        "/api/auth/register",
        json={"full_name": "Other Shopper", "email": "other@example.com", "password": "Password@123"},
    )
    other_token = other_reg.json()["access_token"]
    idor = client.get(f"/api/orders/{order['id']}", headers=_auth_header(other_token))
    assert idor.status_code == 403

    # Owner cancels order -> stock restored
    cancel_resp = client.post(f"/api/orders/{order['id']}/cancel", headers=headers)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    restored_detail = client.get(f"/api/products/{kettle['id']}").json()
    restored_variant = next(v for v in restored_detail["variants"] if v["id"] == variant["id"])
    assert restored_variant["available_stock"] == initial_stock


def test_checkout_idempotency_replays_existing_order_without_duplicate_stock_change(test_env) -> None:
    client, _ = test_env
    token = _login(client, "customer@novamart.com", "Customer@12345")
    headers = {
        **_auth_header(token),
        "Idempotency-Key": "checkout-session-4a2f9d",
    }
    product = client.get("/api/products/search?q=BaristaCraft").json()["items"][0]
    variant = client.get(f"/api/products/{product['id']}").json()["variants"][0]
    client.post(
        "/api/cart/items",
        json={"product_id": product["id"], "variant_id": variant["id"], "quantity": 1},
        headers=headers,
    )
    initial_stock = variant["available_stock"]
    payload = {
        "customer_name": "Alex Morgan",
        "customer_email": "customer@novamart.com",
        "customer_phone": "+1-555-0142",
        "shipping_address": "742 Evergreen Terrace",
        "shipping_city": "Austin",
        "shipping_postal_code": "78701",
        "payment_method": "cod",
    }

    first = client.post("/api/orders", json=payload, headers=headers)
    replay = client.post("/api/orders", json=payload, headers=headers)

    assert first.status_code == replay.status_code == 201
    assert first.json()["id"] == replay.json()["id"]
    assert client.get("/api/orders", headers=headers).json()["meta"]["total_items"] == 1
    after_order = client.get(f"/api/products/{product['id']}").json()
    assert next(item for item in after_order["variants"] if item["id"] == variant["id"])["available_stock"] == initial_stock - 1


def test_admin_catalog_orders_customers_coupons_and_reports(test_env) -> None:
    client, _ = test_env
    admin_token = _login(client, "admin@novamart.com", "Admin@12345")
    admin_headers = _auth_header(admin_token)

    # Create category + subcategory
    cat_resp = client.post(
        "/api/admin/categories",
        json={"name": "Books & Stationery", "description": "Notebooks and pens"},
        headers=admin_headers,
    )
    assert cat_resp.status_code == 201
    cat_id = cat_resp.json()["id"]

    # Create product with base inventory
    prod_resp = client.post(
        "/api/admin/products",
        json={
            "category_id": cat_id,
            "name": "Minimalist Hardcover Notebook",
            "sku": "BK-NB-101",
            "price": "24.00",
            "discount_price": "19.00",
            "stock_quantity": 40,
            "low_stock_threshold": 5,
        },
        headers=admin_headers,
    )
    assert prod_resp.status_code == 201
    prod_id = prod_resp.json()["id"]
    category_products = client.get(
        f"/api/admin/products?category_id={cat_id}",
        headers=admin_headers,
    )
    assert category_products.status_code == 200
    assert [product["id"] for product in category_products.json()["items"]] == [prod_id]

    # Upload product image
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    img_resp = client.post(
        f"/api/admin/products/{prod_id}/images",
        files={"file": ("thumb.png", png_bytes, "image/png")},
        data={"is_primary": "true"},
        headers=admin_headers,
    )
    assert img_resp.status_code == 201
    assert img_resp.json()["image_url"].startswith("/uploads/products/")

    # Customer places an order for the new product, admin ships & delivers it
    cust_token = _login(client, "customer@novamart.com", "Customer@12345")
    cust_headers = _auth_header(cust_token)
    client.post("/api/cart/items", json={"product_id": prod_id, "quantity": 2}, headers=cust_headers)
    ord_resp = client.post(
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
        headers=cust_headers,
    )
    order_id = ord_resp.json()["id"]

    ship_resp = client.patch(
        f"/api/admin/orders/{order_id}/status",
        json={"status": "shipped", "tracking_number": "TRK-998877"},
        headers=admin_headers,
    )
    assert ship_resp.status_code == 200
    assert ship_resp.json()["tracking_number"] == "TRK-998877"

    deliver_resp = client.patch(
        f"/api/admin/orders/{order_id}/status",
        json={"status": "delivered"},
        headers=admin_headers,
    )
    assert deliver_resp.status_code == 200
    # COD delivery does NOT auto-settle payment; payment remains pending until COD collection & reconciliation
    assert deliver_resp.json()["payment_status"] == "pending"

    # Admin reports & customers & coupons
    reports = client.get("/api/admin/reports", headers=admin_headers)
    assert reports.status_code == 200
    assert float(reports.json()["total_revenue"]) > 0

    customers = client.get("/api/admin/customers", headers=admin_headers)
    assert customers.status_code == 200
    assert len(customers.json()) >= 1
    cust_id = customers.json()[0]["id"]

    # Deactivate customer blocks login
    deact = client.patch(
        f"/api/admin/customers/{cust_id}/status",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert deact.status_code == 200
    blocked = client.post(
        "/api/auth/login",
        json={"email": "customer@novamart.com", "password": "Customer@12345"},
    )
    assert blocked.status_code == 403

    # Coupon create
    coupon = client.post(
        "/api/admin/coupons",
        json={
            "code": "FLASH15",
            "discount_type": "percentage",
            "discount_value": "15.00",
            "min_order_amount": "50.00",
        },
        headers=admin_headers,
    )
    assert coupon.status_code == 201
    assert coupon.json()["code"] == "FLASH15"
