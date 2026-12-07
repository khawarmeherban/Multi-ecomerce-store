"""Admin category, product, image, variant, and inventory management routes."""

from datetime import datetime, timezone
import math
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import get_current_user, require_admin
from app.models import (
    Category,
    Inventory,
    OrderItem,
    Product,
    ProductImage,
    ProductVariant,
    Seller,
    Store,
    User,
)
from app.services.rbac_service import create_notification, log_audit
from app.schemas.admin import InventoryResponse, InventoryUpdateRequest
from app.schemas.catalog import (
    CategoryCreateRequest,
    CategoryResponse,
    CategoryUpdateRequest,
    PaginatedProductsResponse,
    ProductCreateRequest,
    ProductDetailResponse,
    ProductImageResponse,
    ProductUpdateRequest,
    ProductVariantCreateRequest,
    ProductVariantResponse,
    ProductVariantUpdateRequest,
)
from app.schemas.common import MessageResponse, PaginationMeta
from app.services.catalog_service import (
    build_category_tree,
    format_variant_label,
    get_descendant_category_ids,
    load_product_with_relations,
    save_uploaded_image,
    serialize_product_detail,
    serialize_product_list_item,
)
from app.utils.security import slugify

router = APIRouter(
    prefix="/api/admin",
    tags=["Admin Catalog & Inventory"],
    dependencies=[Depends(require_admin)],
)


def _unique_slug(db: Session, model, base_slug: str, exclude_id: Optional[int] = None) -> str:
    candidate = base_slug or "item"
    suffix = 1
    while True:
        stmt = select(model.id).where(model.slug == candidate)
        if exclude_id is not None:
            stmt = stmt.where(model.id != exclude_id)
        if not db.scalar(stmt):
            return candidate
        suffix += 1
        candidate = f"{base_slug}-{suffix}"


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


@router.get("/categories", response_model=list[CategoryResponse])
def admin_list_categories(db: Session = Depends(get_db)):
    """List all categories and subcategories including inactive ones."""
    return build_category_tree(db, include_inactive=True)


@router.post("/categories", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def admin_create_category(payload: CategoryCreateRequest, db: Session = Depends(get_db)):
    """Create a category or subcategory."""
    if payload.parent_id is not None:
        parent = db.get(Category, payload.parent_id)
        if not parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent category not found.")

    raw_slug = payload.slug.strip() if payload.slug else slugify(payload.name)
    slug = _unique_slug(db, Category, raw_slug)

    category = Category(
        parent_id=payload.parent_id,
        name=payload.name.strip(),
        slug=slug,
        description=payload.description,
        image_url=payload.image_url,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    db.add(category)
    db.commit()
    db.refresh(category)

    return CategoryResponse(
        id=category.id,
        parent_id=category.parent_id,
        name=category.name,
        slug=category.slug,
        description=category.description,
        image_url=category.image_url,
        is_active=category.is_active,
        sort_order=category.sort_order,
        product_count=0,
        subcategories=[],
    )


@router.put("/categories/{category_id}", response_model=CategoryResponse)
def admin_update_category(
    category_id: int,
    payload: CategoryUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update a category or move it under another parent category."""
    category = db.get(Category, category_id)
    if not category:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    update_data = payload.model_dump(exclude_unset=True)
    if "parent_id" in update_data:
        new_parent_id = update_data["parent_id"]
        if new_parent_id == category_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A category cannot be its own parent.",
            )
        if new_parent_id is not None and not db.get(Category, new_parent_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent category not found.")

    if "slug" in update_data and update_data["slug"]:
        update_data["slug"] = _unique_slug(db, Category, slugify(update_data["slug"]), exclude_id=category_id)
    elif "name" in update_data and "slug" not in update_data:
        update_data["name"] = update_data["name"].strip()

    for key, value in update_data.items():
        setattr(category, key, value)

    db.commit()
    db.refresh(category)
    return CategoryResponse(
        id=category.id,
        parent_id=category.parent_id,
        name=category.name,
        slug=category.slug,
        description=category.description,
        image_url=category.image_url,
        is_active=category.is_active,
        sort_order=category.sort_order,
        product_count=0,
        subcategories=[],
    )


@router.delete("/categories/{category_id}", response_model=MessageResponse)
def admin_delete_category(category_id: int, db: Session = Depends(get_db)):
    """Delete a category if it has no products or subcategories."""
    category = db.get(Category, category_id)
    if not category:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    has_children = db.scalar(select(Category.id).where(Category.parent_id == category_id).limit(1))
    if has_children:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete category with existing subcategories.",
        )

    has_products = db.scalar(select(Product.id).where(Product.category_id == category_id).limit(1))
    if has_products:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete category that still contains products.",
        )

    db.delete(category)
    db.commit()
    return MessageResponse(message="Category deleted successfully.")


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


@router.get("/products", response_model=PaginatedProductsResponse)
def admin_list_products(
    search: Optional[str] = None,
    category_id: Optional[int] = None,
    is_active: Optional[bool] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """List all products for admin management including inactive items."""
    stmt = select(Product).options(
        joinedload(Product.category),
        joinedload(Product.store),
        joinedload(Product.images),
        joinedload(Product.inventory_records),
    )
    if category_id is not None:
        stmt = stmt.where(Product.category_id.in_(get_descendant_category_ids(db, category_id)))
    if is_active is not None:
        stmt = stmt.where(Product.is_active.is_(is_active))
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(Product.name.ilike(term), Product.sku.ilike(term), Product.brand.ilike(term))
        )

    count_subq = stmt.with_only_columns(Product.id).order_by(None).subquery()
    total_items = int(db.scalar(select(func.count()).select_from(count_subq)) or 0)
    offset = (page - 1) * page_size
    products = list(
        db.scalars(stmt.order_by(Product.created_at.desc(), Product.id.desc()).offset(offset).limit(page_size))
        .unique()
        .all()
    )
    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
    return PaginatedProductsResponse(
        items=[serialize_product_list_item(p) for p in products],
        meta=PaginationMeta(page=page, page_size=page_size, total_items=total_items, total_pages=total_pages),
    )


@router.get("/products/{product_id}", response_model=ProductDetailResponse)
def admin_get_product_detail(product_id: int, db: Session = Depends(get_db)):
    """Retrieve full product details (including inactive products) for admin editing."""
    product = load_product_with_relations(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    return serialize_product_detail(product, [])


@router.post("/products", response_model=ProductDetailResponse, status_code=status.HTTP_201_CREATED)
def admin_create_product(payload: ProductCreateRequest, db: Session = Depends(get_db)):
    """Create a product with optional gallery images, variants, and initial inventory."""
    if not db.get(Category, payload.category_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    if db.scalar(select(Product.id).where(Product.sku == payload.sku.strip())):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A product with this SKU already exists.")

    slug = _unique_slug(db, Product, slugify(payload.slug or payload.name))

    default_store = db.scalar(
        select(Store)
        .join(Seller, Store.seller_id == Seller.id)
        .where(Seller.status == "approved", Store.is_active.is_(True))
        .order_by(Store.id.asc())
    )

    product = Product(
        category_id=payload.category_id,
        seller_id=default_store.seller_id if default_store else None,
        store_id=default_store.id if default_store else None,
        approval_status="approved",
        approved_at=datetime.now(timezone.utc),
        name=payload.name.strip(),
        slug=slug,
        sku=payload.sku.strip(),
        brand=payload.brand.strip() if payload.brand else None,
        short_description=payload.short_description.strip() if payload.short_description else None,
        description=payload.description,
        price=payload.price,
        discount_price=payload.discount_price,
        is_active=payload.is_active,
        is_featured=payload.is_featured,
        is_trending=payload.is_trending,
        is_best_seller=payload.is_best_seller,
    )
    db.add(product)
    db.flush()

    for idx, img in enumerate(payload.images):
        db.add(
            ProductImage(
                product_id=product.id,
                image_url=img.image_url,
                alt_text=img.alt_text or product.name,
                is_primary=img.is_primary or (idx == 0 and not any(i.is_primary for i in payload.images)),
                sort_order=img.sort_order or idx,
            )
        )

    if payload.variants:
        for v in payload.variants:
            if db.scalar(select(ProductVariant.id).where(ProductVariant.sku == v.sku.strip())):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Variant SKU '{v.sku}' already exists.",
                )
            variant = ProductVariant(
                product_id=product.id,
                sku=v.sku.strip(),
                size=v.size,
                color=v.color,
                color_hex=v.color_hex,
                price_adjustment=v.price_adjustment,
                is_active=v.is_active,
            )
            db.add(variant)
            db.flush()
            db.add(
                Inventory(
                    product_id=product.id,
                    variant_id=variant.id,
                    quantity=v.stock_quantity,
                    reserved_quantity=0,
                    low_stock_threshold=v.low_stock_threshold,
                )
            )
    else:
        db.add(
            Inventory(
                product_id=product.id,
                variant_id=None,
                quantity=payload.stock_quantity,
                reserved_quantity=0,
                low_stock_threshold=payload.low_stock_threshold,
            )
        )

    db.commit()
    loaded = load_product_with_relations(db, product.id)
    assert loaded is not None
    return serialize_product_detail(loaded, [])


@router.put("/products/{product_id}", response_model=ProductDetailResponse)
def admin_update_product(
    product_id: int,
    payload: ProductUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update product fields, prices, flags, activation status, or base stock."""
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    data = payload.model_dump(exclude_unset=True)
    clear_discount = data.pop("clear_discount_price", False)
    stock_quantity = data.pop("stock_quantity", None)

    if "category_id" in data and not db.get(Category, data["category_id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    if "sku" in data and data["sku"]:
        sku_clean = data["sku"].strip()
        conflict = db.scalar(select(Product.id).where(Product.sku == sku_clean, Product.id != product_id))
        if conflict:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="SKU already belongs to another product.")
        data["sku"] = sku_clean

    if "slug" in data and data["slug"]:
        data["slug"] = _unique_slug(db, Product, slugify(data["slug"]), exclude_id=product_id)

    for key, value in data.items():
        setattr(product, key, value.strip() if isinstance(value, str) else value)

    if clear_discount:
        product.discount_price = None

    if product.discount_price is not None and product.discount_price > product.price:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="discount_price cannot exceed price.",
        )

    if stock_quantity is not None:
        default_inv = db.scalar(
            select(Inventory).where(Inventory.product_id == product.id, Inventory.variant_id.is_(None))
        )
        if default_inv:
            if stock_quantity < default_inv.reserved_quantity:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Stock quantity cannot be less than reserved quantity.",
                )
            default_inv.quantity = stock_quantity
        else:
            db.add(Inventory(product_id=product.id, variant_id=None, quantity=stock_quantity))

    db.commit()
    loaded = load_product_with_relations(db, product.id)
    assert loaded is not None
    return serialize_product_detail(loaded, [])


@router.delete("/products/{product_id}", response_model=MessageResponse)
def admin_delete_product(product_id: int, db: Session = Depends(get_db)):
    """Delete a product if unreferenced in orders; otherwise deactivate it safely."""
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    ordered = db.scalar(select(OrderItem.id).where(OrderItem.product_id == product_id).limit(1))
    if ordered:
        product.is_active = False
        db.commit()
        return MessageResponse(message="Product has existing orders and was deactivated instead of deleted.")

    db.delete(product)
    db.commit()
    return MessageResponse(message="Product deleted successfully.")


class ProductApprovalPayload(BaseModel):
    reason: Optional[str] = None


@router.post("/products/{product_id}/approve", response_model=ProductDetailResponse)
def admin_approve_product(
    product_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Approve a seller-submitted product for storefront visibility."""
    product = load_product_with_relations(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    product.approval_status = "approved"
    product.rejection_reason = None
    product.approved_by = current_user.id
    product.approved_at = datetime.now(timezone.utc)
    if product.seller:
        create_notification(
            db,
            user_id=product.seller.user_id,
            title="Product Approved",
            message=f"Your product '{product.name}' has been approved and is now live on NovaMart.",
            notification_type="success",
            link_url="/seller/products.html",
        )
    log_audit(db, actor_id=current_user.id, action="product.approved", entity_type="product", entity_id=product.id)
    db.commit()
    return serialize_product_detail(load_product_with_relations(db, product.id), [])


@router.post("/products/{product_id}/reject", response_model=ProductDetailResponse)
def admin_reject_product(
    product_id: int,
    payload: ProductApprovalPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reject a seller-submitted product with a reason."""
    product = load_product_with_relations(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    product.approval_status = "rejected"
    product.rejection_reason = (payload.reason or "Product did not meet catalog guidelines.").strip()
    if product.seller:
        create_notification(
            db,
            user_id=product.seller.user_id,
            title="Product Rejected",
            message=f"Your product '{product.name}' was rejected: {product.rejection_reason}",
            notification_type="warning",
            link_url="/seller/products.html",
        )
    log_audit(db, actor_id=current_user.id, action="product.rejected", entity_type="product", entity_id=product.id, details={"reason": product.rejection_reason})
    db.commit()
    return serialize_product_detail(load_product_with_relations(db, product.id), [])


# ---------------------------------------------------------------------------
# Product Images & Variants & Inventory
# ---------------------------------------------------------------------------


@router.post("/products/{product_id}/images", response_model=ProductImageResponse, status_code=status.HTTP_201_CREATED)
async def admin_upload_product_image(
    product_id: int,
    file: Optional[UploadFile] = File(default=None),
    image_url: Optional[str] = Form(default=None),
    alt_text: Optional[str] = Form(default=None),
    is_primary: bool = Form(default=False),
    sort_order: int = Form(default=0),
    db: Session = Depends(get_db),
):
    """Attach a product image via multipart file upload (Cloudinary/local) or URL."""
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    resolved_url = await save_uploaded_image(file) if file is not None else (image_url.strip() if image_url else None)
    if not resolved_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either an image file or image_url.",
        )

    if is_primary:
        existing_imgs = list(db.scalars(select(ProductImage).where(ProductImage.product_id == product_id)).all())
        for img in existing_imgs:
            img.is_primary = False

    record = ProductImage(
        product_id=product_id,
        image_url=resolved_url,
        alt_text=alt_text or product.name,
        is_primary=is_primary,
        sort_order=sort_order,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@router.delete("/products/{product_id}/images/{image_id}", response_model=MessageResponse)
def admin_delete_product_image(product_id: int, image_id: int, db: Session = Depends(get_db)):
    """Remove an image from a product gallery."""
    image = db.scalar(
        select(ProductImage).where(ProductImage.id == image_id, ProductImage.product_id == product_id)
    )
    if not image:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product image not found.")
    db.delete(image)
    db.commit()
    return MessageResponse(message="Product image deleted.")


@router.post("/products/{product_id}/variants", response_model=ProductVariantResponse, status_code=status.HTTP_201_CREATED)
def admin_add_variant(
    product_id: int,
    payload: ProductVariantCreateRequest,
    db: Session = Depends(get_db),
):
    """Create a size/color variant and its inventory record."""
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    if db.scalar(select(ProductVariant.id).where(ProductVariant.sku == payload.sku.strip())):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Variant SKU already exists.")

    variant = ProductVariant(
        product_id=product_id,
        sku=payload.sku.strip(),
        size=payload.size,
        color=payload.color,
        color_hex=payload.color_hex,
        price_adjustment=payload.price_adjustment,
        is_active=payload.is_active,
    )
    db.add(variant)
    db.flush()

    inv = Inventory(
        product_id=product_id,
        variant_id=variant.id,
        quantity=payload.stock_quantity,
        reserved_quantity=0,
        low_stock_threshold=payload.low_stock_threshold,
    )
    db.add(inv)
    db.commit()
    db.refresh(variant)
    db.refresh(inv)

    return ProductVariantResponse(
        id=variant.id,
        sku=variant.sku,
        size=variant.size,
        color=variant.color,
        color_hex=variant.color_hex,
        price_adjustment=variant.price_adjustment,
        is_active=variant.is_active,
        available_stock=max(0, inv.quantity - inv.reserved_quantity),
        inventory_id=inv.id,
    )


@router.put("/variants/{variant_id}", response_model=ProductVariantResponse)
def admin_update_variant(
    variant_id: int,
    payload: ProductVariantUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update a product variant and optionally its stock level."""
    variant = db.scalar(
        select(ProductVariant).options(joinedload(ProductVariant.inventory)).where(ProductVariant.id == variant_id)
    )
    if not variant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variant not found.")

    data = payload.model_dump(exclude_unset=True)
    stock_qty = data.pop("stock_quantity", None)
    threshold = data.pop("low_stock_threshold", None)

    if "sku" in data and data["sku"]:
        sku_clean = data["sku"].strip()
        if db.scalar(select(ProductVariant.id).where(ProductVariant.sku == sku_clean, ProductVariant.id != variant_id)):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Variant SKU already exists.")
        data["sku"] = sku_clean

    for key, value in data.items():
        setattr(variant, key, value)

    inv = variant.inventory
    if not inv:
        inv = Inventory(product_id=variant.product_id, variant_id=variant.id, quantity=0)
        db.add(inv)
        db.flush()
    if stock_qty is not None:
        if stock_qty < inv.reserved_quantity:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Stock quantity cannot be less than reserved quantity.",
            )
        inv.quantity = stock_qty
    if threshold is not None:
        inv.low_stock_threshold = threshold

    db.commit()
    db.refresh(variant)
    db.refresh(inv)
    return ProductVariantResponse(
        id=variant.id,
        sku=variant.sku,
        size=variant.size,
        color=variant.color,
        color_hex=variant.color_hex,
        price_adjustment=variant.price_adjustment,
        is_active=variant.is_active,
        available_stock=max(0, inv.quantity - inv.reserved_quantity),
        inventory_id=inv.id,
    )


@router.delete("/variants/{variant_id}", response_model=MessageResponse)
def admin_delete_variant(variant_id: int, db: Session = Depends(get_db)):
    """Delete a variant (or deactivate if referenced in historical order items)."""
    variant = db.get(ProductVariant, variant_id)
    if not variant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variant not found.")
    if db.scalar(select(OrderItem.id).where(OrderItem.variant_id == variant_id).limit(1)):
        variant.is_active = False
        db.commit()
        return MessageResponse(message="Variant has existing orders and was deactivated.")
    db.delete(variant)
    db.commit()
    return MessageResponse(message="Variant deleted successfully.")


@router.get("/inventory", response_model=list[InventoryResponse])
def admin_list_inventory(
    low_stock_only: bool = False,
    db: Session = Depends(get_db),
):
    """List inventory levels for all products and variants."""
    stmt = (
        select(Inventory)
        .options(joinedload(Inventory.product), joinedload(Inventory.variant))
        .order_by((Inventory.quantity - Inventory.reserved_quantity).asc(), Inventory.id.asc())
    )
    if low_stock_only:
        stmt = stmt.where((Inventory.quantity - Inventory.reserved_quantity) <= Inventory.low_stock_threshold)

    rows = list(db.scalars(stmt).all())
    return [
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
            is_low_stock=(inv.quantity - inv.reserved_quantity) <= inv.low_stock_threshold,
        )
        for inv in rows
    ]


@router.patch("/inventory/{inventory_id}", response_model=InventoryResponse)
def admin_update_inventory(
    inventory_id: int,
    payload: InventoryUpdateRequest,
    db: Session = Depends(get_db),
):
    """Adjust inventory quantity and low-stock threshold safely."""
    inv = db.scalar(
        select(Inventory)
        .options(joinedload(Inventory.product), joinedload(Inventory.variant))
        .where(Inventory.id == inventory_id)
    )
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventory record not found.")

    if payload.quantity < inv.reserved_quantity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Quantity cannot be lower than reserved quantity ({inv.reserved_quantity}).",
        )

    inv.quantity = payload.quantity
    if payload.low_stock_threshold is not None:
        inv.low_stock_threshold = payload.low_stock_threshold

    db.commit()
    db.refresh(inv)
    available = max(0, inv.quantity - inv.reserved_quantity)
    return InventoryResponse(
        id=inv.id,
        product_id=inv.product_id,
        product_name=inv.product.name,
        product_sku=inv.product.sku,
        variant_id=inv.variant_id,
        variant_label=format_variant_label(inv.variant),
        variant_sku=inv.variant.sku if inv.variant else None,
        quantity=inv.quantity,
        reserved_quantity=inv.reserved_quantity,
        available_quantity=available,
        low_stock_threshold=inv.low_stock_threshold,
        is_low_stock=available <= inv.low_stock_threshold,
    )
