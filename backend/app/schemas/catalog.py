"""Catalog schemas: categories, products, images, variants, and reviews."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import PaginationMeta


class CategoryBase(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: Optional[str] = Field(default=None, max_length=140)
    parent_id: Optional[int] = None
    description: Optional[str] = None
    image_url: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = True
    sort_order: int = 0


class CategoryCreateRequest(CategoryBase):
    """Admin create category or subcategory payload."""


class CategoryUpdateRequest(BaseModel):
    """Admin update category payload."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    slug: Optional[str] = Field(default=None, max_length=140)
    parent_id: Optional[int] = None
    description: Optional[str] = None
    image_url: Optional[str] = Field(default=None, max_length=500)
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class CategoryResponse(BaseModel):
    """Serialized category with optional nested subcategories."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: Optional[int]
    name: str
    slug: str
    description: Optional[str]
    image_url: Optional[str]
    is_active: bool
    sort_order: int
    product_count: int = 0
    subcategories: List["CategoryResponse"] = Field(default_factory=list)


class ProductImageRequest(BaseModel):
    """Product image input payload."""

    image_url: str = Field(min_length=1, max_length=500)
    alt_text: Optional[str] = Field(default=None, max_length=255)
    is_primary: bool = False
    sort_order: int = 0


class ProductImageResponse(BaseModel):
    """Serialized product image."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    image_url: str
    alt_text: Optional[str]
    is_primary: bool
    sort_order: int


class ProductVariantCreateRequest(BaseModel):
    """Variant creation payload with initial stock."""

    sku: str = Field(min_length=2, max_length=100)
    size: Optional[str] = Field(default=None, max_length=50)
    color: Optional[str] = Field(default=None, max_length=50)
    color_hex: Optional[str] = Field(default=None, max_length=20)
    price_adjustment: Decimal = Field(default=Decimal("0.00"))
    is_active: bool = True
    stock_quantity: int = Field(default=0, ge=0)
    low_stock_threshold: int = Field(default=5, ge=0)


class ProductVariantUpdateRequest(BaseModel):
    """Variant update payload."""

    sku: Optional[str] = Field(default=None, min_length=2, max_length=100)
    size: Optional[str] = Field(default=None, max_length=50)
    color: Optional[str] = Field(default=None, max_length=50)
    color_hex: Optional[str] = Field(default=None, max_length=20)
    price_adjustment: Optional[Decimal] = None
    is_active: Optional[bool] = None
    stock_quantity: Optional[int] = Field(default=None, ge=0)
    low_stock_threshold: Optional[int] = Field(default=None, ge=0)


class ProductVariantResponse(BaseModel):
    """Serialized variant with available stock."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    size: Optional[str]
    color: Optional[str]
    color_hex: Optional[str]
    price_adjustment: Decimal
    is_active: bool
    available_stock: int = 0
    inventory_id: Optional[int] = None


class ProductCreateRequest(BaseModel):
    """Admin product creation payload."""

    category_id: int
    name: str = Field(min_length=2, max_length=200)
    slug: Optional[str] = Field(default=None, max_length=220)
    sku: str = Field(min_length=2, max_length=80)
    brand: Optional[str] = Field(default=None, max_length=100)
    short_description: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = None
    price: Decimal = Field(ge=0)
    discount_price: Optional[Decimal] = Field(default=None, ge=0)
    is_active: bool = True
    is_featured: bool = False
    is_trending: bool = False
    is_best_seller: bool = False
    stock_quantity: int = Field(default=0, ge=0)
    low_stock_threshold: int = Field(default=5, ge=0)
    images: List[ProductImageRequest] = Field(default_factory=list)
    variants: List[ProductVariantCreateRequest] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_discount(self) -> "ProductCreateRequest":
        if self.discount_price is not None and self.discount_price > self.price:
            raise ValueError("discount_price cannot exceed price.")
        return self


class ProductUpdateRequest(BaseModel):
    """Admin product update payload."""

    category_id: Optional[int] = None
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    slug: Optional[str] = Field(default=None, max_length=220)
    sku: Optional[str] = Field(default=None, min_length=2, max_length=80)
    brand: Optional[str] = Field(default=None, max_length=100)
    short_description: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = None
    price: Optional[Decimal] = Field(default=None, ge=0)
    discount_price: Optional[Decimal] = Field(default=None, ge=0)
    clear_discount_price: bool = False
    is_active: Optional[bool] = None
    is_featured: Optional[bool] = None
    is_trending: Optional[bool] = None
    is_best_seller: Optional[bool] = None
    stock_quantity: Optional[int] = Field(default=None, ge=0)


class ReviewCreateRequest(BaseModel):
    """Customer product review submission."""

    rating: int = Field(ge=1, le=5)
    title: Optional[str] = Field(default=None, max_length=150)
    comment: Optional[str] = Field(default=None, max_length=2000)


class ReviewResponse(BaseModel):
    """Serialized product review."""

    id: int
    product_id: int
    user_id: int
    author_name: str
    rating: int
    title: Optional[str]
    comment: Optional[str]
    is_verified_purchase: bool
    is_approved: bool
    created_at: datetime


class ProductSummaryCategory(BaseModel):
    """Lightweight category reference embedded in product responses."""

    id: int
    name: str
    slug: str


class ProductListItemResponse(BaseModel):
    """Product card representation for listings and search."""

    id: int
    name: str
    slug: str
    sku: str
    brand: Optional[str]
    short_description: Optional[str]
    price: Decimal
    discount_price: Optional[Decimal]
    effective_price: Decimal
    is_active: bool
    is_featured: bool
    is_trending: bool
    is_best_seller: bool
    rating_avg: Decimal
    review_count: int
    sales_count: int
    available_stock: int
    primary_image: Optional[str]
    category: ProductSummaryCategory
    seller_id: Optional[int] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    store_slug: Optional[str] = None
    approval_status: str = "approved"
    delivery_mode: str = "platform"
    created_at: datetime


class ProductDetailResponse(ProductListItemResponse):
    """Full product detail including gallery, variants, and reviews."""

    description: Optional[str]
    images: List[ProductImageResponse] = Field(default_factory=list)
    variants: List[ProductVariantResponse] = Field(default_factory=list)
    reviews: List[ReviewResponse] = Field(default_factory=list)


class PaginatedProductsResponse(BaseModel):
    """Paginated product catalog response."""

    items: List[ProductListItemResponse]
    meta: PaginationMeta
