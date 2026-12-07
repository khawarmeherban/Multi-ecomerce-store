"""Seller, seller verification documents, stores, and seller staff ORM models."""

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
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.catalog import Product
    from app.models.order import SellerOrder
    from app.models.user import User


class Seller(Base, TimestampMixin):
    """Marketplace vendor account with KYC verification and approval lifecycle."""

    __tablename__ = "sellers"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
        index=True,
    )
    business_name: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    legal_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    business_type: Mapped[str] = mapped_column(
        String(50),
        default="individual",
        server_default="individual",
        nullable=False,
    )
    tax_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    business_email: Mapped[str] = mapped_column(String(255), nullable=False)
    business_phone: Mapped[str] = mapped_column(String(30), nullable=False)
    business_address: Mapped[str] = mapped_column(String(500), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str] = mapped_column(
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
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    commission_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    delivery_mode_preference: Mapped[str] = mapped_column(
        String(20),
        default="hybrid",
        server_default="hybrid",
        nullable=False,
    )

    user: Mapped["User"] = relationship(foreign_keys=[user_id], back_populates="seller_profile")
    verifier: Mapped[Optional["User"]] = relationship(foreign_keys=[verified_by])
    store: Mapped[Optional["Store"]] = relationship(
        back_populates="seller",
        uselist=False,
        cascade="all, delete-orphan",
    )
    documents: Mapped[List["SellerDocument"]] = relationship(
        back_populates="seller",
        cascade="all, delete-orphan",
    )
    staff_members: Mapped[List["SellerStaff"]] = relationship(
        back_populates="seller",
        cascade="all, delete-orphan",
    )
    products: Mapped[List["Product"]] = relationship(back_populates="seller")
    seller_orders: Mapped[List["SellerOrder"]] = relationship(back_populates="seller")

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'under_review', 'approved', 'rejected', 'suspended')",
            name="sellers_status_valid",
        ),
        CheckConstraint(
            "delivery_mode_preference IN ('platform', 'seller', 'hybrid')",
            name="sellers_delivery_mode_valid",
        ),
        CheckConstraint(
            "commission_rate IS NULL OR (commission_rate >= 0 AND commission_rate <= 100)",
            name="sellers_commission_rate_range",
        ),
    )


class SellerDocument(Base, TimestampMixin):
    """Verification document uploaded by a seller (ID, business license, tax certificate)."""

    __tablename__ = "seller_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(
        ForeignKey("sellers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_type: Mapped[str] = mapped_column(String(60), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_url: Mapped[str] = mapped_column(String(500), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
    )
    reviewed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    seller: Mapped["Seller"] = relationship(back_populates="documents")

    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('pending', 'approved', 'rejected')",
            name="seller_documents_status_valid",
        ),
    )


class Store(Base, TimestampMixin):
    """Public storefront belonging to an approved seller."""

    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(
        ForeignKey("sellers.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    banner_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    pickup_address: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    pickup_city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    pickup_postal_code: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    pickup_country: Mapped[str] = mapped_column(
        String(100),
        default="United States",
        server_default="United States",
        nullable=False,
    )
    supports_platform_delivery: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )
    supports_seller_delivery: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
        index=True,
    )
    rating_avg: Mapped[Decimal] = mapped_column(
        Numeric(3, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    total_sales: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    seller: Mapped["Seller"] = relationship(back_populates="store")
    products: Mapped[List["Product"]] = relationship(back_populates="store")


class SellerStaff(Base, TimestampMixin):
    """Staff members delegated by a seller to manage catalog, orders, or finance."""

    __tablename__ = "seller_staff"

    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(
        ForeignKey("sellers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    staff_role: Mapped[str] = mapped_column(
        String(40),
        default="manager",
        server_default="manager",
        nullable=False,
    )
    permissions_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    seller: Mapped["Seller"] = relationship(back_populates="staff_members")
    user: Mapped["User"] = relationship(back_populates="seller_staff_memberships")

    __table_args__ = (
        UniqueConstraint("seller_id", "user_id", name="uq_seller_staff_seller_user"),
        CheckConstraint(
            "staff_role IN ('manager', 'catalog', 'fulfillment', 'finance')",
            name="seller_staff_role_valid",
        ),
        Index("ix_seller_staff_user_active", "user_id", "is_active"),
    )
