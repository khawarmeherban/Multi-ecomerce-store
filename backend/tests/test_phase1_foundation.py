"""Phase 1 foundation verification tests (models, constraints, Alembic, and FastAPI app)."""

from pathlib import Path
import sys

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import Numeric

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import Base  # noqa: E402
import app.models  # noqa: E402, F401
from app.main import app  # noqa: E402
from app.utils.security import hash_password, verify_password  # noqa: E402

REQUIRED_TABLES = {
    "users",
    "roles",
    "categories",
    "products",
    "product_images",
    "product_variants",
    "inventory",
    "carts",
    "cart_items",
    "wishlists",
    "wishlist_items",
    "addresses",
    "orders",
    "order_items",
    "payments",
    "coupons",
    "product_reviews",
    "shipping_methods",
}


def test_all_18_tables_registered() -> None:
    """Verify all 18 original tables plus multi-vendor marketplace tables exist in SQLAlchemy metadata."""
    registered = set(Base.metadata.tables.keys())
    assert REQUIRED_TABLES.issubset(registered)
    assert {
        "permissions",
        "role_permissions",
        "user_roles",
        "sellers",
        "stores",
        "seller_orders",
        "shipments",
        "cod_collections",
        "cash_handovers",
        "commission_rules",
        "seller_ledger_entries",
        "seller_settlements",
        "support_tickets",
        "audit_logs",
    }.issubset(registered)


def test_monetary_columns_use_numeric() -> None:
    """Verify monetary fields use DECIMAL/NUMERIC rather than floating-point types."""
    products_table = Base.metadata.tables["products"]
    orders_table = Base.metadata.tables["orders"]
    order_items_table = Base.metadata.tables["order_items"]

    assert isinstance(products_table.c.price.type, Numeric)
    assert isinstance(products_table.c.discount_price.type, Numeric)
    assert isinstance(orders_table.c.subtotal.type, Numeric)
    assert isinstance(orders_table.c.total_amount.type, Numeric)
    assert isinstance(order_items_table.c.unit_price.type, Numeric)
    assert isinstance(order_items_table.c.line_total.type, Numeric)


def test_critical_constraints_present() -> None:
    """Verify key check constraints and foreign keys exist."""
    inventory_table = Base.metadata.tables["inventory"]
    check_names = {c.name for c in inventory_table.constraints if c.name}
    assert any("quantity_non_negative" in name for name in check_names)
    assert any("reserved_lte_quantity" in name for name in check_names)

    orders_table = Base.metadata.tables["orders"]
    fk_targets = {fk.column.table.name for fk in orders_table.foreign_keys}
    assert {"users", "addresses", "shipping_methods", "coupons"}.issubset(fk_targets)


def test_password_hashing_and_verification() -> None:
    """Verify bcrypt hashing never stores plaintext and validates correctly."""
    secret = "StrongPass!2026"
    hashed = hash_password(secret)
    assert hashed != secret
    assert hashed.startswith("$2")
    assert verify_password(secret, hashed) is True
    assert verify_password("WrongPass", hashed) is False


def test_alembic_revision_graph() -> None:
    """Verify Alembic configuration and latest migration script load cleanly."""
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    script = ScriptDirectory.from_config(alembic_cfg)
    heads = script.get_heads()
    assert heads == ["20261207_0003"]


def test_fastapi_root_endpoint() -> None:
    """Verify FastAPI app boots and serves root metadata."""
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    payload = response.json()
    assert payload["health_url"] == "/health"
    assert payload["docs_url"] == "/docs"
