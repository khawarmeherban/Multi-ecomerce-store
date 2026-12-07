"""Support tickets, customer/seller queries, escalations, and buyer return request routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import get_current_user, require_customer, require_permissions
from app.models import Order, ReturnRequest, SellerOrder, SupportMessage, SupportTicket, User
from app.services.rbac_service import create_notification, get_user_role_names, log_audit

router = APIRouter(tags=["Support & Returns"])


class SupportMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_id: int
    sender_id: int
    sender_name: Optional[str] = None
    message: str
    is_internal: bool
    created_at: datetime


class SupportTicketOut(BaseModel):
    id: int
    ticket_number: str
    user_id: int
    user_name: Optional[str] = None
    user_email: Optional[str] = None
    order_id: Optional[int] = None
    seller_order_id: Optional[int] = None
    assigned_agent_id: Optional[int] = None
    subject: str
    category: str
    priority: str
    status: str
    is_escalated: bool
    escalation_reason: Optional[str] = None
    created_at: datetime
    messages: list[SupportMessageOut] = Field(default_factory=list)


class TicketCreateRequest(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    message: str = Field(min_length=3, max_length=4000)
    category: str = Field(default="general", max_length=40)
    priority: str = Field(default="medium")
    order_id: Optional[int] = None
    seller_order_id: Optional[int] = None


class TicketReplyRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    is_internal: bool = False


class TicketUpdateRequest(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None
    is_escalated: Optional[bool] = None
    escalation_reason: Optional[str] = None


class ReturnCreateRequest(BaseModel):
    seller_order_id: int
    reason: str = Field(min_length=5, max_length=1500)


class ReturnReviewRequest(BaseModel):
    status: str
    resolution_notes: Optional[str] = None


class ReturnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    parent_order_id: int
    seller_order_id: int
    buyer_id: int
    reason: str
    status: str
    resolution_notes: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    created_at: datetime


def _serialize_ticket(t: SupportTicket, include_internal: bool) -> SupportTicketOut:
    msgs = [
        SupportMessageOut(
            id=m.id,
            ticket_id=m.ticket_id,
            sender_id=m.sender_id,
            sender_name=m.sender.full_name if m.sender else None,
            message=m.message,
            is_internal=m.is_internal,
            created_at=m.created_at,
        )
        for m in t.messages
        if include_internal or not m.is_internal
    ]
    return SupportTicketOut(
        id=t.id,
        ticket_number=t.ticket_number,
        user_id=t.user_id,
        user_name=t.user.full_name if t.user else None,
        user_email=t.user.email if t.user else None,
        order_id=t.order_id,
        seller_order_id=t.seller_order_id,
        assigned_agent_id=t.assigned_agent_id,
        subject=t.subject,
        category=t.category,
        priority=t.priority,
        status=t.status,
        is_escalated=t.is_escalated,
        escalation_reason=t.escalation_reason,
        created_at=t.created_at,
        messages=msgs,
    )


def _load_ticket(db: Session, ticket_id: int) -> Optional[SupportTicket]:
    return db.scalar(
        select(SupportTicket)
        .options(
            joinedload(SupportTicket.user),
            joinedload(SupportTicket.messages).joinedload(SupportMessage.sender),
        )
        .where(SupportTicket.id == ticket_id)
        .execution_options(populate_existing=True)
    )


@router.post("/api/support/tickets", response_model=SupportTicketOut, status_code=status.HTTP_201_CREATED)
def create_support_ticket(
    payload: TicketCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.priority not in {"low", "medium", "high", "urgent"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid priority.")
    ticket_num = f"TKT-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    ticket = SupportTicket(
        ticket_number=ticket_num,
        user_id=current_user.id,
        order_id=payload.order_id,
        seller_order_id=payload.seller_order_id,
        subject=payload.subject.strip(),
        category=payload.category.strip(),
        priority=payload.priority,
        status="open",
    )
    db.add(ticket)
    db.flush()
    db.add(SupportMessage(ticket_id=ticket.id, sender_id=current_user.id, message=payload.message.strip(), is_internal=False))
    db.commit()
    return _serialize_ticket(_load_ticket(db, ticket.id), include_internal=False)


@router.get("/api/support/tickets", response_model=list[SupportTicketOut])
def list_support_tickets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    escalated_only: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Support agents & admins see all tickets; buyers/sellers see only their own tickets."""
    roles = get_user_role_names(current_user)
    is_support = bool(roles.intersection({"support_agent", "admin", "super_admin"}))
    stmt = (
        select(SupportTicket)
        .options(
            joinedload(SupportTicket.user),
            joinedload(SupportTicket.messages).joinedload(SupportMessage.sender),
        )
        .order_by(SupportTicket.created_at.desc(), SupportTicket.id.desc())
    )
    if not is_support:
        stmt = stmt.where(SupportTicket.user_id == current_user.id)
    if status_filter:
        stmt = stmt.where(SupportTicket.status == status_filter)
    if escalated_only:
        stmt = stmt.where(SupportTicket.is_escalated.is_(True))
    tickets = list(db.scalars(stmt).unique().all())
    return [_serialize_ticket(t, include_internal=is_support) for t in tickets]


@router.post("/api/support/tickets/{ticket_id}/messages", response_model=SupportTicketOut)
def reply_support_ticket(
    ticket_id: int,
    payload: TicketReplyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ticket = _load_ticket(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    roles = get_user_role_names(current_user)
    is_support = bool(roles.intersection({"support_agent", "admin", "super_admin"}))
    if not is_support and ticket.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this ticket.")

    db.add(
        SupportMessage(
            ticket_id=ticket.id,
            sender_id=current_user.id,
            message=payload.message.strip(),
            is_internal=payload.is_internal if is_support else False,
        )
    )
    if is_support and ticket.status == "open":
        ticket.status = "in_progress"
        ticket.assigned_agent_id = ticket.assigned_agent_id or current_user.id
        if not payload.is_internal:
            create_notification(
                db,
                user_id=ticket.user_id,
                title=f"Support Reply on {ticket.ticket_number}",
                message=payload.message.strip()[:200],
                notification_type="info",
            )
    db.commit()
    return _serialize_ticket(_load_ticket(db, ticket.id), include_internal=is_support)


@router.patch("/api/support/tickets/{ticket_id}", response_model=SupportTicketOut)
def update_support_ticket(
    ticket_id: int,
    payload: TicketUpdateRequest,
    current_user: User = Depends(require_permissions("support:manage_tickets")),
    db: Session = Depends(get_db),
):
    ticket = _load_ticket(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if payload.status is not None:
        if payload.status not in {"open", "in_progress", "escalated", "resolved", "closed"}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid ticket status.")
        ticket.status = payload.status
    if payload.priority is not None:
        ticket.priority = payload.priority
    if payload.is_escalated is not None:
        ticket.is_escalated = payload.is_escalated
        if payload.is_escalated:
            ticket.status = "escalated"
    if payload.escalation_reason is not None:
        ticket.escalation_reason = payload.escalation_reason.strip()
    ticket.assigned_agent_id = ticket.assigned_agent_id or current_user.id
    log_audit(db, actor_id=current_user.id, action="support.ticket.updated", entity_type="support_ticket", entity_id=ticket.id, details={"status": ticket.status, "escalated": ticket.is_escalated})
    db.commit()
    return _serialize_ticket(_load_ticket(db, ticket.id), include_internal=True)


@router.get("/api/support/orders/lookup")
def support_lookup_order(
    order_number: str = Query(min_length=2),
    _: User = Depends(require_permissions("support:manage_tickets")),
    db: Session = Depends(get_db),
):
    """Allow support agents to inspect parent order + split seller orders by order number."""
    order = db.scalar(
        select(Order)
        .options(joinedload(Order.seller_orders).joinedload(SellerOrder.shipments), joinedload(Order.items))
        .where(Order.order_number.ilike(f"%{order_number.strip()}%"))
    )
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    return {
        "id": order.id,
        "order_number": order.order_number,
        "customer_name": order.customer_name,
        "customer_email": order.customer_email,
        "status": order.status,
        "payment_status": order.payment_status,
        "total_amount": str(order.total_amount),
        "seller_orders": [
            {
                "id": so.id,
                "seller_order_number": so.seller_order_number,
                "status": so.status,
                "delivery_mode": so.delivery_mode,
                "cod_amount": str(so.cod_amount),
                "payment_collection_status": so.payment_collection_status,
                "settlement_status": so.settlement_status,
            }
            for so in order.seller_orders
        ],
    }


# ---------------------------------------------------------------------------
# Buyer Return Requests
# ---------------------------------------------------------------------------


@router.post("/api/returns", response_model=ReturnOut, status_code=status.HTTP_201_CREATED)
def create_return_request(
    payload: ReturnCreateRequest,
    current_user: User = Depends(require_customer),
    db: Session = Depends(get_db),
):
    so = db.scalar(
        select(SellerOrder).options(joinedload(SellerOrder.parent_order)).where(SellerOrder.id == payload.seller_order_id)
    )
    if not so or not so.parent_order or so.parent_order.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller order not found.")
    if so.status != "delivered":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only delivered seller orders can be returned.")

    ret = ReturnRequest(
        parent_order_id=so.parent_order_id,
        seller_order_id=so.id,
        buyer_id=current_user.id,
        reason=payload.reason.strip(),
        status="requested",
    )
    db.add(ret)
    db.commit()
    db.refresh(ret)
    return ret


@router.get("/api/returns", response_model=list[ReturnOut])
def list_returns(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(current_user)
    stmt = select(ReturnRequest).order_by(ReturnRequest.created_at.desc())
    if not roles.intersection({"support_agent", "admin", "super_admin"}):
        stmt = stmt.where(ReturnRequest.buyer_id == current_user.id)
    return list(db.scalars(stmt).all())


@router.patch("/api/returns/{return_id}", response_model=ReturnOut)
def review_return_request(
    return_id: int,
    payload: ReturnReviewRequest,
    current_user: User = Depends(require_permissions("support:manage_tickets")),
    db: Session = Depends(get_db),
):
    ret = db.get(ReturnRequest, return_id)
    if not ret:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Return request not found.")
    if payload.status not in {"approved", "rejected", "completed"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid return status.")
    ret.status = payload.status
    ret.resolution_notes = payload.resolution_notes
    ret.reviewed_by = current_user.id
    ret.reviewed_at = datetime.now(timezone.utc)
    if payload.status == "completed":
        so = db.get(SellerOrder, ret.seller_order_id)
        if so:
            so.status = "returned"
    db.commit()
    db.refresh(ret)
    return ret
