"""ORM model exports so Alembic and SQLAlchemy metadata register all tables."""

from app.models.catalog import (
    Category,
    Inventory,
    InventoryMovement,
    Product,
    ProductImage,
    ProductVariant,
)
from app.models.delivery import DeliveryPartner, Shipment, ShipmentEvent
from app.models.engagement import Cart, CartItem, ProductReview, Wishlist, WishlistItem
from app.models.finance import (
    CashHandover,
    CodCollection,
    CommissionRule,
    SellerLedgerEntry,
    SellerSettlement,
    SettlementItem,
)
from app.models.order import Coupon, Order, OrderItem, Payment, SellerOrder, ShippingMethod
from app.models.seller import Seller, SellerDocument, SellerStaff, Store
from app.models.support import ReturnRequest, SupportMessage, SupportTicket
from app.models.user import Address, AuditLog, Notification, Permission, Role, RolePermission, User, UserRole

__all__ = [
    "Role",
    "Permission",
    "RolePermission",
    "UserRole",
    "User",
    "Address",
    "AuditLog",
    "Notification",
    "Seller",
    "SellerDocument",
    "Store",
    "SellerStaff",
    "Category",
    "Product",
    "ProductImage",
    "ProductVariant",
    "Inventory",
    "InventoryMovement",
    "Cart",
    "CartItem",
    "Wishlist",
    "WishlistItem",
    "ProductReview",
    "ShippingMethod",
    "Coupon",
    "Order",
    "SellerOrder",
    "OrderItem",
    "Payment",
    "DeliveryPartner",
    "Shipment",
    "ShipmentEvent",
    "CommissionRule",
    "CashHandover",
    "CodCollection",
    "SellerSettlement",
    "SettlementItem",
    "SellerLedgerEntry",
    "SupportTicket",
    "SupportMessage",
    "ReturnRequest",
]
