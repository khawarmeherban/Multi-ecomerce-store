"""Admin dashboard, inventory, coupon, customer, and reporting schemas."""

from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class InventoryUpdateRequest(BaseModel):
    """Update stock quantity or low-stock threshold."""

    quantity: int = Field(ge=0)
    low_stock_threshold: Optional[int] = Field(default=None, ge=0)


class InventoryResponse(BaseModel):
    """Inventory record with product and variant context."""

    id: int
    product_id: int
    product_name: str
    product_sku: str
    variant_id: Optional[int]
    variant_label: Optional[str]
    variant_sku: Optional[str]
    quantity: int
    reserved_quantity: int
    available_quantity: int
    low_stock_threshold: int
    is_low_stock: bool


class CouponCreateRequest(BaseModel):
    """Create promotional coupon."""

    code: str = Field(min_length=2, max_length=50)
    description: Optional[str] = Field(default=None, max_length=255)
    discount_type: Literal["percentage", "fixed"]
    discount_value: Decimal = Field(gt=0)
    min_order_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    max_discount_amount: Optional[Decimal] = Field(default=None, ge=0)
    usage_limit: Optional[int] = Field(default=None, gt=0)
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    is_active: bool = True


class CouponUpdateRequest(BaseModel):
    """Update promotional coupon."""

    description: Optional[str] = Field(default=None, max_length=255)
    discount_type: Optional[Literal["percentage", "fixed"]] = None
    discount_value: Optional[Decimal] = Field(default=None, gt=0)
    min_order_amount: Optional[Decimal] = Field(default=None, ge=0)
    max_discount_amount: Optional[Decimal] = Field(default=None, ge=0)
    usage_limit: Optional[int] = Field(default=None, gt=0)
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    is_active: Optional[bool] = None


class CouponResponse(BaseModel):
    """Serialized coupon."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    description: Optional[str]
    discount_type: str
    discount_value: Decimal
    min_order_amount: Decimal
    max_discount_amount: Optional[Decimal]
    usage_limit: Optional[int]
    used_count: int
    valid_from: Optional[datetime]
    valid_until: Optional[datetime]
    is_active: bool
    created_at: datetime


class CustomerAdminResponse(BaseModel):
    """Customer summary for admin management."""

    id: int
    full_name: str
    email: str
    phone: Optional[str]
    is_active: bool
    is_verified: bool
    order_count: int
    total_spent: Decimal
    created_at: datetime


class CustomerStatusUpdateRequest(BaseModel):
    """Activate or deactivate a customer account."""

    is_active: bool


class ReviewAdminUpdateRequest(BaseModel):
    """Approve or hide a customer review."""

    is_approved: bool


class DailySalesPoint(BaseModel):
    """Daily sales metric for dashboard chart."""

    date: str
    orders: int
    revenue: Decimal


class CategoryRevenuePoint(BaseModel):
    """Revenue grouped by category."""

    category_name: str
    units_sold: int
    revenue: Decimal


class DashboardRecentOrder(BaseModel):
    """Compact recent order row for admin dashboard."""

    id: int
    order_number: str
    customer_name: str
    status: str
    payment_status: str
    total_amount: Decimal
    created_at: datetime


class DashboardResponse(BaseModel):
    """Admin overview metrics."""

    total_sales: Decimal
    total_orders: int
    total_customers: int
    total_products: int
    low_stock_products: List[InventoryResponse]
    recent_orders: List[DashboardRecentOrder]
    sales_analytics: List[DailySalesPoint]


class TopSellingProductReport(BaseModel):
    """Top-selling product entry."""

    product_id: int
    name: str
    sku: str
    sales_count: int
    revenue: Decimal


class ReportsResponse(BaseModel):
    """Admin sales, order status, and category reports."""

    total_revenue: Decimal
    average_order_value: Decimal
    orders_by_status: dict[str, int]
    top_products: List[TopSellingProductReport]
    revenue_by_category: List[CategoryRevenuePoint]
