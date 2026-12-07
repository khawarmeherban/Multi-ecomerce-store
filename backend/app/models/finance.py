"""COD financial system ORM models: collections, handovers, commissions, append-only ledger, and settlements."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.catalog import Category
    from app.models.delivery import Shipment
    from app.models.order import Order, SellerOrder
    from app.models.seller import Seller
    from app.models.user import User


class CommissionRule(Base, TimestampMixin):
    """Configurable marketplace commission rates (global, category-level, or seller-specific)."""

    __tablename__ = "commission_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scope: Mapped[str] = mapped_column(
        String(20),
        default="global",
        server_default="global",
        nullable=False,
        index=True,
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    seller_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sellers.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    category: Mapped[Optional["Category"]] = relationship()
    seller: Mapped[Optional["Seller"]] = relationship()

    __table_args__ = (
        CheckConstraint("scope IN ('global', 'category', 'seller')", name="commission_rules_scope_valid"),
        CheckConstraint("rate_percent >= 0 AND rate_percent <= 100", name="commission_rules_rate_range"),
    )


class CashHandover(Base, TimestampMixin):
    """Cash handover batch from a delivery agent or seller courier to NovaMart finance."""

    __tablename__ = "cash_handovers"

    id: Mapped[int] = mapped_column(primary_key=True)
    handover_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    delivery_agent_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    received_by_admin_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    handed_over_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    variance_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    handed_over_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    delivery_agent: Mapped["User"] = relationship(foreign_keys=[delivery_agent_id])
    received_by: Mapped[Optional["User"]] = relationship(foreign_keys=[received_by_admin_id])

    __table_args__ = (
        CheckConstraint("expected_amount >= 0", name="cash_handovers_expected_non_negative"),
        CheckConstraint("handed_over_amount >= 0", name="cash_handovers_handed_non_negative"),
        CheckConstraint("status IN ('pending', 'verified', 'disputed')", name="cash_handovers_status_valid"),
    )


class CodCollection(Base, TimestampMixin):
    """Per-seller-order Cash on Delivery collection & reconciliation record."""

    __tablename__ = "cod_collections"

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seller_order_id: Mapped[int] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    shipment_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("shipments.id", ondelete="SET NULL"),
        nullable=True,
    )
    handover_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("cash_handovers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    collected_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    variance_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    collected_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    collected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reconciled_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reconciled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    parent_order: Mapped["Order"] = relationship()
    seller_order: Mapped["SellerOrder"] = relationship(back_populates="cod_collection")
    shipment: Mapped[Optional["Shipment"]] = relationship()
    handover: Mapped[Optional["CashHandover"]] = relationship()

    __table_args__ = (
        CheckConstraint("expected_amount >= 0", name="cod_collections_expected_non_negative"),
        CheckConstraint("collected_amount >= 0", name="cod_collections_collected_non_negative"),
        CheckConstraint(
            "status IN ('pending', 'collected', 'handed_over', 'reconciled', 'disputed', 'failed')",
            name="cod_collections_status_valid",
        ),
    )


class SellerSettlement(Base, TimestampMixin):
    """Seller payout settlement batch."""

    __tablename__ = "seller_settlements"

    id: Mapped[int] = mapped_column(primary_key=True)
    settlement_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    seller_id: Mapped[int] = mapped_column(
        ForeignKey("sellers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    adjustments_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    net_payout_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    payout_method: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    payout_reference: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    processed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    seller: Mapped["Seller"] = relationship()
    items: Mapped[List["SettlementItem"]] = relationship(
        back_populates="settlement",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("gross_amount >= 0", name="seller_settlements_gross_non_negative"),
        CheckConstraint("commission_amount >= 0", name="seller_settlements_commission_non_negative"),
        CheckConstraint("net_payout_amount >= 0", name="seller_settlements_net_non_negative"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'paid', 'rejected')",
            name="seller_settlements_status_valid",
        ),
    )


class SettlementItem(Base, TimestampMixin):
    """Links individual reconciled seller orders to a settlement batch."""

    __tablename__ = "settlement_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    settlement_id: Mapped[int] = mapped_column(
        ForeignKey("seller_settlements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seller_order_id: Mapped[int] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
        index=True,
    )
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    settlement: Mapped["SellerSettlement"] = relationship(back_populates="items")
    seller_order: Mapped["SellerOrder"] = relationship()


class SellerLedgerEntry(Base, TimestampMixin):
    """Append-only auditable financial ledger for seller balances."""

    __tablename__ = "seller_ledger_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(
        ForeignKey("sellers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    seller_order_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    settlement_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("seller_settlements.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    entry_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reference_code: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    seller: Mapped["Seller"] = relationship()

    __table_args__ = (
        CheckConstraint("direction IN ('credit', 'debit')", name="seller_ledger_direction_valid"),
        CheckConstraint("amount >= 0", name="seller_ledger_amount_non_negative"),
        CheckConstraint(
            "entry_type IN ('credit_cod_sale', 'debit_commission', 'debit_payout', 'adjustment_credit', 'adjustment_debit', 'refund_reversal')",
            name="seller_ledger_entry_type_valid",
        ),
        Index("ix_seller_ledger_seller_created", "seller_id", "created_at"),
    )
