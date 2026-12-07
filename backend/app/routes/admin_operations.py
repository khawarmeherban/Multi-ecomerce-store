"""Admin dashboard analytics, orders, customers, coupons, reviews, and reporting routes."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import require_admin
from app.models import (
    Category,
    CodCollection,
    Coupon,
    Inventory,
    Order,
    OrderItem,
    Product,
    ProductReview,
    Role,
    Seller,
    SellerOrder,
    SellerSettlement,
    User,
)
from app.schemas.admin import (
    CategoryRevenuePoint,
    CouponCreateRequest,
    CouponResponse,
    CouponUpdateRequest,
    CustomerAdminResponse,
    CustomerStatusUpdateRequest,
    DailySalesPoint,
    DashboardRecentOrder,
    DashboardResponse,
    InventoryResponse,
    ReportsResponse,
    ReviewAdminUpdateRequest,
    TopSellingProductReport,
)
from app.schemas.catalog import ReviewResponse
from app.schemas.common import MessageResponse, PaginationMeta
from app.schemas.order import OrderListResponse, OrderResponse, OrderStatusUpdateRequest, SellerOrderResponse
from app.services.catalog_service import format_variant_label, recalculate_product_rating
from app.services.order_service import load_order_with_details, transition_order_status

router = APIRouter(
    prefix="/api/admin",
    tags=["Admin Dashboard & Operations"],
    dependencies=[Depends(require_admin)],
)


# ---------------------------------------------------------------------------
# Dashboard & Reports
# ---------------------------------------------------------------------------


@router.get("/dashboard", response_model=DashboardResponse)
def admin_dashboard(db: Session = Depends(get_db)):
    """Return executive store KPIs, low-stock alerts, recent orders, and 7-day sales analytics."""
    total_sales = db.scalar(
        select(func.coalesce(func.sum(Order.total_amount), 0)).where(Order.status != "cancelled")
    ) or Decimal("0.00")
    total_orders = int(db.scalar(select(func.count(Order.id))) or 0)
    total_customers = int(
        db.scalar(
            select(func.count(User.id))
            .join(Role, User.role_id == Role.id)
            .where(Role.name == "customer")
        )
        or 0
    )
    total_products = int(db.scalar(select(func.count(Product.id))) or 0)

    low_stock_rows = list(
        db.scalars(
            select(Inventory)
            .options(joinedload(Inventory.product), joinedload(Inventory.variant))
            .where((Inventory.quantity - Inventory.reserved_quantity) <= Inventory.low_stock_threshold)
            .order_by((Inventory.quantity - Inventory.reserved_quantity).asc())
            .limit(10)
        ).all()
    )
    low_stock_products = [
        InventoryResponse(
            id=inv.id,
            product_id=inv.product_id,
            product_name=inv.product.name,
            product_sku=inv.product.sku,
            variant_id=inv.variant_id,
            variant_label=format_variant_label(inv.variant),
            variant_sku=inv.variant.sku if inv.variant else None,
            quantity=inv.quantity,
            reserved_quantity=inv.reserved_quantity,
            available_quantity=max(0, inv.quantity - inv.reserved_quantity),
            low_stock_threshold=inv.low_stock_threshold,
            is_low_stock=True,
        )
        for inv in low_stock_rows
    ]

    recent = list(
        db.scalars(
            select(Order).order_by(Order.created_at.desc(), Order.id.desc()).limit(8)
        ).all()
    )
    recent_orders = [
        DashboardRecentOrder(
            id=o.id,
            order_number=o.order_number,
            customer_name=o.customer_name,
            status=o.status,
            payment_status=o.payment_status,
            total_amount=o.total_amount,
            created_at=o.created_at,
        )
        for o in recent
    ]

    since = datetime.now(timezone.utc) - timedelta(days=6)
    recent_active_orders = list(
        db.scalars(
            select(Order).where(Order.created_at >= since, Order.status != "cancelled")
        ).all()
    )
    daily_buckets: dict[str, tuple[int, Decimal]] = defaultdict(lambda: (0, Decimal("0.00")))
    for o in recent_active_orders:
        day_key = o.created_at.date().isoformat()
        cnt, rev = daily_buckets[day_key]
        daily_buckets[day_key] = (cnt + 1, rev + o.total_amount)

    analytics: list[DailySalesPoint] = []
    for offset_days in range(6, -1, -1):
        d_str = (datetime.now(timezone.utc) - timedelta(days=offset_days)).date().isoformat()
        cnt, rev = daily_buckets[d_str]
        analytics.append(DailySalesPoint(date=d_str, orders=cnt, revenue=rev.quantize(Decimal("0.01"))))

    return DashboardResponse(
        total_sales=Decimal(total_sales).quantize(Decimal("0.01")),
        total_orders=total_orders,
        total_customers=total_customers,
        total_products=total_products,
        low_stock_products=low_stock_products,
        recent_orders=recent_orders,
        sales_analytics=analytics,
    )


@router.get("/reports", response_model=ReportsResponse)
def admin_reports(db: Session = Depends(get_db)):
    """Return sales breakdown by status, top products, and category revenue."""
    non_cancelled = list(db.scalars(select(Order).where(Order.status != "cancelled")).all())
    total_revenue = sum((o.total_amount for o in non_cancelled), Decimal("0.00"))
    avg_order = (total_revenue / len(non_cancelled)).quantize(Decimal("0.01")) if non_cancelled else Decimal("0.00")

    status_counts_raw = db.execute(
        select(Order.status, func.count(Order.id)).group_by(Order.status)
    ).all()
    orders_by_status = {status_name: int(cnt) for status_name, cnt in status_counts_raw}

    top_rows = db.execute(
        select(
            Product.id,
            Product.name,
            Product.sku,
            func.coalesce(func.sum(OrderItem.quantity), 0).label("units"),
            func.coalesce(func.sum(OrderItem.line_total), 0).label("rev"),
        )
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(Order, OrderItem.order_id == Order.id)
        .where(Order.status != "cancelled")
        .group_by(Product.id, Product.name, Product.sku)
        .order_by(func.sum(OrderItem.line_total).desc())
        .limit(10)
    ).all()
    top_products = [
        TopSellingProductReport(
            product_id=pid,
            name=name,
            sku=sku,
            sales_count=int(units),
            revenue=Decimal(rev).quantize(Decimal("0.01")),
        )
        for pid, name, sku, units, rev in top_rows
    ]

    cat_rows = db.execute(
        select(
            Category.name,
            func.coalesce(func.sum(OrderItem.quantity), 0),
            func.coalesce(func.sum(OrderItem.line_total), 0),
        )
        .join(Product, Product.category_id == Category.id)
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(Order, OrderItem.order_id == Order.id)
        .where(Order.status != "cancelled")
        .group_by(Category.id, Category.name)
        .order_by(func.sum(OrderItem.line_total).desc())
    ).all()
    revenue_by_category = [
        CategoryRevenuePoint(
            category_name=cname,
            units_sold=int(units),
            revenue=Decimal(rev).quantize(Decimal("0.01")),
        )
        for cname, units, rev in cat_rows
    ]

    return ReportsResponse(
        total_revenue=total_revenue.quantize(Decimal("0.01")),
        average_order_value=avg_order,
        orders_by_status=orders_by_status,
        top_products=top_products,
        revenue_by_category=revenue_by_category,
    )


# ---------------------------------------------------------------------------
# Order Management
# ---------------------------------------------------------------------------


@router.get("/orders", response_model=OrderListResponse)
def admin_list_orders(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """List all customer orders with filtering by status or search term."""
    stmt = select(Order).options(
        joinedload(Order.items),
        joinedload(Order.payments),
        joinedload(Order.seller_orders).joinedload(SellerOrder.items),
        joinedload(Order.seller_orders).joinedload(SellerOrder.shipments),
    )
    if status_filter:
        stmt = stmt.where(Order.status == status_filter)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Order.order_number.ilike(term),
                Order.customer_name.ilike(term),
                Order.customer_email.ilike(term),
            )
        )

    count_subq = stmt.with_only_columns(Order.id).order_by(None).subquery()
    total_items = int(db.scalar(select(func.count()).select_from(count_subq)) or 0)
    offset = (page - 1) * page_size
    orders = list(
        db.scalars(stmt.order_by(Order.created_at.desc(), Order.id.desc()).offset(offset).limit(page_size))
        .unique()
        .all()
    )
    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
    return OrderListResponse(
        items=[OrderResponse.model_validate(o) for o in orders],
        meta=PaginationMeta(page=page, page_size=page_size, total_items=total_items, total_pages=total_pages),
    )


@router.get("/seller-orders", response_model=list[SellerOrderResponse])
def admin_list_seller_orders(
    seller_id: Optional[int] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    delivery_mode: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """List all split seller orders across the marketplace."""
    stmt = (
        select(SellerOrder)
        .options(joinedload(SellerOrder.items), joinedload(SellerOrder.shipments))
        .order_by(SellerOrder.created_at.desc(), SellerOrder.id.desc())
    )
    if seller_id is not None:
        stmt = stmt.where(SellerOrder.seller_id == seller_id)
    if status_filter:
        stmt = stmt.where(SellerOrder.status == status_filter)
    if delivery_mode:
        stmt = stmt.where(SellerOrder.delivery_mode == delivery_mode)
    rows = list(db.scalars(stmt).unique().all())
    return [SellerOrderResponse.model_validate(r) for r in rows]


@router.get("/marketplace-summary")
def admin_marketplace_summary(db: Session = Depends(get_db)):
    """Return multi-vendor marketplace KPIs (sellers, pending approvals, COD pipeline, commissions, settlements)."""
    total_sellers = int(db.scalar(select(func.count(Seller.id))) or 0)
    approved_sellers = int(db.scalar(select(func.count(Seller.id)).where(Seller.status == "approved")) or 0)
    pending_sellers = int(db.scalar(select(func.count(Seller.id)).where(Seller.status.in_(["pending", "under_review"]))) or 0)
    pending_products = int(db.scalar(select(func.count(Product.id)).where(Product.approval_status == "pending")) or 0)
    total_seller_orders = int(db.scalar(select(func.count(SellerOrder.id))) or 0)
    cod_pending = db.scalar(select(func.coalesce(func.sum(CodCollection.expected_amount), 0)).where(CodCollection.status == "pending")) or Decimal("0.00")
    cod_collected = db.scalar(select(func.coalesce(func.sum(CodCollection.collected_amount), 0)).where(CodCollection.status.in_(["collected", "handed_over"]))) or Decimal("0.00")
    cod_reconciled = db.scalar(select(func.coalesce(func.sum(CodCollection.collected_amount), 0)).where(CodCollection.status == "reconciled")) or Decimal("0.00")
    total_commission = db.scalar(select(func.coalesce(func.sum(SellerOrder.commission_amount), 0)).where(SellerOrder.payment_collection_status == "reconciled")) or Decimal("0.00")
    total_settled = db.scalar(select(func.coalesce(func.sum(SellerSettlement.net_payout_amount), 0)).where(SellerSettlement.status == "paid")) or Decimal("0.00")
    return {
        "total_sellers": total_sellers,
        "approved_sellers": approved_sellers,
        "pending_sellers": pending_sellers,
        "pending_products": pending_products,
        "total_seller_orders": total_seller_orders,
        "cod_pending_amount": str(Decimal(cod_pending).quantize(Decimal("0.01"))),
        "cod_unreconciled_collected": str(Decimal(cod_collected).quantize(Decimal("0.01"))),
        "cod_reconciled_amount": str(Decimal(cod_reconciled).quantize(Decimal("0.01"))),
        "reconciled_commission_revenue": str(Decimal(total_commission).quantize(Decimal("0.01"))),
        "total_settled_payouts": str(Decimal(total_settled).quantize(Decimal("0.01"))),
    }


@router.get("/orders/{order_id}", response_model=OrderResponse)
def admin_get_order(order_id: int, db: Session = Depends(get_db)):
    """Fetch complete order details for admin review."""
    order = load_order_with_details(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    return order


@router.patch("/orders/{order_id}/status", response_model=OrderResponse)
def admin_update_order_status(
    order_id: int,
    payload: OrderStatusUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update order fulfillment status, tracking number, and payment status."""
    order = load_order_with_details(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    return transition_order_status(
        db,
        order,
        new_status=payload.status,
        payment_status=payload.payment_status,
        tracking_number=payload.tracking_number,
    )


# ---------------------------------------------------------------------------
# Customer Management
# ---------------------------------------------------------------------------


@router.get("/customers", response_model=list[CustomerAdminResponse])
def admin_list_customers(
    search: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """List customer accounts with aggregated order count and lifetime spend."""
    stmt = (
        select(
            User,
            func.count(Order.id).label("order_count"),
            func.coalesce(func.sum(Order.total_amount), 0).label("total_spent"),
        )
        .join(Role, User.role_id == Role.id)
        .outerjoin(Order, (Order.user_id == User.id) & (Order.status != "cancelled"))
        .where(Role.name == "customer")
        .group_by(User.id)
        .order_by(User.created_at.desc())
    )
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(term), User.email.ilike(term)))

    rows = db.execute(stmt).all()
    return [
        CustomerAdminResponse(
            id=user.id,
            full_name=user.full_name,
            email=user.email,
            phone=user.phone,
            is_active=user.is_active,
            is_verified=user.is_verified,
            order_count=int(order_count),
            total_spent=Decimal(total_spent).quantize(Decimal("0.01")),
            created_at=user.created_at,
        )
        for user, order_count, total_spent in rows
    ]


@router.get("/customers/{customer_id}", response_model=dict)
def admin_get_customer_detail(customer_id: int, db: Session = Depends(get_db)):
    """Return customer profile summary and their full order history."""
    customer = db.scalar(
        select(User).options(joinedload(User.role)).where(User.id == customer_id)
    )
    if not customer or (customer.role and customer.role.name != "customer"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")

    orders = list(
        db.scalars(
            select(Order)
            .options(joinedload(Order.items), joinedload(Order.payments))
            .where(Order.user_id == customer.id)
            .order_by(Order.created_at.desc())
        )
        .unique()
        .all()
    )
    total_spent = sum((o.total_amount for o in orders if o.status != "cancelled"), Decimal("0.00"))
    return {
        "customer": CustomerAdminResponse(
            id=customer.id,
            full_name=customer.full_name,
            email=customer.email,
            phone=customer.phone,
            is_active=customer.is_active,
            is_verified=customer.is_verified,
            order_count=len(orders),
            total_spent=total_spent.quantize(Decimal("0.01")),
            created_at=customer.created_at,
        ),
        "orders": [OrderResponse.model_validate(o) for o in orders],
    }


@router.patch("/customers/{customer_id}/status", response_model=CustomerAdminResponse)
def admin_toggle_customer_status(
    customer_id: int,
    payload: CustomerStatusUpdateRequest,
    db: Session = Depends(get_db),
):
    """Activate or deactivate a customer account."""
    customer = db.scalar(select(User).options(joinedload(User.role)).where(User.id == customer_id))
    if not customer or (customer.role and customer.role.name != "customer"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")

    customer.is_active = payload.is_active
    db.commit()
    db.refresh(customer)

    order_count, total_spent = db.execute(
        select(func.count(Order.id), func.coalesce(func.sum(Order.total_amount), 0)).where(
            Order.user_id == customer.id,
            Order.status != "cancelled",
        )
    ).one()
    return CustomerAdminResponse(
        id=customer.id,
        full_name=customer.full_name,
        email=customer.email,
        phone=customer.phone,
        is_active=customer.is_active,
        is_verified=customer.is_verified,
        order_count=int(order_count),
        total_spent=Decimal(total_spent).quantize(Decimal("0.01")),
        created_at=customer.created_at,
    )


# ---------------------------------------------------------------------------
# Coupons & Reviews Management
# ---------------------------------------------------------------------------


@router.get("/coupons", response_model=list[CouponResponse])
def admin_list_coupons(db: Session = Depends(get_db)):
    """List all promotional coupons."""
    return list(db.scalars(select(Coupon).order_by(Coupon.created_at.desc())).all())


@router.post("/coupons", response_model=CouponResponse, status_code=status.HTTP_201_CREATED)
def admin_create_coupon(payload: CouponCreateRequest, db: Session = Depends(get_db)):
    """Create a new promotional coupon code."""
    code = payload.code.strip().upper()
    if db.scalar(select(Coupon.id).where(Coupon.code == code)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Coupon code already exists.")

    if payload.discount_type == "percentage" and payload.discount_value > Decimal("100"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Percentage coupon value cannot exceed 100.",
        )

    coupon = Coupon(
        code=code,
        description=payload.description,
        discount_type=payload.discount_type,
        discount_value=payload.discount_value,
        min_order_amount=payload.min_order_amount,
        max_discount_amount=payload.max_discount_amount,
        usage_limit=payload.usage_limit,
        valid_from=payload.valid_from,
        valid_until=payload.valid_until,
        is_active=payload.is_active,
    )
    db.add(coupon)
    db.commit()
    db.refresh(coupon)
    return coupon


@router.put("/coupons/{coupon_id}", response_model=CouponResponse)
def admin_update_coupon(coupon_id: int, payload: CouponUpdateRequest, db: Session = Depends(get_db)):
    """Update coupon settings."""
    coupon = db.get(Coupon, coupon_id)
    if not coupon:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Coupon not found.")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(coupon, key, value)

    if coupon.discount_type == "percentage" and coupon.discount_value > Decimal("100"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Percentage coupon value cannot exceed 100.",
        )

    db.commit()
    db.refresh(coupon)
    return coupon


@router.delete("/coupons/{coupon_id}", response_model=MessageResponse)
def admin_delete_coupon(coupon_id: int, db: Session = Depends(get_db)):
    """Delete a coupon."""
    coupon = db.get(Coupon, coupon_id)
    if not coupon:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Coupon not found.")
    db.delete(coupon)
    db.commit()
    return MessageResponse(message="Coupon deleted successfully.")


@router.get("/reviews", response_model=list[ReviewResponse])
def admin_list_reviews(db: Session = Depends(get_db)):
    """List all customer product reviews for moderation."""
    reviews = list(
        db.scalars(
            select(ProductReview)
            .options(joinedload(ProductReview.user))
            .order_by(ProductReview.created_at.desc())
        ).all()
    )
    return [
        ReviewResponse(
            id=r.id,
            product_id=r.product_id,
            user_id=r.user_id,
            author_name=r.user.full_name if r.user else "Customer",
            rating=r.rating,
            title=r.title,
            comment=r.comment,
            is_verified_purchase=r.is_verified_purchase,
            is_approved=r.is_approved,
            created_at=r.created_at,
        )
        for r in reviews
    ]


@router.patch("/reviews/{review_id}", response_model=ReviewResponse)
def admin_moderate_review(
    review_id: int,
    payload: ReviewAdminUpdateRequest,
    db: Session = Depends(get_db),
):
    """Approve or hide a product review and recalculate the product rating."""
    review = db.scalar(
        select(ProductReview).options(joinedload(ProductReview.user)).where(ProductReview.id == review_id)
    )
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found.")

    review.is_approved = payload.is_approved
    db.flush()
    recalculate_product_rating(db, review.product_id)
    db.commit()
    db.refresh(review)

    return ReviewResponse(
        id=review.id,
        product_id=review.product_id,
        user_id=review.user_id,
        author_name=review.user.full_name if review.user else "Customer",
        rating=review.rating,
        title=review.title,
        comment=review.comment,
        is_verified_purchase=review.is_verified_purchase,
        is_approved=review.is_approved,
        created_at=review.created_at,
    )


@router.delete("/reviews/{review_id}", response_model=MessageResponse)
def admin_delete_review(review_id: int, db: Session = Depends(get_db)):
    """Delete a review and recalculate the product rating."""
    review = db.get(ProductReview, review_id)
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found.")
    product_id = review.product_id
    db.delete(review)
    db.flush()
    recalculate_product_rating(db, product_id)
    db.commit()
    return MessageResponse(message="Review deleted successfully.")
