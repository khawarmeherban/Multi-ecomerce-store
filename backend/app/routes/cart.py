"""Shopping cart, coupon, and shipping method routes."""

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import get_cart_session_id, get_customer_or_guest
from app.models import (
    CartItem,
    Product,
    ProductVariant,
    ShippingMethod,
    User,
)
from app.schemas.cart import (
    CartCouponApplyRequest,
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartResponse,
    ShippingMethodResponse,
)
from app.services.cart_service import (
    build_cart_response,
    get_or_create_cart,
    validate_coupon,
)
from app.services.catalog_service import get_available_stock

router = APIRouter(tags=["Cart & Shipping"])


@router.get("/api/shipping-methods", response_model=list[ShippingMethodResponse])
def list_shipping_methods(db: Session = Depends(get_db)):
    """List active shipping methods and delivery estimates."""
    stmt = (
        select(ShippingMethod)
        .where(ShippingMethod.is_active.is_(True))
        .order_by(ShippingMethod.cost.asc(), ShippingMethod.id.asc())
    )
    return list(db.scalars(stmt).all())


@router.get("/api/cart", response_model=CartResponse)
def get_cart(
    shipping_method_id: Optional[int] = Query(default=None),
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Retrieve the user's or guest session's cart with server-calculated totals."""
    if not current_user and not session_id:
        return CartResponse()
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)
    db.commit()
    return build_cart_response(db, cart, shipping_method_id=shipping_method_id)


@router.post("/api/cart/items", response_model=CartResponse, status_code=status.HTTP_201_CREATED)
def add_cart_item(
    payload: CartItemAddRequest,
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Add a product (or specific variant) to the cart after stock validation."""
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)

    product = db.scalar(
        select(Product)
        .options(
            joinedload(Product.seller),
            joinedload(Product.store),
            joinedload(Product.variants).joinedload(ProductVariant.inventory),
            joinedload(Product.inventory_records),
        )
        .where(
            Product.id == payload.product_id,
            Product.is_active.is_(True),
            Product.approval_status == "approved",
        )
    )
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found or unavailable.")
    if product.seller and product.seller.status != "approved":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This seller is currently unavailable.")
    if product.store and not product.store.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This store is currently inactive.")

    variant: Optional[ProductVariant] = None
    if payload.variant_id is not None:
        variant = next((v for v in product.variants if v.id == payload.variant_id and v.is_active), None)
        if not variant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected product variant not found.")
    elif product.variants:
        active_variants = [v for v in product.variants if v.is_active]
        if active_variants:
            variant = active_variants[0]

    variant_id = variant.id if variant else None
    existing_item = next(
        (i for i in cart.items if i.product_id == product.id and i.variant_id == variant_id),
        None,
    )
    new_qty = payload.quantity + (existing_item.quantity if existing_item else 0)
    available = get_available_stock(product, variant)
    if new_qty > available:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Requested quantity ({new_qty}) exceeds available stock ({available}).",
        )

    if existing_item:
        existing_item.quantity = new_qty
    else:
        db.add(CartItem(cart_id=cart.id, product_id=product.id, variant_id=variant_id, quantity=payload.quantity))

    db.commit()
    refreshed = get_or_create_cart(db, user=current_user, session_id=session_id)
    return build_cart_response(db, refreshed)


@router.put("/api/cart/items/{item_id}", response_model=CartResponse)
def update_cart_item(
    item_id: int,
    payload: CartItemUpdateRequest,
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Update quantity of an existing cart item."""
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)
    item = next((i for i in cart.items if i.id == item_id), None)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found.")

    available = get_available_stock(item.product, item.variant)
    if payload.quantity > available:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Requested quantity ({payload.quantity}) exceeds available stock ({available}).",
        )

    item.quantity = payload.quantity
    db.commit()
    refreshed = get_or_create_cart(db, user=current_user, session_id=session_id)
    return build_cart_response(db, refreshed)


@router.delete("/api/cart/items/{item_id}", response_model=CartResponse)
def remove_cart_item(
    item_id: int,
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Remove an item from the cart."""
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)
    item = next((i for i in cart.items if i.id == item_id), None)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found.")

    db.delete(item)
    db.commit()
    refreshed = get_or_create_cart(db, user=current_user, session_id=session_id)
    return build_cart_response(db, refreshed)


@router.delete("/api/cart", response_model=CartResponse)
def clear_cart(
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Remove all items and coupons from the cart."""
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)
    for item in list(cart.items):
        db.delete(item)
    cart.coupon_id = None
    db.commit()
    refreshed = get_or_create_cart(db, user=current_user, session_id=session_id)
    return build_cart_response(db, refreshed)


@router.post("/api/cart/coupon", response_model=CartResponse)
def apply_coupon(
    payload: CartCouponApplyRequest,
    shipping_method_id: Optional[int] = Query(default=None),
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Validate and apply a discount coupon to the cart."""
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)
    snapshot = build_cart_response(db, cart, shipping_method_id=shipping_method_id)
    if snapshot.subtotal <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add items to your cart before applying a coupon.",
        )

    coupon, _ = validate_coupon(db, payload.code, snapshot.subtotal)
    cart.coupon_id = coupon.id
    db.commit()
    refreshed = get_or_create_cart(db, user=current_user, session_id=session_id)
    return build_cart_response(db, refreshed, shipping_method_id=shipping_method_id)


@router.delete("/api/cart/coupon", response_model=CartResponse)
def remove_coupon(
    shipping_method_id: Optional[int] = Query(default=None),
    current_user: Optional[User] = Depends(get_customer_or_guest),
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Remove any applied coupon from the cart."""
    cart = get_or_create_cart(db, user=current_user, session_id=session_id)
    cart.coupon_id = None
    db.commit()
    refreshed = get_or_create_cart(db, user=current_user, session_id=session_id)
    return build_cart_response(db, refreshed, shipping_method_id=shipping_method_id)
