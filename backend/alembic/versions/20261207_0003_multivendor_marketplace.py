"""Transform NovaMart into a multi-vendor COD marketplace with RBAC, sellers, hybrid delivery, COD ledger, and support.

Revision ID: 20261207_0003
Revises: 20261207_0002
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261207_0003"
down_revision: Union[str, None] = "20261207_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _ts_cols() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    # 1. RBAC: permissions, role_permissions, user_roles
    op.create_table(
        "permissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=100), nullable=False, unique=True),
        sa.Column("module", sa.String(length=50), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        *_ts_cols(),
    )
    op.create_index("ix_permissions_code", "permissions", ["code"], unique=True)
    op.create_index("ix_permissions_module", "permissions", ["module"])

    op.create_table(
        "role_permissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("roles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("permission_id", sa.Integer(), sa.ForeignKey("permissions.id", ondelete="CASCADE"), nullable=False),
        *_ts_cols(),
        sa.UniqueConstraint("role_id", "permission_id", name="uq_role_permissions_role_perm"),
    )
    op.create_index("ix_role_permissions_role_id", "role_permissions", ["role_id"])
    op.create_index("ix_role_permissions_permission_id", "role_permissions", ["permission_id"])

    op.create_table(
        "user_roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("roles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_ts_cols(),
        sa.UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_role"),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])
    op.create_index("ix_user_roles_role_id", "user_roles", ["role_id"])

    # 2. Audit logs & Notifications
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.String(length=60), nullable=True),
        sa.Column("details_json", JSON_TYPE, nullable=True),
        sa.Column("ip_address", sa.String(length=60), nullable=True),
        *_ts_cols(),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("notification_type", sa.String(length=40), server_default="info", nullable=False),
        sa.Column("link_url", sa.String(length=300), nullable=True),
        sa.Column("is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_ts_cols(),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_is_read", "notifications", ["is_read"])

    # 3. Sellers, Documents, Stores, Seller Staff
    op.create_table(
        "sellers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("business_name", sa.String(length=180), nullable=False),
        sa.Column("legal_name", sa.String(length=200), nullable=True),
        sa.Column("business_type", sa.String(length=50), server_default="individual", nullable=False),
        sa.Column("tax_id", sa.String(length=80), nullable=True),
        sa.Column("business_email", sa.String(length=255), nullable=False),
        sa.Column("business_phone", sa.String(length=30), nullable=False),
        sa.Column("business_address", sa.String(length=500), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("country", sa.String(length=100), server_default="United States", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("commission_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("delivery_mode_preference", sa.String(length=20), server_default="hybrid", nullable=False),
        *_ts_cols(),
        sa.CheckConstraint("status IN ('pending', 'under_review', 'approved', 'rejected', 'suspended')", name="ck_sellers_sellers_status_valid"),
        sa.CheckConstraint("delivery_mode_preference IN ('platform', 'seller', 'hybrid')", name="ck_sellers_sellers_delivery_mode_valid"),
        sa.CheckConstraint("commission_rate IS NULL OR (commission_rate >= 0 AND commission_rate <= 100)", name="ck_sellers_sellers_commission_rate_range"),
    )
    op.create_index("ix_sellers_user_id", "sellers", ["user_id"], unique=True)
    op.create_index("ix_sellers_business_name", "sellers", ["business_name"])
    op.create_index("ix_sellers_status", "sellers", ["status"])

    op.create_table(
        "seller_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_type", sa.String(length=60), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_url", sa.String(length=500), nullable=False),
        sa.Column("verification_status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("verification_status IN ('pending', 'approved', 'rejected')", name="ck_seller_documents_seller_documents_status_valid"),
    )
    op.create_index("ix_seller_documents_seller_id", "seller_documents", ["seller_id"])

    op.create_table(
        "stores",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("slug", sa.String(length=200), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("logo_url", sa.String(length=500), nullable=True),
        sa.Column("banner_url", sa.String(length=500), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("contact_phone", sa.String(length=30), nullable=True),
        sa.Column("pickup_address", sa.String(length=500), nullable=True),
        sa.Column("pickup_city", sa.String(length=100), nullable=True),
        sa.Column("pickup_postal_code", sa.String(length=30), nullable=True),
        sa.Column("pickup_country", sa.String(length=100), server_default="United States", nullable=False),
        sa.Column("supports_platform_delivery", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("supports_seller_delivery", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("rating_avg", sa.Numeric(3, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("total_sales", sa.Integer(), server_default=sa.text("0"), nullable=False),
        *_ts_cols(),
    )
    op.create_index("ix_stores_seller_id", "stores", ["seller_id"], unique=True)
    op.create_index("ix_stores_slug", "stores", ["slug"], unique=True)

    op.create_table(
        "seller_staff",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("staff_role", sa.String(length=40), server_default="manager", nullable=False),
        sa.Column("permissions_json", JSON_TYPE, nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_ts_cols(),
        sa.UniqueConstraint("seller_id", "user_id", name="uq_seller_staff_seller_user"),
        sa.CheckConstraint("staff_role IN ('manager', 'catalog', 'fulfillment', 'finance')", name="ck_seller_staff_seller_staff_role_valid"),
    )
    op.create_index("ix_seller_staff_user_active", "seller_staff", ["user_id", "is_active"])

    # 4. Extend categories & products
    op.add_column("categories", sa.Column("commission_rate", sa.Numeric(5, 2), nullable=True))

    op.add_column("products", sa.Column("seller_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("store_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("approval_status", sa.String(length=20), server_default="approved", nullable=False))
    op.add_column("products", sa.Column("rejection_reason", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("approved_by", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("products", sa.Column("delivery_mode", sa.String(length=20), server_default="platform", nullable=False))
    op.create_foreign_key("fk_products_seller_id_sellers", "products", "sellers", ["seller_id"], ["id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_products_store_id_stores", "products", "stores", ["store_id"], ["id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_products_approved_by_users", "products", "users", ["approved_by"], ["id"], ondelete="SET NULL")
    op.create_index("ix_products_seller_approval", "products", ["seller_id", "approval_status", "is_active"])

    # 5. Seller Orders & extend order_items
    op.create_table(
        "seller_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("seller_order_number", sa.String(length=50), nullable=False, unique=True),
        sa.Column("parent_order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("delivery_mode", sa.String(length=20), server_default="platform", nullable=False),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False),
        sa.Column("discount_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("shipping_cost", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("cod_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("commission_rate", sa.Numeric(5, 2), server_default=sa.text("10.00"), nullable=False),
        sa.Column("commission_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("seller_net_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("payment_collection_status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("settlement_status", sa.String(length=30), server_default="unsettled", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cancelled_reason", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'processing', 'packed', 'shipped', 'out_for_delivery', 'delivered', 'delivery_failed', 'cancelled', 'returned')",
            name="ck_seller_orders_seller_orders_status_valid",
        ),
        sa.CheckConstraint("delivery_mode IN ('platform', 'seller')", name="ck_seller_orders_seller_orders_delivery_mode_valid"),
        sa.CheckConstraint(
            "payment_collection_status IN ('pending', 'collected', 'handed_over', 'reconciled', 'failed')",
            name="ck_seller_orders_seller_orders_payment_collection_valid",
        ),
        sa.CheckConstraint(
            "settlement_status IN ('unsettled', 'eligible', 'settled')",
            name="ck_seller_orders_seller_orders_settlement_status_valid",
        ),
    )
    op.create_index("ix_seller_orders_parent_order_id", "seller_orders", ["parent_order_id"])
    op.create_index("ix_seller_orders_seller_status", "seller_orders", ["seller_id", "status"])

    op.add_column("order_items", sa.Column("seller_order_id", sa.Integer(), nullable=True))
    op.add_column("order_items", sa.Column("seller_id", sa.Integer(), nullable=True))
    op.add_column("order_items", sa.Column("store_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_order_items_seller_order_id_seller_orders", "order_items", "seller_orders", ["seller_order_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key("fk_order_items_seller_id_sellers", "order_items", "sellers", ["seller_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_order_items_store_id_stores", "order_items", "stores", ["store_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_order_items_seller_order_id", "order_items", ["seller_order_id"])

    # 6. Inventory Movements
    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("inventory_id", sa.Integer(), sa.ForeignKey("inventory.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", sa.Integer(), sa.ForeignKey("product_variants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("movement_type", sa.String(length=30), nullable=False),
        sa.Column("quantity_change", sa.Integer(), nullable=False),
        sa.Column("quantity_before", sa.Integer(), nullable=False),
        sa.Column("quantity_after", sa.Integer(), nullable=False),
        sa.Column("reserved_before", sa.Integer(), nullable=False),
        sa.Column("reserved_after", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("performed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "movement_type IN ('initial', 'restock', 'adjustment', 'reserve', 'release', 'deduct', 'return')",
            name="ck_inventory_movements_inventory_movements_type_valid",
        ),
    )
    op.create_index("ix_inventory_movements_inventory_id", "inventory_movements", ["inventory_id"])
    op.create_index("ix_inventory_movements_product_id", "inventory_movements", ["product_id"])

    # 7. Hybrid Delivery: delivery_partners, shipments, shipment_events
    op.create_table(
        "delivery_partners",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False, unique=True),
        sa.Column("code", sa.String(length=40), nullable=False, unique=True),
        sa.Column("contact_name", sa.String(length=120), nullable=True),
        sa.Column("contact_phone", sa.String(length=30), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_ts_cols(),
    )

    op.create_table(
        "shipments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shipment_number", sa.String(length=50), nullable=False, unique=True),
        sa.Column("parent_order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("delivery_mode", sa.String(length=20), server_default="platform", nullable=False),
        sa.Column("delivery_partner_id", sa.Integer(), sa.ForeignKey("delivery_partners.id", ondelete="SET NULL"), nullable=True),
        sa.Column("delivery_agent_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("courier_name", sa.String(length=120), nullable=True),
        sa.Column("courier_phone", sa.String(length=30), nullable=True),
        sa.Column("tracking_number", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("pickup_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_reason", sa.Text(), nullable=True),
        sa.Column("delivery_proof_url", sa.String(length=500), nullable=True),
        sa.Column("recipient_name", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("delivery_mode IN ('platform', 'seller')", name="ck_shipments_shipments_delivery_mode_valid"),
        sa.CheckConstraint(
            "status IN ('pending', 'assigned', 'picked_up', 'in_transit', 'out_for_delivery', 'delivered', 'failed', 'returned')",
            name="ck_shipments_shipments_status_valid",
        ),
    )
    op.create_index("ix_shipments_seller_order_id", "shipments", ["seller_order_id"])
    op.create_index("ix_shipments_agent_status", "shipments", ["delivery_agent_id", "status"])

    op.create_table(
        "shipment_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shipment_id", sa.Integer(), sa.ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_ts_cols(),
    )
    op.create_index("ix_shipment_events_shipment_id", "shipment_events", ["shipment_id"])

    # 8. COD Financial System
    op.create_table(
        "commission_rules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("scope", sa.String(length=20), server_default="global", nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="CASCADE"), nullable=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=True),
        sa.Column("rate_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_ts_cols(),
        sa.CheckConstraint("scope IN ('global', 'category', 'seller')", name="ck_commission_rules_commission_rules_scope_valid"),
        sa.CheckConstraint("rate_percent >= 0 AND rate_percent <= 100", name="ck_commission_rules_commission_rules_rate_range"),
    )

    op.create_table(
        "cash_handovers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("handover_number", sa.String(length=50), nullable=False, unique=True),
        sa.Column("delivery_agent_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("received_by_admin_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("expected_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("handed_over_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("variance_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("handed_over_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("status IN ('pending', 'verified', 'disputed')", name="ck_cash_handovers_cash_handovers_status_valid"),
    )

    op.create_table(
        "cod_collections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("parent_order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("shipment_id", sa.Integer(), sa.ForeignKey("shipments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("handover_id", sa.Integer(), sa.ForeignKey("cash_handovers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("expected_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("collected_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("variance_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("collected_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciled_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "status IN ('pending', 'collected', 'handed_over', 'reconciled', 'disputed', 'failed')",
            name="ck_cod_collections_cod_collections_status_valid",
        ),
    )

    op.create_table(
        "seller_settlements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("settlement_number", sa.String(length=50), nullable=False, unique=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("gross_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("commission_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("adjustments_amount", sa.Numeric(12, 2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("net_payout_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("payout_method", sa.String(length=50), nullable=True),
        sa.Column("payout_reference", sa.String(length=120), nullable=True),
        sa.Column("processed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("status IN ('pending', 'approved', 'paid', 'rejected')", name="ck_seller_settlements_seller_settlements_status_valid"),
    )

    op.create_table(
        "settlement_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("settlement_id", sa.Integer(), sa.ForeignKey("seller_settlements.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("gross_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("commission_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("net_amount", sa.Numeric(12, 2), nullable=False),
        *_ts_cols(),
    )

    op.create_table(
        "seller_ledger_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("settlement_id", sa.Integer(), sa.ForeignKey("seller_settlements.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("entry_type", sa.String(length=40), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(12, 2), nullable=False),
        sa.Column("reference_code", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("direction IN ('credit', 'debit')", name="ck_seller_ledger_entries_seller_ledger_direction_valid"),
        sa.CheckConstraint(
            "entry_type IN ('credit_cod_sale', 'debit_commission', 'debit_payout', 'adjustment_credit', 'adjustment_debit', 'refund_reversal')",
            name="ck_seller_ledger_entries_seller_ledger_entry_type_valid",
        ),
    )
    op.create_index("ix_seller_ledger_seller_created", "seller_ledger_entries", ["seller_id", "created_at"])

    # 9. Support & Return Requests
    op.create_table(
        "support_tickets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_number", sa.String(length=40), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assigned_agent_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=40), server_default="general", nullable=False),
        sa.Column("priority", sa.String(length=20), server_default="medium", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="open", nullable=False),
        sa.Column("is_escalated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("escalation_reason", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("priority IN ('low', 'medium', 'high', 'urgent')", name="ck_support_tickets_support_tickets_priority_valid"),
        sa.CheckConstraint("status IN ('open', 'in_progress', 'escalated', 'resolved', 'closed')", name="ck_support_tickets_support_tickets_status_valid"),
    )

    op.create_table(
        "support_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("is_internal", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_ts_cols(),
    )

    op.create_table(
        "return_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("parent_order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_order_id", sa.Integer(), sa.ForeignKey("seller_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("buyer_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="requested", nullable=False),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint("status IN ('requested', 'approved', 'rejected', 'completed')", name="ck_return_requests_return_requests_status_valid"),
    )


def downgrade() -> None:
    op.drop_table("return_requests")
    op.drop_table("support_messages")
    op.drop_table("support_tickets")
    op.drop_table("seller_ledger_entries")
    op.drop_table("settlement_items")
    op.drop_table("seller_settlements")
    op.drop_table("cod_collections")
    op.drop_table("cash_handovers")
    op.drop_table("commission_rules")
    op.drop_table("shipment_events")
    op.drop_table("shipments")
    op.drop_table("delivery_partners")
    op.drop_table("inventory_movements")
    op.drop_index("ix_order_items_seller_order_id", table_name="order_items")
    op.drop_constraint("fk_order_items_store_id_stores", "order_items", type_="foreignkey")
    op.drop_constraint("fk_order_items_seller_id_sellers", "order_items", type_="foreignkey")
    op.drop_constraint("fk_order_items_seller_order_id_seller_orders", "order_items", type_="foreignkey")
    op.drop_column("order_items", "store_id")
    op.drop_column("order_items", "seller_id")
    op.drop_column("order_items", "seller_order_id")
    op.drop_table("seller_orders")
    op.drop_index("ix_products_seller_approval", table_name="products")
    op.drop_constraint("fk_products_approved_by_users", "products", type_="foreignkey")
    op.drop_constraint("fk_products_store_id_stores", "products", type_="foreignkey")
    op.drop_constraint("fk_products_seller_id_sellers", "products", type_="foreignkey")
    op.drop_column("products", "delivery_mode")
    op.drop_column("products", "approved_at")
    op.drop_column("products", "approved_by")
    op.drop_column("products", "rejection_reason")
    op.drop_column("products", "approval_status")
    op.drop_column("products", "store_id")
    op.drop_column("products", "seller_id")
    op.drop_column("categories", "commission_rate")
    op.drop_table("seller_staff")
    op.drop_table("stores")
    op.drop_table("seller_documents")
    op.drop_table("sellers")
    op.drop_table("notifications")
    op.drop_table("audit_logs")
    op.drop_table("user_roles")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
