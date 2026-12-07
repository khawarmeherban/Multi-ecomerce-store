"""Order, payment, coupon, and shipping method ORM models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.catalog import Product, ProductVariant
    from app.models.delivery import Shipment
    from app.models.finance import CodCollection
    from app.models.seller import Seller, Store
    from app.models.user import Address, User


class ShippingMethod(Base, TimestampMixin):
    """Configurable shipping method and delivery fee rules."""

    __tablename__ = "shipping_methods"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    free_shipping_threshold: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    estimated_days: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint("cost >= 0", name="shipping_methods_cost_non_negative"),
        CheckConstraint(
            "free_shipping_threshold IS NULL OR free_shipping_threshold >= 0",
            name="shipping_methods_threshold_non_negative",
        ),
    )


class Coupon(Base, TimestampMixin):
    """Promotional discount coupon."""

    __tablename__ = "coupons"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    discount_type: Mapped[str] = mapped_column(String(20), nullable=False)
    discount_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    min_order_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    max_discount_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    usage_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "discount_type IN ('percentage', 'fixed')",
            name="coupons_discount_type_valid",
        ),
        CheckConstraint("discount_value > 0", name="coupons_discount_value_positive"),
        CheckConstraint("min_order_amount >= 0", name="coupons_min_order_non_negative"),
        CheckConstraint(
            "max_discount_amount IS NULL OR max_discount_amount >= 0",
            name="coupons_max_discount_non_negative",
        ),
        CheckConstraint(
            "usage_limit IS NULL OR usage_limit > 0",
            name="coupons_usage_limit_positive",
        ),
        CheckConstraint("used_count >= 0", name="coupons_used_count_non_negative"),
    )


class Order(Base, TimestampMixin):
    """Customer order with immutable shipping and financial totals snapshot."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    address_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("addresses.id", ondelete="SET NULL"),
        nullable=True,
    )
    shipping_method_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("shipping_methods.id", ondelete="SET NULL"),
        nullable=True,
    )
    coupon_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("coupons.id", ondelete="SET NULL"),
        nullable=True,
    )

    customer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    customer_email: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(30), nullable=False)
    shipping_address: Mapped[str] = mapped_column(String(500), nullable=False)
    shipping_city: Mapped[str] = mapped_column(String(100), nullable=False)
    shipping_postal_code: Mapped[str] = mapped_column(String(30), nullable=False)
    shipping_country: Mapped[str] = mapped_column(
        String(100),
        default="United States",
        server_default="United States",
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    payment_status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
    )
    payment_method: Mapped[str] = mapped_column(
        String(30),
        default="cod",
        server_default="cod",
        nullable=False,
    )

    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    shipping_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tracking_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    user: Mapped["User"] = relationship(back_populates="orders")
    address: Mapped[Optional["Address"]] = relationship()
    shipping_method: Mapped[Optional["ShippingMethod"]] = relationship()
    coupon: Mapped[Optional["Coupon"]] = relationship()
    items: Mapped[List["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )
    seller_orders: Mapped[List["SellerOrder"]] = relationship(
        back_populates="parent_order",
        cascade="all, delete-orphan",
    )
    payments: Mapped[List["Payment"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled')",
            name="orders_status_valid",
        ),
        CheckConstraint(
            "payment_status IN ('pending', 'paid', 'failed', 'refunded')",
            name="orders_payment_status_valid",
        ),
        CheckConstraint("subtotal >= 0", name="orders_subtotal_non_negative"),
        CheckConstraint("discount_amount >= 0", name="orders_discount_non_negative"),
        CheckConstraint("shipping_cost >= 0", name="orders_shipping_non_negative"),
        CheckConstraint("total_amount >= 0", name="orders_total_non_negative"),
        Index("ix_orders_user_created", "user_id", "created_at"),
        Index(
            "uq_orders_user_idempotency_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class SellerOrder(Base, TimestampMixin):
    """Per-seller sub-order generated atomically from a multi-vendor parent order."""

    __tablename__ = "seller_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    seller_order_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    parent_order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seller_id: Mapped[int] = mapped_column(
        ForeignKey("sellers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    store_id: Mapped[int] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    delivery_mode: Mapped[str] = mapped_column(
        String(20),
        default="platform",
        server_default="platform",
        nullable=False,
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    shipping_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    cod_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    commission_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        default=Decimal("10.00"),
        server_default=text("10.00"),
        nullable=False,
    )
    commission_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    seller_net_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    payment_collection_status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    settlement_status: Mapped[str] = mapped_column(
        String(30),
        default="unsettled",
        server_default="unsettled",
        nullable=False,
        index=True,
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cancelled_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    parent_order: Mapped["Order"] = relationship(back_populates="seller_orders")
    seller: Mapped["Seller"] = relationship(back_populates="seller_orders")
    store: Mapped["Store"] = relationship()
    items: Mapped[List["OrderItem"]] = relationship(back_populates="seller_order")
    shipments: Mapped[List["Shipment"]] = relationship(
        back_populates="seller_order",
        cascade="all, delete-orphan",
    )
    cod_collection: Mapped[Optional["CodCollection"]] = relationship(
        back_populates="seller_order",
        uselist=False,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'processing', 'packed', 'shipped', 'out_for_delivery', 'delivered', 'delivery_failed', 'cancelled', 'returned')",
            name="seller_orders_status_valid",
        ),
        CheckConstraint("delivery_mode IN ('platform', 'seller')", name="seller_orders_delivery_mode_valid"),
        CheckConstraint(
            "payment_collection_status IN ('pending', 'collected', 'handed_over', 'reconciled', 'failed')",
            name="seller_orders_payment_collection_valid",
        ),
        CheckConstraint(
            "settlement_status IN ('unsettled', 'eligible', 'settled')",
            name="seller_orders_settlement_status_valid",
        ),
        CheckConstraint("subtotal >= 0", name="seller_orders_subtotal_non_negative"),
        CheckConstraint("cod_amount >= 0", name="seller_orders_cod_non_negative"),
        CheckConstraint("commission_amount >= 0", name="seller_orders_commission_non_negative"),
        CheckConstraint("seller_net_amount >= 0", name="seller_orders_net_non_negative"),
        Index("ix_seller_orders_seller_status", "seller_id", "status"),
    )


class OrderItem(Base, TimestampMixin):
    """Order line item storing historical product price and title snapshot."""

    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seller_order_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    seller_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sellers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    store_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("stores.id", ondelete="SET NULL"),
        nullable=True,
    )
    product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    variant_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )

    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_sku: Mapped[str] = mapped_column(String(100), nullable=False)
    variant_label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    order: Mapped["Order"] = relationship(back_populates="items")
    seller_order: Mapped[Optional["SellerOrder"]] = relationship(back_populates="items")
    product: Mapped[Optional["Product"]] = relationship(back_populates="order_items")
    variant: Mapped[Optional["ProductVariant"]] = relationship()

    __table_args__ = (
        CheckConstraint("quantity > 0", name="order_items_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="order_items_unit_price_non_negative"),
        CheckConstraint("line_total >= 0", name="order_items_line_total_non_negative"),
    )


class Payment(Base, TimestampMixin):
    """Payment transaction record, supporting COD and future online gateways."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False)
    provider: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    transaction_id: Mapped[Optional[str]] = mapped_column(String(150), unique=True, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(10),
        default="USD",
        server_default="USD",
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    provider_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=True,
    )
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    order: Mapped["Order"] = relationship(back_populates="payments")

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'completed', 'failed', 'refunded')",
            name="payments_status_valid",
        ),
        CheckConstraint("amount >= 0", name="payments_amount_non_negative"),
    )
