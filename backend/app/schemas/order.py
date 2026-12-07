"""Order checkout, tracking, and payment schemas."""

from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.common import PaginationMeta


class OrderCreateRequest(BaseModel):
    """Checkout submission payload (totals are always computed server-side)."""

    customer_name: str = Field(min_length=2, max_length=120)
    customer_email: EmailStr
    customer_phone: str = Field(min_length=5, max_length=30)
    shipping_address: str = Field(min_length=5, max_length=500)
    shipping_city: str = Field(min_length=2, max_length=100)
    shipping_postal_code: str = Field(min_length=2, max_length=30)
    shipping_country: str = Field(default="United States", min_length=2, max_length=100)
    address_id: Optional[int] = None
    shipping_method_id: Optional[int] = None
    coupon_code: Optional[str] = Field(default=None, max_length=50)
    payment_method: str = "cod"
    delivery_preferences: Optional[dict[int, Literal["platform", "seller"]]] = None
    notes: Optional[str] = Field(default=None, max_length=1000)


class OrderItemResponse(BaseModel):
    """Historical order line item snapshot."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    seller_order_id: Optional[int] = None
    seller_id: Optional[int] = None
    store_id: Optional[int] = None
    product_id: Optional[int]
    variant_id: Optional[int]
    product_name: str
    product_sku: str
    variant_label: Optional[str]
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class PaymentResponse(BaseModel):
    """Payment transaction details."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    payment_method: str
    provider: Optional[str]
    transaction_id: Optional[str]
    amount: Decimal
    currency: str
    status: str
    paid_at: Optional[datetime]
    created_at: datetime


class ShipmentSummaryResponse(BaseModel):
    """Lightweight shipment tracking summary embedded in seller orders."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    shipment_number: str
    delivery_mode: str
    courier_name: Optional[str] = None
    tracking_number: Optional[str] = None
    status: str
    delivery_agent_id: Optional[int] = None
    shipped_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None


class SellerOrderResponse(BaseModel):
    """Per-seller sub-order split from a parent checkout order."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    seller_order_number: str
    parent_order_id: int
    seller_id: int
    store_id: int
    status: str
    delivery_mode: str
    subtotal: Decimal
    discount_amount: Decimal
    shipping_cost: Decimal
    cod_amount: Decimal
    commission_rate: Decimal
    commission_amount: Decimal
    seller_net_amount: Decimal
    payment_collection_status: str
    settlement_status: str
    notes: Optional[str] = None
    created_at: datetime
    items: List[OrderItemResponse] = Field(default_factory=list)
    shipments: List[ShipmentSummaryResponse] = Field(default_factory=list)


class OrderResponse(BaseModel):
    """Full parent order details with split seller orders, items, and payments."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    order_number: str
    user_id: int
    customer_name: str
    customer_email: str
    customer_phone: str
    shipping_address: str
    shipping_city: str
    shipping_postal_code: str
    shipping_country: str
    status: str
    payment_status: str
    payment_method: str
    subtotal: Decimal
    discount_amount: Decimal
    shipping_cost: Decimal
    total_amount: Decimal
    notes: Optional[str]
    tracking_number: Optional[str]
    created_at: datetime
    updated_at: datetime
    items: List[OrderItemResponse] = Field(default_factory=list)
    seller_orders: List[SellerOrderResponse] = Field(default_factory=list)
    payments: List[PaymentResponse] = Field(default_factory=list)


class OrderListResponse(BaseModel):
    """Paginated orders list."""

    items: List[OrderResponse]
    meta: PaginationMeta


class OrderStatusUpdateRequest(BaseModel):
    """Admin order/delivery status transition payload."""

    status: Literal["pending", "confirmed", "processing", "shipped", "delivered", "cancelled"]
    payment_status: Optional[Literal["pending", "paid", "failed", "refunded"]] = None
    tracking_number: Optional[str] = Field(default=None, max_length=100)
