"""Shopping cart, wishlist, coupon application, and shipping method schemas."""

from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ShippingMethodResponse(BaseModel):
    """Active shipping option."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str]
    cost: Decimal
    free_shipping_threshold: Optional[Decimal]
    estimated_days: Optional[str]


class CartItemAddRequest(BaseModel):
    """Add product or variant to cart."""

    product_id: int
    variant_id: Optional[int] = None
    quantity: int = Field(default=1, ge=1, le=99)


class CartItemUpdateRequest(BaseModel):
    """Update cart line item quantity."""

    quantity: int = Field(ge=1, le=99)


class CartCouponApplyRequest(BaseModel):
    """Apply promotional coupon code to cart."""

    code: str = Field(min_length=2, max_length=50)


class CartItemResponse(BaseModel):
    """Serialized cart item with server-computed pricing."""

    id: int
    product_id: int
    variant_id: Optional[int]
    product_name: str
    product_slug: str
    sku: str
    variant_label: Optional[str]
    image_url: Optional[str]
    unit_price: Decimal
    quantity: int
    line_total: Decimal
    available_stock: int
    seller_id: Optional[int] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    delivery_mode: str = "platform"


class CartSellerGroupResponse(BaseModel):
    """Items in cart grouped by seller/store for multi-vendor checkout transparency."""

    seller_id: Optional[int] = None
    store_id: Optional[int] = None
    store_name: str
    subtotal: Decimal = Decimal("0.00")
    supports_platform_delivery: bool = True
    supports_seller_delivery: bool = True
    items: List[CartItemResponse] = Field(default_factory=list)


class CartResponse(BaseModel):
    """Full cart state with server-calculated totals and seller groupings."""

    id: Optional[int] = None
    items: List[CartItemResponse] = Field(default_factory=list)
    seller_groups: List[CartSellerGroupResponse] = Field(default_factory=list)
    item_count: int = 0
    coupon_code: Optional[str] = None
    subtotal: Decimal = Decimal("0.00")
    discount_amount: Decimal = Decimal("0.00")
    shipping_cost: Decimal = Decimal("0.00")
    total_amount: Decimal = Decimal("0.00")
    shipping_method_id: Optional[int] = None


class WishlistItemAddRequest(BaseModel):
    """Add product to wishlist."""

    product_id: int
    variant_id: Optional[int] = None


class WishlistItemResponse(BaseModel):
    """Serialized wishlist item."""

    id: int
    product_id: int
    variant_id: Optional[int]
    product_name: str
    product_slug: str
    price: Decimal
    discount_price: Optional[Decimal]
    effective_price: Decimal
    image_url: Optional[str]
    available_stock: int
    variant_label: Optional[str] = None


class WishlistResponse(BaseModel):
    """Customer wishlist contents."""

    id: Optional[int] = None
    items: List[WishlistItemResponse] = Field(default_factory=list)
    item_count: int = 0
