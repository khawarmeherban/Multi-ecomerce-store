"""Platform-managed delivery partner management, assignment, and delivery staff execution routes."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import require_permissions
from app.models import (
    CodCollection,
    DeliveryPartner,
    Role,
    SellerOrder,
    Shipment,
    ShipmentEvent,
    User,
)
from app.services.order_service import (
    deduct_reserved_inventory_for_seller_order,
    release_or_restore_seller_order_inventory,
    sync_parent_order_status,
)
from app.services.rbac_service import create_notification, get_user_role_names, log_audit

router = APIRouter(tags=["Hybrid Delivery & Shipments"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class DeliveryPartnerCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=40)
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None


class DeliveryPartnerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None
    is_active: bool


class ShipmentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str
    location: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime


class ShipmentDetailOut(BaseModel):
    id: int
    shipment_number: str
    parent_order_id: int
    seller_order_id: int
    seller_order_number: Optional[str] = None
    delivery_mode: str
    delivery_partner_id: Optional[int] = None
    delivery_partner_name: Optional[str] = None
    delivery_agent_id: Optional[int] = None
    delivery_agent_name: Optional[str] = None
    courier_name: Optional[str] = None
    tracking_number: Optional[str] = None
    status: str
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    shipping_address: Optional[str] = None
    shipping_city: Optional[str] = None
    cod_expected_amount: Decimal = Decimal("0.00")
    cod_collected_amount: Decimal = Decimal("0.00")
    cod_status: str = "pending"
    pickup_at: Optional[datetime] = None
    shipped_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    failed_reason: Optional[str] = None
    recipient_name: Optional[str] = None
    events: list[ShipmentEventOut] = Field(default_factory=list)


class ShipmentAssignRequest(BaseModel):
    delivery_partner_id: Optional[int] = None
    delivery_agent_id: int
    tracking_number: Optional[str] = None
    notes: Optional[str] = None


class ShipmentStatusUpdateRequest(BaseModel):
    status: str
    location: Optional[str] = None
    notes: Optional[str] = None
    recipient_name: Optional[str] = None
    delivery_proof_url: Optional[str] = None
    failed_reason: Optional[str] = None


class DeliveryCodCollectRequest(BaseModel):
    collected_amount: Decimal = Field(ge=0)
    notes: Optional[str] = None


def _serialize_shipment(shp: Shipment) -> ShipmentDetailOut:
    po = shp.parent_order
    so = shp.seller_order
    cod = so.cod_collection if so else None
    return ShipmentDetailOut(
        id=shp.id,
        shipment_number=shp.shipment_number,
        parent_order_id=shp.parent_order_id,
        seller_order_id=shp.seller_order_id,
        seller_order_number=so.seller_order_number if so else None,
        delivery_mode=shp.delivery_mode,
        delivery_partner_id=shp.delivery_partner_id,
        delivery_partner_name=shp.delivery_partner.name if shp.delivery_partner else None,
        delivery_agent_id=shp.delivery_agent_id,
        delivery_agent_name=shp.delivery_agent.full_name if shp.delivery_agent else None,
        courier_name=shp.courier_name,
        tracking_number=shp.tracking_number,
        status=shp.status,
        customer_name=po.customer_name if po else None,
        customer_phone=po.customer_phone if po else None,
        shipping_address=po.shipping_address if po else None,
        shipping_city=po.shipping_city if po else None,
        cod_expected_amount=cod.expected_amount if cod else (so.cod_amount if so else Decimal("0.00")),
        cod_collected_amount=cod.collected_amount if cod else Decimal("0.00"),
        cod_status=cod.status if cod else "pending",
        pickup_at=shp.pickup_at,
        shipped_at=shp.shipped_at,
        delivered_at=shp.delivered_at,
        failed_reason=shp.failed_reason,
        recipient_name=shp.recipient_name,
        events=[ShipmentEventOut.model_validate(e) for e in shp.events],
    )


def _load_shipment(db: Session, shipment_id: int) -> Optional[Shipment]:
    return db.scalar(
        select(Shipment)
        .options(
            joinedload(Shipment.parent_order),
            joinedload(Shipment.seller_order).joinedload(SellerOrder.cod_collection),
            joinedload(Shipment.delivery_partner),
            joinedload(Shipment.delivery_agent),
            joinedload(Shipment.events),
        )
        .where(Shipment.id == shipment_id)
        .execution_options(populate_existing=True)
    )


# ---------------------------------------------------------------------------
# Admin: Delivery Partners, Delivery Agents & Assignment
# ---------------------------------------------------------------------------


@router.get("/api/admin/delivery/partners", response_model=list[DeliveryPartnerOut])
def admin_list_delivery_partners(
    _: User = Depends(require_permissions("delivery:assign")),
    db: Session = Depends(get_db),
):
    return list(db.scalars(select(DeliveryPartner).order_by(DeliveryPartner.name.asc())).all())


@router.post("/api/admin/delivery/partners", response_model=DeliveryPartnerOut, status_code=status.HTTP_201_CREATED)
def admin_create_delivery_partner(
    payload: DeliveryPartnerCreateRequest,
    current_user: User = Depends(require_permissions("delivery:assign")),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if db.scalar(select(DeliveryPartner.id).where(DeliveryPartner.code == code)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Delivery partner code already exists.")
    partner = DeliveryPartner(
        name=payload.name.strip(),
        code=code,
        contact_name=payload.contact_name,
        contact_phone=payload.contact_phone,
        contact_email=payload.contact_email,
        is_active=True,
    )
    db.add(partner)
    log_audit(db, actor_id=current_user.id, action="delivery_partner.created", entity_type="delivery_partner", entity_id=code)
    db.commit()
    db.refresh(partner)
    return partner


@router.get("/api/admin/delivery/agents")
def admin_list_delivery_agents(
    _: User = Depends(require_permissions("delivery:assign")),
    db: Session = Depends(get_db),
):
    """List active delivery_staff users available for shipment assignment."""
    agents = list(
        db.scalars(
            select(User)
            .join(Role, User.role_id == Role.id)
            .where(Role.name == "delivery_staff", User.is_active.is_(True))
            .order_by(User.full_name.asc())
        ).all()
    )
    return [{"id": a.id, "full_name": a.full_name, "email": a.email, "phone": a.phone} for a in agents]


@router.get("/api/admin/shipments", response_model=list[ShipmentDetailOut])
def admin_list_shipments(
    delivery_mode: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: User = Depends(require_permissions("orders:read_all")),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Shipment)
        .options(
            joinedload(Shipment.parent_order),
            joinedload(Shipment.seller_order).joinedload(SellerOrder.cod_collection),
            joinedload(Shipment.delivery_partner),
            joinedload(Shipment.delivery_agent),
            joinedload(Shipment.events),
        )
        .order_by(Shipment.created_at.desc(), Shipment.id.desc())
    )
    if delivery_mode:
        stmt = stmt.where(Shipment.delivery_mode == delivery_mode)
    if status_filter:
        stmt = stmt.where(Shipment.status == status_filter)
    rows = list(db.scalars(stmt).unique().all())
    return [_serialize_shipment(s) for s in rows]


@router.post("/api/admin/shipments/{shipment_id}/assign", response_model=ShipmentDetailOut)
def admin_assign_shipment(
    shipment_id: int,
    payload: ShipmentAssignRequest,
    current_user: User = Depends(require_permissions("delivery:assign")),
    db: Session = Depends(get_db),
):
    """Assign a delivery partner and delivery staff agent to a platform-managed shipment."""
    shp = _load_shipment(db, shipment_id)
    if not shp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shipment not found.")
    if shp.delivery_mode != "platform":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot assign platform agent to a seller-managed shipment.")

    agent = db.scalar(select(User).options(joinedload(User.role)).where(User.id == payload.delivery_agent_id, User.is_active.is_(True)))
    if not agent or (agent.role and agent.role.name != "delivery_staff"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected user is not an active delivery staff agent.")

    if payload.delivery_partner_id is not None:
        partner = db.get(DeliveryPartner, payload.delivery_partner_id)
        if not partner or not partner.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active delivery partner not found.")
        shp.delivery_partner_id = partner.id

    shp.delivery_agent_id = agent.id
    if payload.tracking_number:
        shp.tracking_number = payload.tracking_number.strip()
    elif not shp.tracking_number:
        shp.tracking_number = f"NMTRK-{shp.shipment_number}"
    shp.status = "assigned"

    db.add(
        ShipmentEvent(
            shipment_id=shp.id,
            status="assigned",
            notes=payload.notes or f"Assigned to delivery agent {agent.full_name}",
            recorded_by=current_user.id,
        )
    )
    create_notification(
        db,
        user_id=agent.id,
        title="New Delivery Assigned",
        message=f"Shipment {shp.shipment_number} has been assigned to you (COD: ${shp.seller_order.cod_amount:.2f}).",
        notification_type="info",
        link_url="/delivery/dashboard.html",
    )
    log_audit(
        db,
        actor_id=current_user.id,
        action="shipment.assigned",
        entity_type="shipment",
        entity_id=shp.id,
        details={"agent_id": agent.id, "partner_id": shp.delivery_partner_id},
    )
    db.commit()
    return _serialize_shipment(_load_shipment(db, shp.id))


# ---------------------------------------------------------------------------
# Delivery Staff Portal Endpoints
# ---------------------------------------------------------------------------


@router.get("/api/delivery/shipments", response_model=list[ShipmentDetailOut])
def delivery_list_assigned_shipments(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    current_user: User = Depends(require_permissions("delivery:execute")),
    db: Session = Depends(get_db),
):
    """List shipments assigned to the authenticated delivery agent."""
    stmt = (
        select(Shipment)
        .options(
            joinedload(Shipment.parent_order),
            joinedload(Shipment.seller_order).joinedload(SellerOrder.cod_collection),
            joinedload(Shipment.delivery_partner),
            joinedload(Shipment.delivery_agent),
            joinedload(Shipment.events),
        )
        .order_by(Shipment.created_at.desc(), Shipment.id.desc())
    )
    if "super_admin" not in get_user_role_names(current_user):
        stmt = stmt.where(Shipment.delivery_agent_id == current_user.id)
    if status_filter:
        stmt = stmt.where(Shipment.status == status_filter)
    rows = list(db.scalars(stmt).unique().all())
    return [_serialize_shipment(s) for s in rows]


@router.patch("/api/delivery/shipments/{shipment_id}/status", response_model=ShipmentDetailOut)
def delivery_update_shipment_status(
    shipment_id: int,
    payload: ShipmentStatusUpdateRequest,
    current_user: User = Depends(require_permissions("delivery:execute")),
    db: Session = Depends(get_db),
):
    """Record pickup, in_transit, out_for_delivery, delivered, or failed delivery on an assigned shipment."""
    shp = _load_shipment(db, shipment_id)
    if not shp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shipment not found.")
    if "super_admin" not in get_user_role_names(current_user) and shp.delivery_agent_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This shipment is not assigned to you.")

    valid_statuses = {"picked_up", "in_transit", "out_for_delivery", "delivered", "failed"}
    if payload.status not in valid_statuses:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid shipment status '{payload.status}'.")

    now = datetime.now(timezone.utc)
    so = shp.seller_order

    if payload.status == "picked_up":
        shp.pickup_at = now
        shp.shipped_at = shp.shipped_at or now
        if so.status in {"pending", "confirmed", "processing", "packed"}:
            deduct_reserved_inventory_for_seller_order(db, so, performed_by=current_user.id)
            so.status = "shipped"
    elif payload.status == "in_transit":
        shp.shipped_at = shp.shipped_at or now
        if so.status in {"pending", "confirmed", "processing", "packed"}:
            deduct_reserved_inventory_for_seller_order(db, so, performed_by=current_user.id)
        so.status = "shipped"
    elif payload.status == "out_for_delivery":
        if so.status in {"pending", "confirmed", "processing", "packed"}:
            deduct_reserved_inventory_for_seller_order(db, so, performed_by=current_user.id)
        so.status = "out_for_delivery"
    elif payload.status == "delivered":
        if so.status in {"pending", "confirmed", "processing", "packed"}:
            deduct_reserved_inventory_for_seller_order(db, so, performed_by=current_user.id)
        shp.delivered_at = now
        shp.recipient_name = payload.recipient_name
        shp.delivery_proof_url = payload.delivery_proof_url
        so.status = "delivered"
        # Delivery confirmation NEVER auto-settles COD finances!
    elif payload.status == "failed":
        reason = (payload.failed_reason or payload.notes or "Delivery attempt failed").strip()
        shp.failed_reason = reason
        release_or_restore_seller_order_inventory(db, so, reason=f"Failed delivery: {reason}", performed_by=current_user.id)
        so.status = "delivery_failed"
        if so.cod_collection and so.cod_collection.status == "pending":
            so.cod_collection.status = "failed"
            so.payment_collection_status = "failed"

    shp.status = payload.status
    db.add(
        ShipmentEvent(
            shipment_id=shp.id,
            status=payload.status,
            location=payload.location,
            notes=payload.notes or payload.failed_reason,
            recorded_by=current_user.id,
        )
    )
    sync_parent_order_status(db, shp.parent_order_id)
    log_audit(
        db,
        actor_id=current_user.id,
        action=f"shipment.{payload.status}",
        entity_type="shipment",
        entity_id=shp.id,
        details={"location": payload.location},
    )
    db.commit()
    return _serialize_shipment(_load_shipment(db, shp.id))


@router.post("/api/delivery/shipments/{shipment_id}/cod-collect")
def delivery_record_cod_collection(
    shipment_id: int,
    payload: DeliveryCodCollectRequest,
    current_user: User = Depends(require_permissions("cod:collect")),
    db: Session = Depends(get_db),
):
    """Record Cash on Delivery collection by the assigned delivery agent (separate from delivery & reconciliation)."""
    shp = _load_shipment(db, shipment_id)
    if not shp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shipment not found.")
    if "super_admin" not in get_user_role_names(current_user) and shp.delivery_agent_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This shipment is not assigned to you.")

    cod = shp.seller_order.cod_collection
    if not cod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="COD collection record missing.")
    if cod.status not in {"pending", "disputed"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"COD is already '{cod.status}'.")

    cod.collected_amount = payload.collected_amount
    cod.variance_amount = payload.collected_amount - cod.expected_amount
    cod.status = "collected"
    cod.collected_by = current_user.id
    cod.collected_at = datetime.now(timezone.utc)
    cod.notes = payload.notes
    shp.seller_order.payment_collection_status = "collected"

    log_audit(
        db,
        actor_id=current_user.id,
        action="cod.collected",
        entity_type="cod_collection",
        entity_id=cod.id,
        details={
            "shipment_id": shp.id,
            "expected": str(cod.expected_amount),
            "collected": str(cod.collected_amount),
            "variance": str(cod.variance_amount),
        },
    )
    db.commit()
    return {
        "cod_collection_id": cod.id,
        "shipment_id": shp.id,
        "seller_order_id": shp.seller_order_id,
        "expected_amount": str(cod.expected_amount),
        "collected_amount": str(cod.collected_amount),
        "variance_amount": str(cod.variance_amount),
        "status": cod.status,
    }
