"""Customer wishlist routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import get_current_user, require_customer
from app.models import (
    CartItem,
    Product,
    ProductVariant,
    User,
    Wishlist,
    WishlistItem,
)
from app.schemas.cart import (
    CartResponse,
    WishlistItemAddRequest,
    WishlistItemResponse,
    WishlistResponse,
)
from app.services.cart_service import build_cart_response, get_or_create_cart
from app.services.catalog_service import (
    format_variant_label,
    get_available_stock,
    get_base_effective_price,
    get_primary_image_url,
)

router = APIRouter(tags=["Wishlist"], dependencies=[Depends(require_customer)])


def _get_or_create_wishlist(db: Session, user: User) -> Wishlist:
    wishlist = db.scalar(select(Wishlist).where(Wishlist.user_id == user.id))
    if not wishlist:
        wishlist = Wishlist(user_id=user.id)
        db.add(wishlist)
        db.flush()

    loaded = db.scalar(
        select(Wishlist)
        .options(
            joinedload(Wishlist.items)
            .joinedload(WishlistItem.product)
            .joinedload(Product.images),
            joinedload(Wishlist.items)
            .joinedload(WishlistItem.product)
            .joinedload(Product.inventory_records),
            joinedload(Wishlist.items)
            .joinedload(WishlistItem.variant)
            .joinedload(ProductVariant.inventory),
        )
        .where(Wishlist.id == wishlist.id)
        .execution_options(populate_existing=True)
    )
    assert loaded is not None
    return loaded


def _serialize_wishlist(wishlist: Wishlist) -> WishlistResponse:
    items = [
        WishlistItemResponse(
            id=item.id,
            product_id=item.product.id,
            variant_id=item.variant_id,
            product_name=item.product.name,
            product_slug=item.product.slug,
            price=item.product.price,
            discount_price=item.product.discount_price,
            effective_price=get_base_effective_price(item.product),
            image_url=get_primary_image_url(item.product),
            available_stock=get_available_stock(item.product, item.variant),
            variant_label=format_variant_label(item.variant),
        )
        for item in sorted(wishlist.items, key=lambda w: w.id, reverse=True)
    ]
    return WishlistResponse(id=wishlist.id, items=items, item_count=len(items))


@router.get("/api/wishlist", response_model=WishlistResponse)
def get_wishlist(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch the authenticated customer's saved wishlist."""
    wishlist = _get_or_create_wishlist(db, current_user)
    db.commit()
    return _serialize_wishlist(wishlist)


@router.post("/api/wishlist/items", response_model=WishlistResponse, status_code=status.HTTP_201_CREATED)
def add_wishlist_item(
    payload: WishlistItemAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save a product to the authenticated customer's wishlist."""
    wishlist = _get_or_create_wishlist(db, current_user)
    product = db.scalar(select(Product).where(Product.id == payload.product_id, Product.is_active.is_(True)))
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    if payload.variant_id is not None:
        variant = db.scalar(
            select(ProductVariant).where(
                ProductVariant.id == payload.variant_id,
                ProductVariant.product_id == product.id,
                ProductVariant.is_active.is_(True),
            )
        )
        if not variant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")

    exists = any(
        item.product_id == payload.product_id and item.variant_id == payload.variant_id
        for item in wishlist.items
    )
    if not exists:
        db.add(
            WishlistItem(
                wishlist_id=wishlist.id,
                product_id=payload.product_id,
                variant_id=payload.variant_id,
            )
        )
        db.commit()

    refreshed = _get_or_create_wishlist(db, current_user)
    return _serialize_wishlist(refreshed)


@router.delete("/api/wishlist/items/{item_id}", response_model=WishlistResponse)
def remove_wishlist_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove an item from the customer's wishlist."""
    wishlist = _get_or_create_wishlist(db, current_user)
    item = next((i for i in wishlist.items if i.id == item_id), None)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wishlist item not found.")

    db.delete(item)
    db.commit()
    refreshed = _get_or_create_wishlist(db, current_user)
    return _serialize_wishlist(refreshed)


@router.post("/api/wishlist/items/{item_id}/move-to-cart", response_model=CartResponse)
def move_wishlist_item_to_cart(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Move a saved wishlist item into the customer's shopping cart."""
    wishlist = _get_or_create_wishlist(db, current_user)
    item = next((i for i in wishlist.items if i.id == item_id), None)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wishlist item not found.")

    variant = item.variant
    if not variant and item.product.variants:
        active_variants = [v for v in item.product.variants if v.is_active]
        if active_variants:
            variant = active_variants[0]

    available = get_available_stock(item.product, variant)
    if available < 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This product is currently out of stock.")

    cart = get_or_create_cart(db, user=current_user)
    variant_id = variant.id if variant else None
    existing_cart_item = next(
        (c for c in cart.items if c.product_id == item.product_id and c.variant_id == variant_id),
        None,
    )
    if existing_cart_item:
        if existing_cart_item.quantity + 1 > available:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Insufficient stock to add another unit.")
        existing_cart_item.quantity += 1
    else:
        db.add(CartItem(cart_id=cart.id, product_id=item.product_id, variant_id=variant_id, quantity=1))

    db.delete(item)
    db.commit()
    refreshed_cart = get_or_create_cart(db, user=current_user)
    return build_cart_response(db, refreshed_cart)
