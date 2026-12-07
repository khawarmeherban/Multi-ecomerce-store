"""Hybrid delivery ORM models: delivery partners, shipments, and shipment tracking events."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.order import Order, SellerOrder
    from app.models.user import User


class DeliveryPartner(Base, TimestampMixin):
    """Platform-managed logistics or courier partner."""

    __tablename__ = "delivery_partners"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    contact_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )


class Shipment(Base, TimestampMixin):
    """Individual shipment tied to a seller order (supports multiple shipments per parent order)."""

    __tablename__ = "shipments"

    id: Mapped[int] = mapped_column(primary_key=True)
    shipment_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    parent_order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seller_order_id: Mapped[int] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    delivery_mode: Mapped[str] = mapped_column(
        String(20),
        default="platform",
        server_default="platform",
        nullable=False,
        index=True,
    )
    delivery_partner_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("delivery_partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    delivery_agent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    courier_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    courier_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    tracking_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
        index=True,
    )
    pickup_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    shipped_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    delivery_proof_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    recipient_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    parent_order: Mapped["Order"] = relationship()
    seller_order: Mapped["SellerOrder"] = relationship(back_populates="shipments")
    delivery_partner: Mapped[Optional["DeliveryPartner"]] = relationship()
    delivery_agent: Mapped[Optional["User"]] = relationship(foreign_keys=[delivery_agent_id])
    events: Mapped[List["ShipmentEvent"]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="ShipmentEvent.created_at.asc()",
    )

    __table_args__ = (
        CheckConstraint("delivery_mode IN ('platform', 'seller')", name="shipments_delivery_mode_valid"),
        CheckConstraint(
            "status IN ('pending', 'assigned', 'picked_up', 'in_transit', 'out_for_delivery', 'delivered', 'failed', 'returned')",
            name="shipments_status_valid",
        ),
        Index("ix_shipments_agent_status", "delivery_agent_id", "status"),
    )


class ShipmentEvent(Base, TimestampMixin):
    """Immutable tracking timeline event for a shipment."""

    __tablename__ = "shipment_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    shipment_id: Mapped[int] = mapped_column(
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="events")
