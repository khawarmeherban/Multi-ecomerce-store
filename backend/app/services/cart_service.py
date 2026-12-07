"""Shopping cart, coupon discount, and shipping calculation services."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Cart,
    CartItem,
    Coupon,
    Product,
    ProductVariant,
    ShippingMethod,
    User,
)
from app.schemas.cart import CartItemResponse, CartResponse, CartSellerGroupResponse
from app.services.catalog_service import (
    format_variant_label,
    get_available_stock,
    get_primary_image_url,
    get_variant_unit_price,
)


def _load_cart_by_id(db: Session, cart_id: int) -> Cart:
    cart = db.scalar(
        select(Cart)
        .options(
            joinedload(Cart.coupon),
            joinedload(Cart.items)
            .joinedload(CartItem.product)
            .joinedload(Product.images),
            joinedload(Cart.items)
            .joinedload(CartItem.product)
            .joinedload(Product.store),
            joinedload(Cart.items)
            .joinedload(CartItem.product)
            .joinedload(Product.seller),
            joinedload(Cart.items)
            .joinedload(CartItem.product)
            .joinedload(Product.inventory_records),
            joinedload(Cart.items)
            .joinedload(CartItem.variant)
            .joinedload(ProductVariant.inventory),
        )
        .where(Cart.id == cart_id)
        .execution_options(populate_existing=True)
    )
    assert cart is not None
    return cart


def get_or_create_cart(
    db: Session,
    user: Optional[User] = None,
    session_id: Optional[str] = None,
) -> Cart:
    """Locate existing cart for user or guest session, creating one if absent."""
    cart: Optional[Cart] = None
    if user is not None:
        cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
        if session_id:
            guest_cart = db.scalar(select(Cart).where(Cart.session_id == session_id))
            if guest_cart and (not cart or guest_cart.id != cart.id):
                if not cart:
                    guest_cart.user_id = user.id
                    guest_cart.session_id = None
                    db.flush()
                    cart = guest_cart
                else:
                    merge_carts(db, target_cart=cart, source_cart=guest_cart)
        if not cart:
            cart = Cart(user_id=user.id)
            db.add(cart)
            db.flush()
    elif session_id:
        cart = db.scalar(select(Cart).where(Cart.session_id == session_id))
        if not cart:
            cart = Cart(session_id=session_id)
            db.add(cart)
            db.flush()
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authentication token or X-Session-ID header is required for cart operations.",
        )

    return _load_cart_by_id(db, cart.id)


def merge_carts(db: Session, target_cart: Cart, source_cart: Cart) -> None:
    """Merge items from an anonymous cart into a user's cart."""
    source_items = list(db.scalars(select(CartItem).where(CartItem.cart_id == source_cart.id)).all())
    for src_item in source_items:
        existing = db.scalar(
            select(CartItem).where(
                CartItem.cart_id == target_cart.id,
                CartItem.product_id == src_item.product_id,
                CartItem.variant_id == src_item.variant_id
                if src_item.variant_id is not None
                else CartItem.variant_id.is_(None),
            )
        )
        if existing:
            existing.quantity += src_item.quantity
            db.delete(src_item)
        else:
            src_item.cart_id = target_cart.id

    if not target_cart.coupon_id and source_cart.coupon_id:
        target_cart.coupon_id = source_cart.coupon_id
    db.flush()
    db.delete(source_cart)
    db.flush()


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def validate_coupon(db: Session, code: str, subtotal: Decimal) -> tuple[Coupon, Decimal]:
    """Validate coupon eligibility and return (coupon, computed_discount_amount)."""
    normalized = code.strip().upper()
    coupon = db.scalar(select(Coupon).where(Coupon.code == normalized))
    if not coupon or not coupon.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive coupon code.")

    now = datetime.now(timezone.utc)
    if coupon.valid_from and now < _ensure_utc(coupon.valid_from):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This coupon is not active yet.")
    if coupon.valid_until and now > _ensure_utc(coupon.valid_until):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This coupon has expired.")
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coupon usage limit has been reached.")
    if subtotal < coupon.min_order_amount:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Minimum order amount of ${coupon.min_order_amount:.2f} is required for this coupon.",
        )

    if coupon.discount_type == "percentage":
        discount = (subtotal * coupon.discount_value / Decimal("100")).quantize(Decimal("0.01"))
        if coupon.max_discount_amount is not None:
            discount = min(discount, coupon.max_discount_amount)
    else:
        discount = coupon.discount_value

    discount = min(discount, subtotal)
    return coupon, discount


def calculate_shipping_cost(
    db: Session,
    subtotal: Decimal,
    shipping_method_id: Optional[int] = None,
) -> tuple[Optional[ShippingMethod], Decimal]:
    """Determine shipping method and compute delivery fee on the backend."""
    if subtotal <= Decimal("0.00"):
        return None, Decimal("0.00")

    method: Optional[ShippingMethod] = None
    if shipping_method_id is not None:
        method = db.scalar(
            select(ShippingMethod).where(
                ShippingMethod.id == shipping_method_id,
                ShippingMethod.is_active.is_(True),
            )
        )
        if not method:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected shipping method is invalid or inactive.",
            )
    else:
        method = db.scalar(
            select(ShippingMethod)
            .where(ShippingMethod.is_active.is_(True))
            .order_by(ShippingMethod.cost.asc(), ShippingMethod.id.asc())
        )

    if not method:
        return None, Decimal("0.00")

    if method.free_shipping_threshold is not None and subtotal >= method.free_shipping_threshold:
        return method, Decimal("0.00")
    return method, method.cost


def build_cart_response(
    db: Session,
    cart: Cart,
    shipping_method_id: Optional[int] = None,
) -> CartResponse:
    """Compute cart line totals, coupon discount, shipping cost, and final total."""
    items_resp: list[CartItemResponse] = []
    grouped: dict[Optional[int], dict] = {}
    subtotal = Decimal("0.00")
    total_qty = 0

    for item in sorted(cart.items, key=lambda i: i.id):
        product = item.product
        variant = item.variant
        unit_price = get_variant_unit_price(product, variant)
        line_total = (unit_price * item.quantity).quantize(Decimal("0.01"))
        subtotal += line_total
        total_qty += item.quantity

        available = get_available_stock(product, variant)
        store = product.store
        store_name = store.name if store else "NovaMart Marketplace"
        item_resp = CartItemResponse(
            id=item.id,
            product_id=product.id,
            variant_id=variant.id if variant else None,
            product_name=product.name,
            product_slug=product.slug,
            sku=variant.sku if variant else product.sku,
            variant_label=format_variant_label(variant),
            image_url=get_primary_image_url(product),
            unit_price=unit_price,
            quantity=item.quantity,
            line_total=line_total,
            available_stock=available,
            seller_id=product.seller_id,
            store_id=product.store_id,
            store_name=store_name,
            delivery_mode=product.delivery_mode,
        )
        items_resp.append(item_resp)
        if product.seller_id not in grouped:
            grouped[product.seller_id] = {
                "seller_id": product.seller_id,
                "store_id": product.store_id,
                "store_name": store_name,
                "subtotal": Decimal("0.00"),
                "supports_platform_delivery": store.supports_platform_delivery if store else True,
                "supports_seller_delivery": store.supports_seller_delivery if store else True,
                "items": [],
            }
        grouped[product.seller_id]["subtotal"] += line_total
        grouped[product.seller_id]["items"].append(item_resp)

    seller_groups = [
        CartSellerGroupResponse(
            seller_id=g["seller_id"],
            store_id=g["store_id"],
            store_name=g["store_name"],
            subtotal=g["subtotal"].quantize(Decimal("0.01")),
            supports_platform_delivery=g["supports_platform_delivery"],
            supports_seller_delivery=g["supports_seller_delivery"],
            items=g["items"],
        )
        for g in grouped.values()
    ]

    discount_amount = Decimal("0.00")
    coupon_code: Optional[str] = None
    if cart.coupon and subtotal > Decimal("0.00"):
        try:
            coupon, discount_amount = validate_coupon(db, cart.coupon.code, subtotal)
            coupon_code = coupon.code
        except HTTPException:
            # Clear stale/ineligible coupon automatically when cart changes
            cart.coupon_id = None
            db.flush()

    method, shipping_cost = calculate_shipping_cost(db, subtotal, shipping_method_id)
    total_amount = max(Decimal("0.00"), subtotal - discount_amount + shipping_cost).quantize(Decimal("0.01"))

    return CartResponse(
        id=cart.id,
        items=items_resp,
        seller_groups=seller_groups,
        item_count=total_qty,
        coupon_code=coupon_code,
        subtotal=subtotal.quantize(Decimal("0.01")),
        discount_amount=discount_amount.quantize(Decimal("0.01")),
        shipping_cost=shipping_cost.quantize(Decimal("0.01")),
        total_amount=total_amount,
        shipping_method_id=method.id if method else None,
    )
