"""Public product, search, filter, and review routes."""

from decimal import Decimal
import math
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import get_current_user
from app.models import (
    Category,
    Inventory,
    Order,
    OrderItem,
    Product,
    ProductReview,
    ProductVariant,
    Seller,
    Store,
    User,
)
from app.schemas.catalog import (
    PaginatedProductsResponse,
    ProductDetailResponse,
    ProductListItemResponse,
    ReviewCreateRequest,
    ReviewResponse,
)
from app.schemas.common import PaginationMeta
from app.services.catalog_service import (
    get_descendant_category_ids,
    recalculate_product_rating,
    serialize_product_detail,
    serialize_product_list_item,
)

router = APIRouter(tags=["Products & Reviews"])


def query_filtered_products(
    db: Session,
    *,
    category_id: Optional[int] = None,
    category_slug: Optional[str] = None,
    min_price: Optional[Decimal] = None,
    max_price: Optional[Decimal] = None,
    search: Optional[str] = None,
    featured: Optional[bool] = None,
    trending: Optional[bool] = None,
    best_seller: Optional[bool] = None,
    in_stock: Optional[bool] = None,
    sort: Literal["newest", "price_asc", "price_desc", "popular", "rating"] = "newest",
    page: int = 1,
    page_size: int = 12,
) -> PaginatedProductsResponse:
    """Shared filter, sort, and pagination query for catalog and category endpoints."""
    effective_price_expr = func.coalesce(Product.discount_price, Product.price)

    base_stmt: Select[tuple[Product]] = (
        select(Product)
        .outerjoin(Seller, Product.seller_id == Seller.id)
        .outerjoin(Store, Product.store_id == Store.id)
        .options(
            joinedload(Product.category),
            joinedload(Product.store),
            joinedload(Product.images),
            joinedload(Product.inventory_records),
        )
        .where(
            Product.is_active.is_(True),
            Product.approval_status == "approved",
            or_(Product.seller_id.is_(None), Seller.status == "approved"),
            or_(Product.store_id.is_(None), Store.is_active.is_(True)),
        )
    )

    if category_slug and category_id is None:
        cat = db.scalar(select(Category).where(Category.slug == category_slug, Category.is_active.is_(True)))
        if not cat:
            return PaginatedProductsResponse(
                items=[],
                meta=PaginationMeta(page=page, page_size=page_size, total_items=0, total_pages=0),
            )
        category_id = cat.id

    if category_id is not None:
        cat_ids = get_descendant_category_ids(db, category_id)
        base_stmt = base_stmt.where(Product.category_id.in_(cat_ids))

    if min_price is not None:
        base_stmt = base_stmt.where(effective_price_expr >= min_price)
    if max_price is not None:
        base_stmt = base_stmt.where(effective_price_expr <= max_price)

    if search:
        term = f"%{search.strip()}%"
        base_stmt = base_stmt.where(
            or_(
                Product.name.ilike(term),
                Product.short_description.ilike(term),
                Product.description.ilike(term),
                Product.brand.ilike(term),
                Product.sku.ilike(term),
            )
        )

    if featured is not None:
        base_stmt = base_stmt.where(Product.is_featured.is_(featured))
    if trending is not None:
        base_stmt = base_stmt.where(Product.is_trending.is_(trending))
    if best_seller is not None:
        base_stmt = base_stmt.where(Product.is_best_seller.is_(best_seller))

    if in_stock is True:
        in_stock_ids = (
            select(Inventory.product_id)
            .where((Inventory.quantity - Inventory.reserved_quantity) > 0)
            .distinct()
        )
        base_stmt = base_stmt.where(Product.id.in_(in_stock_ids))

    # Count total matching rows before pagination
    count_subq = base_stmt.with_only_columns(Product.id).order_by(None).subquery()
    total_items = int(db.scalar(select(func.count()).select_from(count_subq)) or 0)

    if sort == "price_asc":
        base_stmt = base_stmt.order_by(effective_price_expr.asc(), Product.id.desc())
    elif sort == "price_desc":
        base_stmt = base_stmt.order_by(effective_price_expr.desc(), Product.id.desc())
    elif sort == "popular":
        base_stmt = base_stmt.order_by(Product.sales_count.desc(), Product.rating_avg.desc(), Product.id.desc())
    elif sort == "rating":
        base_stmt = base_stmt.order_by(Product.rating_avg.desc(), Product.review_count.desc(), Product.id.desc())
    else:
        base_stmt = base_stmt.order_by(Product.created_at.desc(), Product.id.desc())

    offset = (page - 1) * page_size
    products = list(db.scalars(base_stmt.offset(offset).limit(page_size)).unique().all())
    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0

    return PaginatedProductsResponse(
        items=[serialize_product_list_item(p) for p in products],
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
        ),
    )


@router.get("/api/products", response_model=PaginatedProductsResponse)
def list_products(
    category_id: Optional[int] = None,
    category_slug: Optional[str] = None,
    min_price: Optional[Decimal] = Query(default=None, ge=0),
    max_price: Optional[Decimal] = Query(default=None, ge=0),
    search: Optional[str] = None,
    featured: Optional[bool] = None,
    trending: Optional[bool] = None,
    best_seller: Optional[bool] = None,
    in_stock: Optional[bool] = None,
    sort: Literal["newest", "price_asc", "price_desc", "popular", "rating"] = "newest",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=60),
    db: Session = Depends(get_db),
):
    """List active products with filtering, sorting, and pagination."""
    return query_filtered_products(
        db,
        category_id=category_id,
        category_slug=category_slug,
        min_price=min_price,
        max_price=max_price,
        search=search,
        featured=featured,
        trending=trending,
        best_seller=best_seller,
        in_stock=in_stock,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get("/api/products/search", response_model=PaginatedProductsResponse)
def search_products(
    q: str = Query(min_length=1, max_length=120),
    category_id: Optional[int] = None,
    min_price: Optional[Decimal] = Query(default=None, ge=0),
    max_price: Optional[Decimal] = Query(default=None, ge=0),
    sort: Literal["newest", "price_asc", "price_desc", "popular", "rating"] = "popular",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=60),
    db: Session = Depends(get_db),
):
    """Search active products by keyword across name, brand, description, and SKU."""
    return query_filtered_products(
        db,
        category_id=category_id,
        min_price=min_price,
        max_price=max_price,
        search=q,
        sort=sort,
        page=page,
        page_size=page_size,
    )


def _fetch_active_product_detail(db: Session, product: Optional[Product]) -> ProductDetailResponse:
    if not product or not product.is_active or product.approval_status != "approved":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    if product.seller and product.seller.status != "approved":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    if product.store and not product.store.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    reviews = list(
        db.scalars(
            select(ProductReview)
            .options(joinedload(ProductReview.user))
            .where(
                ProductReview.product_id == product.id,
                ProductReview.is_approved.is_(True),
            )
            .order_by(ProductReview.created_at.desc())
        ).all()
    )
    return serialize_product_detail(product, reviews)


@router.get("/api/products/slug/{slug}", response_model=ProductDetailResponse)
def get_product_by_slug(slug: str, db: Session = Depends(get_db)):
    """Retrieve full product details by URL slug."""
    product = db.scalar(
        select(Product)
        .options(
            joinedload(Product.category),
            joinedload(Product.store),
            joinedload(Product.seller),
            joinedload(Product.images),
            joinedload(Product.variants).joinedload(ProductVariant.inventory),
            joinedload(Product.inventory_records),
        )
        .where(Product.slug == slug)
    )
    return _fetch_active_product_detail(db, product)


@router.get("/api/products/{product_id}", response_model=ProductDetailResponse)
def get_product_by_id(product_id: int, db: Session = Depends(get_db)):
    """Retrieve full product details by product ID."""
    product = db.scalar(
        select(Product)
        .options(
            joinedload(Product.category),
            joinedload(Product.store),
            joinedload(Product.seller),
            joinedload(Product.images),
            joinedload(Product.variants).joinedload(ProductVariant.inventory),
            joinedload(Product.inventory_records),
        )
        .where(Product.id == product_id)
    )
    return _fetch_active_product_detail(db, product)


@router.get("/api/products/{product_id}/related", response_model=list[ProductListItemResponse])
def get_related_products(
    product_id: int,
    limit: int = Query(default=4, ge=1, le=12),
    db: Session = Depends(get_db),
):
    """Fetch related active products from the same category."""
    product = db.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    related = list(
        db.scalars(
            select(Product)
            .options(
                joinedload(Product.category),
                joinedload(Product.store),
                joinedload(Product.images),
                joinedload(Product.inventory_records),
            )
            .where(
                Product.category_id == product.category_id,
                Product.id != product.id,
                Product.is_active.is_(True),
                Product.approval_status == "approved",
            )
            .order_by(Product.sales_count.desc(), Product.rating_avg.desc())
            .limit(limit)
        )
        .unique()
        .all()
    )
    return [serialize_product_list_item(p) for p in related]


@router.get("/api/products/{product_id}/reviews", response_model=list[ReviewResponse])
def list_product_reviews(product_id: int, db: Session = Depends(get_db)):
    """List approved customer reviews for a product."""
    product = db.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    reviews = list(
        db.scalars(
            select(ProductReview)
            .options(joinedload(ProductReview.user))
            .where(
                ProductReview.product_id == product_id,
                ProductReview.is_approved.is_(True),
            )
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


@router.post(
    "/api/products/{product_id}/reviews",
    response_model=ReviewResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_product_review(
    product_id: int,
    payload: ReviewCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create or update a customer review and recalculate product rating."""
    product = db.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    verified_order_id = db.scalar(
        select(Order.id)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(
            Order.user_id == current_user.id,
            Order.status != "cancelled",
            OrderItem.product_id == product_id,
        )
        .limit(1)
    )

    review = db.scalar(
        select(ProductReview).where(
            ProductReview.product_id == product_id,
            ProductReview.user_id == current_user.id,
        )
    )
    if review:
        review.rating = payload.rating
        review.title = payload.title.strip() if payload.title else None
        review.comment = payload.comment.strip() if payload.comment else None
        if verified_order_id and not review.order_id:
            review.order_id = verified_order_id
            review.is_verified_purchase = True
    else:
        review = ProductReview(
            product_id=product_id,
            user_id=current_user.id,
            order_id=verified_order_id,
            rating=payload.rating,
            title=payload.title.strip() if payload.title else None,
            comment=payload.comment.strip() if payload.comment else None,
            is_verified_purchase=verified_order_id is not None,
            is_approved=True,
        )
        db.add(review)

    db.flush()
    recalculate_product_rating(db, product_id)
    db.commit()
    db.refresh(review)

    return ReviewResponse(
        id=review.id,
        product_id=review.product_id,
        user_id=review.user_id,
        author_name=current_user.full_name,
        rating=review.rating,
        title=review.title,
        comment=review.comment,
        is_verified_purchase=review.is_verified_purchase,
        is_approved=review.is_approved,
        created_at=review.created_at,
    )
