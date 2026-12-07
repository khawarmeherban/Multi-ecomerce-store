"""Seller-owned product CRUD, variants, images, inventory, and movement history routes."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import require_approved_seller, require_seller
from app.models import (
    Category,
    Inventory,
    InventoryMovement,
    OrderItem,
    Product,
    ProductImage,
    ProductVariant,
    Seller,
    User,
)
from app.schemas.admin import InventoryResponse, InventoryUpdateRequest
from app.schemas.catalog import (
    ProductCreateRequest,
    ProductDetailResponse,
    ProductImageResponse,
    ProductListItemResponse,
    ProductUpdateRequest,
    ProductVariantCreateRequest,
    ProductVariantResponse,
)
from app.schemas.common import MessageResponse
from app.services.catalog_service import (
    format_variant_label,
    load_product_with_relations,
    save_uploaded_image,
    serialize_product_detail,
    serialize_product_list_item,
)
from app.services.rbac_service import log_audit
from app.utils.security import slugify

router = APIRouter(prefix="/api/seller", tags=["Seller Catalog & Inventory"])


class InventoryMovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    inventory_id: int
    product_id: int
    variant_id: Optional[int] = None
    movement_type: str
    quantity_change: int
    quantity_before: int
    quantity_after: int
    reserved_before: int
    reserved_after: int
    reason: Optional[str] = None
    created_at: datetime


class SellerProductCreateRequest(ProductCreateRequest):
    delivery_mode: str = Field(default="platform")


class SellerProductUpdateRequest(ProductUpdateRequest):
    delivery_mode: Optional[str] = None


def _unique_product_slug(db: Session, base_slug: str, exclude_id: Optional[int] = None) -> str:
    candidate = base_slug or "product"
    suffix = 1
    while True:
        stmt = select(Product.id).where(Product.slug == candidate)
        if exclude_id is not None:
            stmt = stmt.where(Product.id != exclude_id)
        if not db.scalar(stmt):
            return candidate
        suffix += 1
        candidate = f"{base_slug}-{suffix}"


def _require_owned_product(db: Session, product_id: int, seller: Seller) -> Product:
    """Strictly verify that a product belongs to the authenticated seller."""
    product = load_product_with_relations(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    if product.seller_id != seller.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access or modify another seller's product.",
        )
    return product


@router.get("/products", response_model=list[ProductListItemResponse])
def seller_list_products(
    approval_status: Optional[str] = None,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """List products owned strictly by the authenticated seller."""
    _, seller = seller_ctx
    stmt = (
        select(Product)
        .options(
            joinedload(Product.category),
            joinedload(Product.store),
            joinedload(Product.images),
            joinedload(Product.inventory_records),
        )
        .where(Product.seller_id == seller.id)
        .order_by(Product.created_at.desc(), Product.id.desc())
    )
    if approval_status:
        stmt = stmt.where(Product.approval_status == approval_status)
    products = list(db.scalars(stmt).unique().all())
    return [serialize_product_list_item(p) for p in products]


@router.post("/products", response_model=ProductDetailResponse, status_code=status.HTTP_201_CREATED)
def seller_create_product(
    payload: SellerProductCreateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Create a product owned by an approved seller (starts in 'pending' admin approval status)."""
    user, seller = seller_ctx
    if not seller.store:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Seller store must exist before creating products.")
    if payload.delivery_mode not in {"platform", "seller", "hybrid"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid delivery_mode.")

    category = db.scalar(select(Category).where(Category.id == payload.category_id, Category.is_active.is_(True)))
    if not category:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approved active category not found.")

    if db.scalar(select(Product.id).where(Product.sku == payload.sku.strip())):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A product with this SKU already exists.")

    slug = _unique_product_slug(db, slugify(payload.slug or payload.name))

    product = Product(
        category_id=category.id,
        seller_id=seller.id,
        store_id=seller.store.id,
        approval_status="pending",
        delivery_mode=payload.delivery_mode,
        name=payload.name.strip(),
        slug=slug,
        sku=payload.sku.strip(),
        brand=payload.brand.strip() if payload.brand else None,
        short_description=payload.short_description.strip() if payload.short_description else None,
        description=payload.description,
        price=payload.price,
        discount_price=payload.discount_price,
        is_active=payload.is_active,
        is_featured=False,
        is_trending=False,
        is_best_seller=False,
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
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Variant SKU '{v.sku}' already exists.")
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
            inv = Inventory(
                product_id=product.id,
                variant_id=variant.id,
                quantity=v.stock_quantity,
                reserved_quantity=0,
                low_stock_threshold=v.low_stock_threshold,
            )
            db.add(inv)
            db.flush()
            db.add(
                InventoryMovement(
                    inventory_id=inv.id,
                    product_id=product.id,
                    variant_id=variant.id,
                    seller_id=seller.id,
                    movement_type="initial",
                    quantity_change=v.stock_quantity,
                    quantity_before=0,
                    quantity_after=v.stock_quantity,
                    reserved_before=0,
                    reserved_after=0,
                    reason="Initial variant stock",
                    performed_by=user.id,
                )
            )
    else:
        inv = Inventory(
            product_id=product.id,
            variant_id=None,
            quantity=payload.stock_quantity,
            reserved_quantity=0,
            low_stock_threshold=payload.low_stock_threshold,
        )
        db.add(inv)
        db.flush()
        db.add(
            InventoryMovement(
                inventory_id=inv.id,
                product_id=product.id,
                variant_id=None,
                seller_id=seller.id,
                movement_type="initial",
                quantity_change=payload.stock_quantity,
                quantity_before=0,
                quantity_after=payload.stock_quantity,
                reserved_before=0,
                reserved_after=0,
                reason="Initial product stock",
                performed_by=user.id,
            )
        )

    log_audit(
        db,
        actor_id=user.id,
        action="seller.product.created",
        entity_type="product",
        entity_id=product.id,
        details={"seller_id": seller.id, "sku": product.sku},
    )
    db.commit()
    loaded = load_product_with_relations(db, product.id)
    assert loaded is not None
    return serialize_product_detail(loaded, [])


@router.get("/products/{product_id}", response_model=ProductDetailResponse)
def seller_get_product(
    product_id: int,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Fetch a single product owned by the authenticated seller."""
    _, seller = seller_ctx
    product = _require_owned_product(db, product_id, seller)
    return serialize_product_detail(product, [])


@router.put("/products/{product_id}", response_model=ProductDetailResponse)
def seller_update_product(
    product_id: int,
    payload: SellerProductUpdateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Update a product owned strictly by the authenticated seller."""
    user, seller = seller_ctx
    product = _require_owned_product(db, product_id, seller)

    data = payload.model_dump(exclude_unset=True)
    clear_discount = data.pop("clear_discount_price", False)
    stock_quantity = data.pop("stock_quantity", None)
    # Sellers cannot self-promote featured/trending/best_seller flags
    for forbidden_flag in ("is_featured", "is_trending", "is_best_seller"):
        data.pop(forbidden_flag, None)

    if "category_id" in data:
        cat = db.scalar(select(Category).where(Category.id == data["category_id"], Category.is_active.is_(True)))
        if not cat:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    if "sku" in data and data["sku"]:
        sku_clean = data["sku"].strip()
        if db.scalar(select(Product.id).where(Product.sku == sku_clean, Product.id != product_id)):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="SKU already belongs to another product.")
        data["sku"] = sku_clean
    if "slug" in data and data["slug"]:
        data["slug"] = _unique_product_slug(db, slugify(data["slug"]), exclude_id=product_id)

    for key, value in data.items():
        setattr(product, key, value.strip() if isinstance(value, str) else value)

    if clear_discount:
        product.discount_price = None
    if product.discount_price is not None and product.discount_price > product.price:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="discount_price cannot exceed price.")

    if stock_quantity is not None:
        default_inv = db.scalar(
            select(Inventory).where(Inventory.product_id == product.id, Inventory.variant_id.is_(None)).with_for_update()
        )
        if default_inv:
            if stock_quantity < default_inv.reserved_quantity:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stock cannot be below reserved quantity.")
            before = default_inv.quantity
            default_inv.quantity = stock_quantity
            db.add(
                InventoryMovement(
                    inventory_id=default_inv.id,
                    product_id=product.id,
                    variant_id=None,
                    seller_id=seller.id,
                    movement_type="restock" if stock_quantity >= before else "adjustment",
                    quantity_change=stock_quantity - before,
                    quantity_before=before,
                    quantity_after=stock_quantity,
                    reserved_before=default_inv.reserved_quantity,
                    reserved_after=default_inv.reserved_quantity,
                    reason="Seller product stock update",
                    performed_by=user.id,
                )
            )

    db.commit()
    return serialize_product_detail(load_product_with_relations(db, product.id), [])


@router.delete("/products/{product_id}", response_model=MessageResponse)
def seller_delete_product(
    product_id: int,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Delete an unreferenced seller product or deactivate it if it has orders."""
    _, seller = seller_ctx
    product = _require_owned_product(db, product_id, seller)
    if db.scalar(select(OrderItem.id).where(OrderItem.product_id == product_id).limit(1)):
        product.is_active = False
        db.commit()
        return MessageResponse(message="Product has existing orders and was deactivated.")
    db.delete(product)
    db.commit()
    return MessageResponse(message="Product deleted successfully.")


@router.post("/products/{product_id}/images", response_model=ProductImageResponse, status_code=status.HTTP_201_CREATED)
async def seller_upload_product_image(
    product_id: int,
    file: Optional[UploadFile] = File(default=None),
    image_url: Optional[str] = Form(default=None),
    alt_text: Optional[str] = Form(default=None),
    is_primary: bool = Form(default=False),
    sort_order: int = Form(default=0),
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Upload a gallery image for a seller-owned product."""
    _, seller = seller_ctx
    product = _require_owned_product(db, product_id, seller)
    resolved_url = await save_uploaded_image(file) if file is not None else (image_url.strip() if image_url else None)
    if not resolved_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide either file or image_url.")
    if is_primary:
        for img in db.scalars(select(ProductImage).where(ProductImage.product_id == product_id)).all():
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


@router.post("/products/{product_id}/variants", response_model=ProductVariantResponse, status_code=status.HTTP_201_CREATED)
def seller_add_variant(
    product_id: int,
    payload: ProductVariantCreateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Add a SKU variant to a seller-owned product."""
    user, seller = seller_ctx
    _require_owned_product(db, product_id, seller)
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
    db.flush()
    db.add(
        InventoryMovement(
            inventory_id=inv.id,
            product_id=product_id,
            variant_id=variant.id,
            seller_id=seller.id,
            movement_type="initial",
            quantity_change=payload.stock_quantity,
            quantity_before=0,
            quantity_after=payload.stock_quantity,
            reserved_before=0,
            reserved_after=0,
            reason="Initial variant stock",
            performed_by=user.id,
        )
    )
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


@router.get("/inventory", response_model=list[InventoryResponse])
def seller_list_inventory(
    low_stock_only: bool = False,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """List inventory levels strictly for the authenticated seller's products."""
    _, seller = seller_ctx
    stmt = (
        select(Inventory)
        .join(Product, Inventory.product_id == Product.id)
        .options(joinedload(Inventory.product), joinedload(Inventory.variant))
        .where(Product.seller_id == seller.id)
        .order_by((Inventory.quantity - Inventory.reserved_quantity).asc())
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
def seller_update_inventory(
    inventory_id: int,
    payload: InventoryUpdateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_approved_seller),
    db: Session = Depends(get_db),
):
    """Adjust inventory quantity for a seller-owned product and record movement history."""
    user, seller = seller_ctx
    inv = db.scalar(
        select(Inventory)
        .options(joinedload(Inventory.product), joinedload(Inventory.variant))
        .where(Inventory.id == inventory_id)
        .with_for_update(of=Inventory)
    )
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventory record not found.")
    if inv.product.seller_id != seller.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot modify another seller's inventory.")
    if payload.quantity < inv.reserved_quantity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Quantity cannot be lower than reserved quantity ({inv.reserved_quantity}).",
        )

    before = inv.quantity
    inv.quantity = payload.quantity
    if payload.low_stock_threshold is not None:
        inv.low_stock_threshold = payload.low_stock_threshold

    db.add(
        InventoryMovement(
            inventory_id=inv.id,
            product_id=inv.product_id,
            variant_id=inv.variant_id,
            seller_id=seller.id,
            movement_type="restock" if payload.quantity >= before else "adjustment",
            quantity_change=payload.quantity - before,
            quantity_before=before,
            quantity_after=payload.quantity,
            reserved_before=inv.reserved_quantity,
            reserved_after=inv.reserved_quantity,
            reason="Seller manual stock adjustment",
            performed_by=user.id,
        )
    )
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


@router.get("/inventory/movements", response_model=list[InventoryMovementOut])
def seller_inventory_movements(
    product_id: Optional[int] = None,
    limit: int = Query(default=50, ge=1, le=200),
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """List inventory movement audit history for the authenticated seller."""
    _, seller = seller_ctx
    stmt = (
        select(InventoryMovement)
        .where(InventoryMovement.seller_id == seller.id)
        .order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
        .limit(limit)
    )
    if product_id is not None:
        stmt = stmt.where(InventoryMovement.product_id == product_id)
    return list(db.scalars(stmt).all())
