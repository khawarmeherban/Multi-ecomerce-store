"""Catalog business helpers: category trees, pricing, stock, ratings, and image uploads."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Optional
import uuid

import cloudinary
import cloudinary.uploader
from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import BASE_DIR, get_settings
from app.models import (
    Category,
    Inventory,
    Product,
    ProductImage,
    ProductReview,
    ProductVariant,
)
from app.schemas.catalog import (
    CategoryResponse,
    ProductDetailResponse,
    ProductImageResponse,
    ProductListItemResponse,
    ProductSummaryCategory,
    ProductVariantResponse,
    ReviewResponse,
)

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB


def get_descendant_category_ids(db: Session, root_category_id: int) -> list[int]:
    """Return [root_category_id] plus all descendant subcategory IDs."""
    rows = db.execute(select(Category.id, Category.parent_id)).all()
    children_map: dict[Optional[int], list[int]] = defaultdict(list)
    for cat_id, parent_id in rows:
        children_map[parent_id].append(cat_id)

    collected: list[int] = []
    stack = [root_category_id]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        collected.append(current)
        stack.extend(children_map.get(current, []))
    return collected


def build_category_tree(
    db: Session,
    include_inactive: bool = False,
) -> list[CategoryResponse]:
    """Build hierarchical category list with product counts."""
    stmt = select(Category).order_by(Category.sort_order.asc(), Category.name.asc())
    if not include_inactive:
        stmt = stmt.where(Category.is_active.is_(True))
    categories = list(db.scalars(stmt).all())

    count_stmt = (
        select(Product.category_id, func.count(Product.id))
        .where(Product.is_active.is_(True), Product.approval_status == "approved")
        .group_by(Product.category_id)
    )
    direct_counts = dict(db.execute(count_stmt).all())

    nodes: dict[int, CategoryResponse] = {}
    for cat in categories:
        nodes[cat.id] = CategoryResponse(
            id=cat.id,
            parent_id=cat.parent_id,
            name=cat.name,
            slug=cat.slug,
            description=cat.description,
            image_url=cat.image_url,
            is_active=cat.is_active,
            sort_order=cat.sort_order,
            product_count=direct_counts.get(cat.id, 0),
            subcategories=[],
        )

    roots: list[CategoryResponse] = []
    for cat in categories:
        node = nodes[cat.id]
        if cat.parent_id and cat.parent_id in nodes:
            nodes[cat.parent_id].subcategories.append(node)
        else:
            roots.append(node)

    def _aggregate_counts(node: CategoryResponse) -> int:
        total = node.product_count
        for sub in node.subcategories:
            total += _aggregate_counts(sub)
        node.product_count = total
        return total

    for root in roots:
        _aggregate_counts(root)

    return roots


def get_base_effective_price(product: Product) -> Decimal:
    """Return discounted price if set, otherwise standard price."""
    return product.discount_price if product.discount_price is not None else product.price


def get_variant_unit_price(product: Product, variant: Optional[ProductVariant]) -> Decimal:
    """Compute final unit price for a product/variant combination."""
    base = get_base_effective_price(product)
    if variant is not None:
        return max(Decimal("0.00"), base + (variant.price_adjustment or Decimal("0.00")))
    return base


def format_variant_label(variant: Optional[ProductVariant]) -> Optional[str]:
    """Return human-readable variant label (e.g. 'M / Navy')."""
    if not variant:
        return None
    parts = [p for p in [variant.size, variant.color] if p]
    return " / ".join(parts) if parts else variant.sku


def get_available_stock(product: Product, variant: Optional[ProductVariant] = None) -> int:
    """Compute available stock for a specific variant or aggregate product."""
    if variant is not None:
        if variant.inventory:
            return max(0, variant.inventory.quantity - variant.inventory.reserved_quantity)
        return 0

    if not product.inventory_records:
        return 0
    return sum(
        max(0, inv.quantity - inv.reserved_quantity)
        for inv in product.inventory_records
    )


def get_primary_image_url(product: Product) -> Optional[str]:
    """Return primary product image URL or the first available gallery image."""
    if not product.images:
        return None
    for img in product.images:
        if img.is_primary:
            return img.image_url
    return product.images[0].image_url


def serialize_product_list_item(product: Product) -> ProductListItemResponse:
    """Map a Product ORM object (with category, images, inventory_records loaded) to list schema."""
    return ProductListItemResponse(
        id=product.id,
        name=product.name,
        slug=product.slug,
        sku=product.sku,
        brand=product.brand,
        short_description=product.short_description,
        price=product.price,
        discount_price=product.discount_price,
        effective_price=get_base_effective_price(product),
        is_active=product.is_active,
        is_featured=product.is_featured,
        is_trending=product.is_trending,
        is_best_seller=product.is_best_seller,
        rating_avg=product.rating_avg,
        review_count=product.review_count,
        sales_count=product.sales_count,
        available_stock=get_available_stock(product),
        primary_image=get_primary_image_url(product),
        category=ProductSummaryCategory(
            id=product.category.id,
            name=product.category.name,
            slug=product.category.slug,
        ),
        seller_id=product.seller_id,
        store_id=product.store_id,
        store_name=product.store.name if product.store else None,
        store_slug=product.store.slug if product.store else None,
        approval_status=product.approval_status,
        delivery_mode=product.delivery_mode,
        created_at=product.created_at,
    )


def serialize_product_detail(product: Product, reviews: list[ProductReview]) -> ProductDetailResponse:
    """Map a Product ORM object to full detail schema with images, variants, and reviews."""
    base_data = serialize_product_list_item(product).model_dump()
    variants_resp = [
        ProductVariantResponse(
            id=v.id,
            sku=v.sku,
            size=v.size,
            color=v.color,
            color_hex=v.color_hex,
            price_adjustment=v.price_adjustment,
            is_active=v.is_active,
            available_stock=get_available_stock(product, v),
            inventory_id=v.inventory.id if v.inventory else None,
        )
        for v in product.variants
    ]
    images_resp = [ProductImageResponse.model_validate(img) for img in product.images]
    reviews_resp = [
        ReviewResponse(
            id=rev.id,
            product_id=rev.product_id,
            user_id=rev.user_id,
            author_name=rev.user.full_name if rev.user else "Customer",
            rating=rev.rating,
            title=rev.title,
            comment=rev.comment,
            is_verified_purchase=rev.is_verified_purchase,
            is_approved=rev.is_approved,
            created_at=rev.created_at,
        )
        for rev in reviews
    ]
    return ProductDetailResponse(
        **base_data,
        description=product.description,
        images=images_resp,
        variants=variants_resp,
        reviews=reviews_resp,
    )


def recalculate_product_rating(db: Session, product_id: int) -> None:
    """Recompute average rating and count from approved reviews."""
    avg_val, count_val = db.execute(
        select(
            func.coalesce(func.avg(ProductReview.rating), 0),
            func.count(ProductReview.id),
        ).where(
            ProductReview.product_id == product_id,
            ProductReview.is_approved.is_(True),
        )
    ).one()
    product = db.get(Product, product_id)
    if product:
        product.rating_avg = Decimal(str(round(float(avg_val), 2)))
        product.review_count = int(count_val)


async def save_uploaded_image(file: UploadFile) -> str:
    """Upload an image to Cloudinary if configured, else save to local uploads/products."""
    filename = file.filename or "image.png"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported image format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}",
        )

    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded image is empty.")
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image exceeds the 5MB maximum file size.",
        )

    settings = get_settings()
    if settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET:
        cloudinary.config(
            cloud_name=settings.CLOUDINARY_CLOUD_NAME,
            api_key=settings.CLOUDINARY_API_KEY,
            api_secret=settings.CLOUDINARY_API_SECRET,
            secure=True,
        )
        result = cloudinary.uploader.upload(content, folder="novamart/products")
        return str(result["secure_url"])

    rel_dir = Path(settings.UPLOAD_DIR) / "products"
    target_dir = BASE_DIR / rel_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    generated_name = f"{uuid.uuid4().hex}{ext}"
    target_path = target_dir / generated_name
    target_path.write_bytes(content)
    return f"/uploads/products/{generated_name}"


def load_product_with_relations(db: Session, product_id: int) -> Optional[Product]:
    """Fetch a single product with category, images, variants, and inventory eagerly loaded."""
    return db.scalar(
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
        .execution_options(populate_existing=True)
    )
