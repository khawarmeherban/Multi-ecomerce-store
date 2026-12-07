"""Seller order fulfillment and seller-managed shipping routes (strictly scoped to seller ownership)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import require_approved_seller, require_seller
from app.models import CodCollection, Seller, SellerOrder, Shipment, ShipmentEvent, User
from app.schemas.order import SellerOrderResponse
from app.services.order_service import (
    deduct_reserved_inventory_for_seller_order,
    release_or_restore_seller_order_inventory,
    sync_parent_order_status,
)
from app.services.rbac_service import create_notification, log_audit

router = APIRouter(prefix="/api/seller", tags=["Seller Orders & Shipping"])


class SellerOrderStatusUpdate(BaseModel):
    status: str
    notes: Optional[str] = None
    reason: Optional[str] = None


class SellerShipRequest(BaseModel):
    courier_name: str = Field(min_length=2, max_length=120)
    courier_phone: Optional[str] = Field(default=None, max_length=30)
    tracking_number: str = Field(min_length=2, max_length=120)
    delivery_agent_id: Optional[int] = None
    notes: Optional[str] = None


class SellerDeliveryConfirmRequest(BaseModel):
    recipient_name: Optional[str] = Field(default=None, max_length=120)
    delivery_proof_url: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = None


class SellerDeliveryFailRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class SellerCodCollectRequest(BaseModel):
    collected_amount: Decimal = Field(ge=0)
    notes: Optional[str] = None


def _load_owned_seller_order(db: Session, seller_order_id: int, seller: Seller) -> SellerOrder:
    so = db.scalar(
        select(SellerOrder)
        .options(
            joinedload(SellerOrder.items),
            joinedload(SellerOrder.shipments).joinedload(Shipment.events),
            joinedload(SellerOrder.cod_collection),
            joinedload(SellerOrder.parent_order),
        )
        .where(SellerOrder.id == seller_order_id)
        .execution_options(populate_existing=True)
    )
    if not so:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller order not found.")
    if so.seller_id != seller.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access another seller's orders.",
        )
    return so


@router.get("/orders", response_model=list[SellerOrderResponse])
def seller_list_orders(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """List seller orders belonging strictly to the authenticated seller."""
    _, seller = seller_ctx
    stmt = (
        select(SellerOrder)
        .options(joinedload(SellerOrder.items), joinedload(SellerOrder.shipments))
        .where(SellerOrder.seller_id == seller.id)
        .order_by(SellerOrder.created_at.desc(), SellerOrder.id.desc())
    )
    if status_filter:
        stmt = stmt.where(SellerOrder.status == status_filter)
    orders = list(db.scalars(stmt).unique().all())
    return [SellerOrderResponse.model_validate(o) for o in orders]


@router.get("/orders/{seller_order_id}", response_model=SellerOrderResponse)
def seller_get_order(
    seller_order_id: int,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Fetch details of a single seller order owned by the authenticated seller."""
    _, seller = seller_ctx
    so = _load_owned_seller_order(db, seller_order_id, seller)
    return SellerOrderResponse.model_validate(so)


@router.patch("/orders/{seller_order_id}/status", response_model=SellerOrderResponse)
def seller_update_order_status(
    seller_order_id: int,
    payload: SellerOrderStatusUpdate,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Allow seller to confirm, process, pack, or cancel their own seller order."""
    user, seller = seller_ctx
    so = _load_owned_seller_order(db, seller_order_id, seller)

    allowed = {"confirmed", "processing", "packed", "cancelled"}
    if payload.status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Sellers may transition status to: {', '.join(sorted(allowed))}. Use shipping endpoints for dispatch/delivery.",
        )
    if so.status in {"delivered", "cancelled", "returned"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot modify order in '{so.status}' status.")

    if payload.status == "cancelled":
        if so.status not in {"pending", "confirmed", "processing", "packed"}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Shipped orders cannot be cancelled directly.")
        release_or_restore_seller_order_inventory(
            db, so, reason=payload.reason or f"Cancelled by seller ({so.seller_order_number})", performed_by=user.id
        )
        so.cancelled_reason = payload.reason
        if so.cod_collection and so.cod_collection.status == "pending":
            so.cod_collection.status = "failed"
            so.payment_collection_status = "failed"

    so.status = payload.status
    if payload.notes:
        so.notes = payload.notes.strip()

    sync_parent_order_status(db, so.parent_order_id)
    log_audit(
        db,
        actor_id=user.id,
        action="seller_order.status_updated",
        entity_type="seller_order",
        entity_id=so.id,
        details={"status": payload.status},
    )
    db.commit()
    return SellerOrderResponse.model_validate(_load_owned_seller_order(db, so.id, seller))


@router.post("/orders/{seller_order_id}/ship", response_model=SellerOrderResponse)
def seller_arrange_shipment(
    seller_order_id: int,
    payload: SellerShipRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Seller-managed delivery: provide courier & tracking details and dispatch shipment."""
    user, seller = seller_ctx
    so = _load_owned_seller_order(db, seller_order_id, seller)
    if so.delivery_mode != "seller":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This seller order uses NovaMart platform-managed delivery. Await platform courier pickup.",
        )
    if so.status not in {"pending", "confirmed", "processing", "packed"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Order in '{so.status}' status cannot be shipped.")

    shipment = so.shipments[0] if so.shipments else None
    if not shipment:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Shipment record missing.")

    deduct_reserved_inventory_for_seller_order(db, so, performed_by=user.id)

    now = datetime.now(timezone.utc)
    shipment.courier_name = payload.courier_name.strip()
    shipment.courier_phone = payload.courier_phone.strip() if payload.courier_phone else None
    shipment.tracking_number = payload.tracking_number.strip()
    if payload.delivery_agent_id is not None:
        shipment.delivery_agent_id = payload.delivery_agent_id
    shipment.status = "in_transit"
    shipment.shipped_at = now
    shipment.notes = payload.notes

    db.add(
        ShipmentEvent(
            shipment_id=shipment.id,
            status="in_transit",
            notes=f"Dispatched via {shipment.courier_name} (Tracking: {shipment.tracking_number})",
            recorded_by=user.id,
        )
    )
    so.status = "shipped"
    sync_parent_order_status(db, so.parent_order_id)

    if so.parent_order:
        create_notification(
            db,
            user_id=so.parent_order.user_id,
            title="Order Shipped",
            message=f"Sub-order {so.seller_order_number} has shipped via {shipment.courier_name} (Tracking: {shipment.tracking_number}).",
            notification_type="info",
            link_url=f"/order-detail.html?id={so.parent_order_id}",
        )
    log_audit(
        db,
        actor_id=user.id,
        action="shipment.seller_dispatched",
        entity_type="shipment",
        entity_id=shipment.id,
        details={"courier": shipment.courier_name, "tracking": shipment.tracking_number},
    )
    db.commit()
    return SellerOrderResponse.model_validate(_load_owned_seller_order(db, so.id, seller))


@router.post("/orders/{seller_order_id}/deliver", response_model=SellerOrderResponse)
def seller_confirm_delivery(
    seller_order_id: int,
    payload: SellerDeliveryConfirmRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Seller-managed delivery: confirm delivery completion (does NOT financially settle the order)."""
    user, seller = seller_ctx
    so = _load_owned_seller_order(db, seller_order_id, seller)
    if so.delivery_mode != "seller":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only seller-managed orders can be delivered by seller.")
    if so.status not in {"shipped", "out_for_delivery"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Order must be shipped before confirming delivery.")

    shipment = so.shipments[0]
    now = datetime.now(timezone.utc)
    shipment.status = "delivered"
    shipment.delivered_at = now
    shipment.recipient_name = payload.recipient_name
    shipment.delivery_proof_url = payload.delivery_proof_url
    db.add(
        ShipmentEvent(
            shipment_id=shipment.id,
            status="delivered",
            notes=payload.notes or "Delivered by seller courier",
            recorded_by=user.id,
        )
    )
    so.status = "delivered"
    # IMPORTANT: Delivery completion does NOT auto-reconcile COD or settle seller balance!
    sync_parent_order_status(db, so.parent_order_id)
    log_audit(db, actor_id=user.id, action="shipment.seller_delivered", entity_type="shipment", entity_id=shipment.id)
    db.commit()
    return SellerOrderResponse.model_validate(_load_owned_seller_order(db, so.id, seller))


@router.post("/orders/{seller_order_id}/fail-delivery", response_model=SellerOrderResponse)
def seller_mark_delivery_failed(
    seller_order_id: int,
    payload: SellerDeliveryFailRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Seller-managed delivery: record failed delivery and restore inventory."""
    user, seller = seller_ctx
    so = _load_owned_seller_order(db, seller_order_id, seller)
    if so.delivery_mode != "seller":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only seller-managed orders can be updated here.")
    if so.status not in {"shipped", "out_for_delivery"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Order must be in transit to mark delivery failed.")

    shipment = so.shipments[0]
    shipment.status = "failed"
    shipment.failed_reason = payload.reason.strip()
    db.add(
        ShipmentEvent(
            shipment_id=shipment.id,
            status="failed",
            notes=payload.reason.strip(),
            recorded_by=user.id,
        )
    )
    release_or_restore_seller_order_inventory(
        db, so, reason=f"Failed delivery: {payload.reason.strip()}", performed_by=user.id
    )
    so.status = "delivery_failed"
    if so.cod_collection and so.cod_collection.status == "pending":
        so.cod_collection.status = "failed"
        so.payment_collection_status = "failed"
    sync_parent_order_status(db, so.parent_order_id)
    log_audit(db, actor_id=user.id, action="shipment.seller_failed", entity_type="shipment", entity_id=shipment.id, details={"reason": payload.reason})
    db.commit()
    return SellerOrderResponse.model_validate(_load_owned_seller_order(db, so.id, seller))


@router.post("/orders/{seller_order_id}/cod-collect")
def seller_record_cod_collection(
    seller_order_id: int,
    payload: SellerCodCollectRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Record COD cash collected by seller courier (separate from delivery confirmation & reconciliation)."""
    user, seller = seller_ctx
    so = _load_owned_seller_order(db, seller_order_id, seller)
    if so.delivery_mode != "seller":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Platform delivery COD is collected by delivery staff.")
    cod = so.cod_collection
    if not cod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="COD collection record not found.")
    if cod.status not in {"pending", "disputed"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"COD already in '{cod.status}' status.")

    cod.collected_amount = payload.collected_amount
    cod.variance_amount = payload.collected_amount - cod.expected_amount
    cod.status = "collected"
    cod.collected_by = user.id
    cod.collected_at = datetime.now(timezone.utc)
    cod.notes = payload.notes
    so.payment_collection_status = "collected"

    log_audit(
        db,
        actor_id=user.id,
        action="cod.seller_collected",
        entity_type="cod_collection",
        entity_id=cod.id,
        details={"expected": str(cod.expected_amount), "collected": str(cod.collected_amount)},
    )
    db.commit()
    return {
        "cod_collection_id": cod.id,
        "seller_order_id": so.id,
        "expected_amount": str(cod.expected_amount),
        "collected_amount": str(cod.collected_amount),
        "variance_amount": str(cod.variance_amount),
        "status": cod.status,
    }
