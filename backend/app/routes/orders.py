"""Customer checkout, order history, tracking, and cancellation routes."""

import math
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import (
    checkout_rate_limiter,
    get_cart_session_id,
    require_customer,
)
from app.models import Order, SellerOrder, User
from app.schemas.common import PaginationMeta
from app.schemas.order import OrderCreateRequest, OrderListResponse, OrderResponse
from app.services.order_service import (
    create_order_from_cart,
    load_order_with_details,
    transition_order_status,
)

router = APIRouter(tags=["Orders & Checkout"])


@router.post(
    "/api/orders",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(checkout_rate_limiter)],
)
def place_order(
    payload: OrderCreateRequest,
    current_user: User = Depends(require_customer),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
    idempotency_key: Optional[str] = Header(
        default=None,
        alias="Idempotency-Key",
        min_length=16,
        max_length=80,
    ),
):
    """Create a new order from the customer's cart using server-calculated totals."""
    if not idempotency_key:
        return create_order_from_cart(db, user=current_user, payload=payload, session_id=session_id)

    existing = db.scalar(
        select(Order).where(
            Order.user_id == current_user.id,
            Order.idempotency_key == idempotency_key,
        )
    )
    if existing:
        return load_order_with_details(db, existing.id)

    try:
        return create_order_from_cart(
            db,
            user=current_user,
            payload=payload,
            session_id=session_id,
            idempotency_key=idempotency_key,
        )
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(Order).where(
                Order.user_id == current_user.id,
                Order.idempotency_key == idempotency_key,
            )
        )
        if existing:
            return load_order_with_details(db, existing.id)
        raise


@router.get("/api/orders", response_model=OrderListResponse)
def list_my_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """List paginated orders belonging strictly to the authenticated customer."""
    total_items = int(
        db.scalar(select(func.count(Order.id)).where(Order.user_id == current_user.id)) or 0
    )
    offset = (page - 1) * page_size
    orders = list(
        db.scalars(
            select(Order)
            .options(
                joinedload(Order.items),
                joinedload(Order.payments),
                joinedload(Order.seller_orders).joinedload(SellerOrder.items),
                joinedload(Order.seller_orders).joinedload(SellerOrder.shipments),
            )
            .where(Order.user_id == current_user.id)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .offset(offset)
            .limit(page_size)
        )
        .unique()
        .all()
    )
    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
    return OrderListResponse(
        items=[OrderResponse.model_validate(o) for o in orders],
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
        ),
    )


@router.get("/api/orders/{order_id}", response_model=OrderResponse)
def get_order_details(
    order_id: int,
    current_user: User = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """Fetch order details and tracking info (restricted to order owner or admin)."""
    order = load_order_with_details(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    is_admin = current_user.role and current_user.role.name == "admin"
    if order.user_id != current_user.id and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to view this order.",
        )
    return order


@router.post("/api/orders/{order_id}/cancel", response_model=OrderResponse)
def cancel_my_order(
    order_id: int,
    current_user: User = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """Allow customer to cancel their own pending/confirmed order and restore stock."""
    order = load_order_with_details(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    if order.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to cancel this order.",
        )
    if order.status not in {"pending", "confirmed"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Orders in '{order.status}' status can no longer be cancelled by the customer.",
        )
    return transition_order_status(db, order, new_status="cancelled")
