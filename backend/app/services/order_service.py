"""Transactional multi-vendor COD order creation, seller order splitting, inventory reservation, and status management."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Address,
    Category,
    CodCollection,
    CommissionRule,
    Inventory,
    InventoryMovement,
    Order,
    OrderItem,
    Payment,
    Product,
    ProductVariant,
    Seller,
    SellerOrder,
    Shipment,
    ShipmentEvent,
    Store,
    User,
)
from app.schemas.order import OrderCreateRequest
from app.services.cart_service import (
    calculate_shipping_cost,
    get_or_create_cart,
    validate_coupon,
)
from app.services.catalog_service import format_variant_label, get_variant_unit_price
from app.services.rbac_service import create_notification, log_audit

ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"pending", "confirmed", "processing", "shipped", "delivered", "cancelled"},
    "confirmed": {"confirmed", "processing", "shipped", "delivered", "cancelled"},
    "processing": {"processing", "shipped", "delivered", "cancelled"},
    "shipped": {"shipped", "delivered", "cancelled"},
    "delivered": {"delivered"},
    "cancelled": {"cancelled"},
}

TWO_PLACES = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _generate_order_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    token = uuid.uuid4().hex[:6].upper()
    return f"NM-{stamp}-{token}"


def _generate_shipment_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    token = uuid.uuid4().hex[:6].upper()
    return f"SHP-{stamp}-{token}"


def _lock_inventory_record(
    db: Session,
    product_id: int,
    variant_id: Optional[int],
) -> Inventory:
    stmt = select(Inventory).where(Inventory.product_id == product_id)
    if variant_id is not None:
        stmt = stmt.where(Inventory.variant_id == variant_id)
    else:
        stmt = stmt.where(Inventory.variant_id.is_(None))
    inv = db.scalar(stmt.with_for_update())
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inventory record missing for selected product/variant.",
        )
    return inv


def resolve_commission_rate(db: Session, seller: Seller, category_ids: list[int]) -> Decimal:
    """Resolve effective commission rate: Seller Rule -> Seller field -> Category Rule -> Category field -> Global Rule -> 10%."""
    seller_rule = db.scalar(
        select(CommissionRule)
        .where(
            CommissionRule.scope == "seller",
            CommissionRule.seller_id == seller.id,
            CommissionRule.is_active.is_(True),
        )
        .order_by(CommissionRule.id.desc())
    )
    if seller_rule is not None:
        return Decimal(seller_rule.rate_percent)

    if seller.commission_rate is not None:
        return Decimal(seller.commission_rate)

    if category_ids:
        cat_rule = db.scalar(
            select(CommissionRule)
            .where(
                CommissionRule.scope == "category",
                CommissionRule.category_id.in_(category_ids),
                CommissionRule.is_active.is_(True),
            )
            .order_by(CommissionRule.id.desc())
        )
        if cat_rule is not None:
            return Decimal(cat_rule.rate_percent)

        cat = db.scalar(
            select(Category).where(Category.id.in_(category_ids), Category.commission_rate.is_not(None))
        )
        if cat and cat.commission_rate is not None:
            return Decimal(cat.commission_rate)

    global_rule = db.scalar(
        select(CommissionRule)
        .where(CommissionRule.scope == "global", CommissionRule.is_active.is_(True))
        .order_by(CommissionRule.id.desc())
    )
    if global_rule is not None:
        return Decimal(global_rule.rate_percent)

    return Decimal("10.00")


def load_order_with_details(db: Session, order_id: int) -> Optional[Order]:
    """Fetch parent order with items, split seller orders, shipments, and payments eagerly loaded."""
    return db.scalar(
        select(Order)
        .options(
            joinedload(Order.items),
            joinedload(Order.payments),
            joinedload(Order.seller_orders).joinedload(SellerOrder.items),
            joinedload(Order.seller_orders).joinedload(SellerOrder.shipments),
        )
        .where(Order.id == order_id)
        .execution_options(populate_existing=True)
    )


def sync_parent_order_status(db: Session, parent_order_id: int) -> None:
    """Recompute parent order status from its child seller orders."""
    parent = db.scalar(
        select(Order).options(joinedload(Order.seller_orders)).where(Order.id == parent_order_id)
    )
    if not parent or not parent.seller_orders:
        return
    statuses = {so.status for so in parent.seller_orders}
    if statuses == {"cancelled"}:
        parent.status = "cancelled"
    elif statuses.issubset({"delivered", "cancelled", "returned"}):
        if "delivered" in statuses:
            parent.status = "delivered"
        else:
            parent.status = "cancelled"
    elif statuses.intersection({"shipped", "out_for_delivery", "delivered"}):
        parent.status = "shipped"
    elif statuses.intersection({"processing", "packed"}):
        parent.status = "processing"
    elif "confirmed" in statuses:
        parent.status = "confirmed"
    else:
        parent.status = "pending"


def _resolve_seller_delivery_mode(
    seller: Seller,
    store: Store,
    products: list[Product],
    requested_mode: Optional[str],
) -> str:
    """Validate and resolve 'platform' vs 'seller' delivery mode for a seller order."""
    can_platform = store.supports_platform_delivery and seller.delivery_mode_preference in {"platform", "hybrid"}
    can_seller = store.supports_seller_delivery and seller.delivery_mode_preference in {"seller", "hybrid"}

    if not can_platform and not can_seller:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Delivery is currently unavailable for store '{store.name}'.",
        )

    if requested_mode == "seller":
        if not can_seller:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Store '{store.name}' does not support seller-managed delivery.",
            )
        return "seller"
    if requested_mode == "platform":
        if not can_platform:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Store '{store.name}' does not support NovaMart platform delivery.",
            )
        return "platform"

    # Default based on product/seller preference
    if all(p.delivery_mode == "seller" for p in products) and can_seller:
        return "seller"
    if can_platform:
        return "platform"
    return "seller"


def create_order_from_cart(
    db: Session,
    user: User,
    payload: OrderCreateRequest,
    session_id: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> Order:
    """Create a multi-vendor COD parent order + split seller orders atomically with row-level inventory locks."""
    if (payload.payment_method or "cod").strip().lower() != "cod":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only Cash on Delivery (COD) is supported on NovaMart.",
        )

    cart = get_or_create_cart(db, user=user, session_id=session_id)
    if not cart.items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your shopping cart is empty.",
        )

    if payload.address_id is not None:
        address = db.scalar(
            select(Address).where(Address.id == payload.address_id, Address.user_id == user.id)
        )
        if not address:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Selected shipping address not found.",
            )

    subtotal = Decimal("0.00")
    prepared_items: list[tuple[Product, Seller, Store, Optional[ProductVariant], Inventory, int, Decimal]] = []

    # Fallback default approved seller/store for any legacy unowned product
    fallback_store = db.scalar(
        select(Store)
        .options(joinedload(Store.seller))
        .join(Seller, Store.seller_id == Seller.id)
        .where(Seller.status == "approved", Store.is_active.is_(True))
        .order_by(Store.id.asc())
    )

    # Lock items in a stable order so concurrent checkouts cannot oversell stock or deadlock each other.
    for item in sorted(cart.items, key=lambda c: (c.product_id, c.variant_id or 0)):
        product = db.scalar(
            select(Product)
            .options(joinedload(Product.seller), joinedload(Product.store))
            .where(Product.id == item.product_id)
        )
        if not product or not product.is_active or product.approval_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Product '{item.product.name if item.product else item.product_id}' is no longer available.",
            )

        seller = product.seller or (fallback_store.seller if fallback_store else None)
        store = product.store or fallback_store
        if not seller or seller.status != "approved" or not store or not store.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Seller for product '{product.name}' is not currently approved or active.",
            )

        variant: Optional[ProductVariant] = None
        if item.variant_id is not None:
            variant = db.scalar(
                select(ProductVariant).where(
                    ProductVariant.id == item.variant_id,
                    ProductVariant.product_id == product.id,
                    ProductVariant.is_active.is_(True),
                )
            )
            if not variant:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Selected variant for '{product.name}' is unavailable.",
                )

        inv = _lock_inventory_record(db, product.id, variant.id if variant else None)
        available = inv.quantity - inv.reserved_quantity
        if item.quantity > available:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Insufficient stock for '{product.name}'. Available: {available}, requested: {item.quantity}.",
            )

        unit_price = get_variant_unit_price(product, variant)
        subtotal += _q2(unit_price * item.quantity)
        prepared_items.append((product, seller, store, variant, inv, item.quantity, unit_price))

    # Resolve coupon (payload code overrides cart coupon if supplied)
    discount_amount = Decimal("0.00")
    applied_coupon = None
    coupon_code = payload.coupon_code or (cart.coupon.code if cart.coupon else None)
    if coupon_code:
        applied_coupon, discount_amount = validate_coupon(db, coupon_code, subtotal)
        applied_coupon.used_count += 1

    shipping_method, shipping_cost = calculate_shipping_cost(
        db,
        subtotal,
        payload.shipping_method_id,
    )
    total_amount = _q2(max(Decimal("0.00"), subtotal - discount_amount + shipping_cost))

    order_number = _generate_order_number()
    order = Order(
        order_number=order_number,
        user_id=user.id,
        idempotency_key=idempotency_key,
        address_id=payload.address_id,
        shipping_method_id=shipping_method.id if shipping_method else None,
        coupon_id=applied_coupon.id if applied_coupon else None,
        customer_name=payload.customer_name.strip(),
        customer_email=str(payload.customer_email).lower(),
        customer_phone=payload.customer_phone.strip(),
        shipping_address=payload.shipping_address.strip(),
        shipping_city=payload.shipping_city.strip(),
        shipping_postal_code=payload.shipping_postal_code.strip(),
        shipping_country=payload.shipping_country.strip(),
        status="pending",
        payment_status="pending",
        payment_method="cod",
        subtotal=_q2(subtotal),
        discount_amount=_q2(discount_amount),
        shipping_cost=_q2(shipping_cost),
        total_amount=total_amount,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(order)
    db.flush()

    # Group prepared items by seller_id
    seller_buckets: dict[int, list[tuple[Product, Seller, Store, Optional[ProductVariant], Inventory, int, Decimal]]] = defaultdict(list)
    for row in prepared_items:
        seller_buckets[row[1].id].append(row)

    ordered_seller_ids = sorted(seller_buckets.keys())
    remaining_discount = _q2(discount_amount)
    remaining_shipping = _q2(shipping_cost)
    prefs = payload.delivery_preferences or {}

    for idx, sid in enumerate(ordered_seller_ids, start=1):
        bucket = seller_buckets[sid]
        seller = bucket[0][1]
        store = bucket[0][2]
        seller_subtotal = sum((_q2(unit_price * qty) for _, _, _, _, _, qty, unit_price in bucket), Decimal("0.00"))

        is_last = idx == len(ordered_seller_ids)
        if is_last:
            seller_discount = remaining_discount
            seller_shipping = remaining_shipping
        else:
            ratio = (seller_subtotal / subtotal) if subtotal > Decimal("0.00") else Decimal("0.00")
            seller_discount = _q2(discount_amount * ratio)
            seller_shipping = _q2(shipping_cost * ratio)
            remaining_discount = _q2(remaining_discount - seller_discount)
            remaining_shipping = _q2(remaining_shipping - seller_shipping)

        seller_cod_amount = _q2(max(Decimal("0.00"), seller_subtotal - seller_discount + seller_shipping))
        category_ids = list({p.category_id for p, *_ in bucket})
        commission_rate = resolve_commission_rate(db, seller, category_ids)
        commission_base = max(Decimal("0.00"), seller_subtotal - seller_discount)
        commission_amount = _q2(commission_base * commission_rate / Decimal("100"))
        seller_net_amount = _q2(max(Decimal("0.00"), seller_cod_amount - commission_amount))

        delivery_mode = _resolve_seller_delivery_mode(
            seller,
            store,
            [p for p, *_ in bucket],
            prefs.get(seller.id),
        )

        seller_order = SellerOrder(
            seller_order_number=f"{order_number}-S{idx}",
            parent_order_id=order.id,
            seller_id=seller.id,
            store_id=store.id,
            status="pending",
            delivery_mode=delivery_mode,
            subtotal=_q2(seller_subtotal),
            discount_amount=_q2(seller_discount),
            shipping_cost=_q2(seller_shipping),
            cod_amount=seller_cod_amount,
            commission_rate=commission_rate,
            commission_amount=commission_amount,
            seller_net_amount=seller_net_amount,
            payment_collection_status="pending",
            settlement_status="unsettled",
        )
        db.add(seller_order)
        db.flush()

        for product, _, _, variant, inv, qty, unit_price in bucket:
            line_total = _q2(unit_price * qty)
            db.add(
                OrderItem(
                    order_id=order.id,
                    seller_order_id=seller_order.id,
                    seller_id=seller.id,
                    store_id=store.id,
                    product_id=product.id,
                    variant_id=variant.id if variant else None,
                    product_name=product.name,
                    product_sku=variant.sku if variant else product.sku,
                    variant_label=format_variant_label(variant),
                    unit_price=unit_price,
                    quantity=qty,
                    line_total=line_total,
                )
            )
            # Safely reserve inventory at order placement; converted to deduction on shipment/delivery
            reserved_before = inv.reserved_quantity
            inv.reserved_quantity += qty
            product.sales_count += qty
            db.add(
                InventoryMovement(
                    inventory_id=inv.id,
                    product_id=product.id,
                    variant_id=variant.id if variant else None,
                    seller_id=seller.id,
                    order_id=order.id,
                    seller_order_id=seller_order.id,
                    movement_type="reserve",
                    quantity_change=-qty,
                    quantity_before=inv.quantity,
                    quantity_after=inv.quantity,
                    reserved_before=reserved_before,
                    reserved_after=inv.reserved_quantity,
                    reason=f"Reserved for order {seller_order.seller_order_number}",
                    performed_by=user.id,
                )
            )

        shipment = Shipment(
            shipment_number=_generate_shipment_number(),
            parent_order_id=order.id,
            seller_order_id=seller_order.id,
            delivery_mode=delivery_mode,
            status="pending",
        )
        db.add(shipment)
        db.flush()
        db.add(
            ShipmentEvent(
                shipment_id=shipment.id,
                status="pending",
                notes=f"Shipment initialized ({delivery_mode}-managed delivery)",
                recorded_by=user.id,
            )
        )

        db.add(
            CodCollection(
                parent_order_id=order.id,
                seller_order_id=seller_order.id,
                shipment_id=shipment.id,
                expected_amount=seller_cod_amount,
                collected_amount=Decimal("0.00"),
                variance_amount=Decimal("0.00"),
                status="pending",
            )
        )

        create_notification(
            db,
            user_id=seller.user_id,
            title="New COD Order Received",
            message=f"Order {seller_order.seller_order_number} (${seller_cod_amount:.2f} COD) has been placed for {store.name}.",
            notification_type="info",
            link_url="/seller/orders.html",
        )

    db.add(
        Payment(
            order_id=order.id,
            payment_method="cod",
            provider="cash_on_delivery",
            amount=total_amount,
            currency="USD",
            status="pending",
        )
    )

    log_audit(
        db,
        actor_id=user.id,
        action="order.created",
        entity_type="order",
        entity_id=order.id,
        details={
            "order_number": order.order_number,
            "seller_count": len(ordered_seller_ids),
            "total_cod": str(total_amount),
        },
    )

    # Clear cart after order creation
    for cart_item in list(cart.items):
        db.delete(cart_item)
    cart.coupon_id = None

    db.commit()
    loaded = load_order_with_details(db, order.id)
    assert loaded is not None
    return loaded


def release_or_restore_seller_order_inventory(
    db: Session,
    seller_order: SellerOrder,
    *,
    reason: str,
    performed_by: Optional[int] = None,
) -> None:
    """Release reserved stock (or restore deducted stock if already shipped) for a cancelled/failed seller order."""
    was_deducted = seller_order.status in {"shipped", "out_for_delivery", "delivered"}
    items = list(db.scalars(select(OrderItem).where(OrderItem.seller_order_id == seller_order.id)).all())
    for item in items:
        if item.product_id is None:
            continue
        stmt = select(Inventory).where(Inventory.product_id == item.product_id)
        if item.variant_id is not None:
            stmt = stmt.where(Inventory.variant_id == item.variant_id)
        else:
            stmt = stmt.where(Inventory.variant_id.is_(None))
        inv = db.scalar(stmt.with_for_update())
        if inv:
            qty_before = inv.quantity
            res_before = inv.reserved_quantity
            if was_deducted or inv.reserved_quantity < item.quantity:
                inv.quantity += item.quantity
                mtype = "return"
            else:
                inv.reserved_quantity = max(0, inv.reserved_quantity - item.quantity)
                mtype = "release"
            db.add(
                InventoryMovement(
                    inventory_id=inv.id,
                    product_id=item.product_id,
                    variant_id=item.variant_id,
                    seller_id=seller_order.seller_id,
                    order_id=seller_order.parent_order_id,
                    seller_order_id=seller_order.id,
                    movement_type=mtype,
                    quantity_change=item.quantity,
                    quantity_before=qty_before,
                    quantity_after=inv.quantity,
                    reserved_before=res_before,
                    reserved_after=inv.reserved_quantity,
                    reason=reason,
                    performed_by=performed_by,
                )
            )
        product = db.get(Product, item.product_id)
        if product:
            product.sales_count = max(0, product.sales_count - item.quantity)


def deduct_reserved_inventory_for_seller_order(
    db: Session,
    seller_order: SellerOrder,
    *,
    performed_by: Optional[int] = None,
) -> None:
    """Convert reserved stock into actual deducted stock when a seller order is shipped."""
    items = list(db.scalars(select(OrderItem).where(OrderItem.seller_order_id == seller_order.id)).all())
    for item in items:
        if item.product_id is None:
            continue
        stmt = select(Inventory).where(Inventory.product_id == item.product_id)
        if item.variant_id is not None:
            stmt = stmt.where(Inventory.variant_id == item.variant_id)
        else:
            stmt = stmt.where(Inventory.variant_id.is_(None))
        inv = db.scalar(stmt.with_for_update())
        if inv and inv.reserved_quantity >= item.quantity and inv.quantity >= item.quantity:
            qty_before = inv.quantity
            res_before = inv.reserved_quantity
            inv.reserved_quantity -= item.quantity
            inv.quantity -= item.quantity
            db.add(
                InventoryMovement(
                    inventory_id=inv.id,
                    product_id=item.product_id,
                    variant_id=item.variant_id,
                    seller_id=seller_order.seller_id,
                    order_id=seller_order.parent_order_id,
                    seller_order_id=seller_order.id,
                    movement_type="deduct",
                    quantity_change=-item.quantity,
                    quantity_before=qty_before,
                    quantity_after=inv.quantity,
                    reserved_before=res_before,
                    reserved_after=inv.reserved_quantity,
                    reason=f"Dispatched for {seller_order.seller_order_number}",
                    performed_by=performed_by,
                )
            )


def transition_order_status(
    db: Session,
    order: Order,
    new_status: str,
    payment_status: Optional[str] = None,
    tracking_number: Optional[str] = None,
    actor_id: Optional[int] = None,
) -> Order:
    """Update parent order status safely. Never auto-settles COD on delivery; restores inventory on cancellation."""
    allowed = ALLOWED_STATUS_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot transition order from '{order.status}' to '{new_status}'.",
        )

    previous_status = order.status
    order.status = new_status

    if tracking_number is not None:
        order.tracking_number = tracking_number.strip() or None

    # Only update payment_status if explicitly provided (never auto-mark paid on COD delivery!)
    if payment_status is not None:
        order.payment_status = payment_status
        for payment in order.payments:
            if payment_status == "paid":
                payment.status = "completed"
                payment.paid_at = payment.paid_at or datetime.now(timezone.utc)
            elif payment_status in {"failed", "refunded", "pending"}:
                payment.status = payment_status

    # Propagate status to child seller orders
    seller_orders = list(db.scalars(select(SellerOrder).where(SellerOrder.parent_order_id == order.id)).all())
    if new_status == "cancelled" and previous_status != "cancelled":
        if seller_orders:
            for so in seller_orders:
                if so.status != "cancelled":
                    release_or_restore_seller_order_inventory(
                        db, so, reason=f"Parent order {order.order_number} cancelled", performed_by=actor_id
                    )
                    so.status = "cancelled"
                    if so.cod_collection and so.cod_collection.status == "pending":
                        so.cod_collection.status = "failed"
                        so.payment_collection_status = "failed"
        else:
            # Legacy order without seller_orders
            for item in order.items:
                if item.product_id is not None:
                    stmt = select(Inventory).where(Inventory.product_id == item.product_id)
                    if item.variant_id is not None:
                        stmt = stmt.where(Inventory.variant_id == item.variant_id)
                    else:
                        stmt = stmt.where(Inventory.variant_id.is_(None))
                    inv = db.scalar(stmt.with_for_update())
                    if inv:
                        if inv.reserved_quantity >= item.quantity:
                            inv.reserved_quantity -= item.quantity
                        else:
                            inv.quantity += item.quantity
                    product = db.get(Product, item.product_id)
                    if product:
                        product.sales_count = max(0, product.sales_count - item.quantity)
    elif new_status == "shipped":
        for so in seller_orders:
            if so.status in {"pending", "confirmed", "processing", "packed"}:
                deduct_reserved_inventory_for_seller_order(db, so, performed_by=actor_id)
                so.status = "shipped"
                for shp in so.shipments:
                    if tracking_number:
                        shp.tracking_number = tracking_number.strip()
                    shp.status = "in_transit"
                    shp.shipped_at = shp.shipped_at or datetime.now(timezone.utc)
    elif new_status in {"confirmed", "processing", "delivered"}:
        for so in seller_orders:
            if so.status not in {"cancelled", "returned", "delivered"}:
                if new_status == "delivered" and so.status in {"pending", "confirmed", "processing", "packed"}:
                    deduct_reserved_inventory_for_seller_order(db, so, performed_by=actor_id)
                so.status = new_status

    db.commit()
    loaded = load_order_with_details(db, order.id)
    assert loaded is not None
    return loaded
