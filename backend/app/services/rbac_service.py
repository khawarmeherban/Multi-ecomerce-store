"""Role-Based Access Control (RBAC) permission catalog, seeding, and audit helpers."""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, Notification, Permission, Role, RolePermission, User, UserRole

# Canonical marketplace roles (preserving 'customer' as legacy buyer alias)
ROLE_DEFINITIONS: list[tuple[str, str]] = [
    ("super_admin", "Platform super administrator with unrestricted access"),
    ("admin", "Platform administrator managing sellers, catalog, orders, COD, and operations"),
    ("buyer", "Marketplace shopper with cart, checkout, order tracking, wishlist, and returns"),
    ("customer", "Legacy storefront buyer alias (equivalent to buyer)"),
    ("seller", "Approved marketplace vendor managing store, products, inventory, and seller orders"),
    ("seller_staff", "Delegated staff member operating within an assigned seller store"),
    ("support_agent", "Customer support specialist managing tickets, queries, and escalations"),
    ("delivery_staff", "Delivery agent handling assigned shipments, COD collection, and cash handover"),
]

# Granular permission codes: (code, module, description)
PERMISSION_DEFINITIONS: list[tuple[str, str, str]] = [
    # RBAC & Users
    ("rbac:manage", "rbac", "Manage roles, permissions, and user role assignments"),
    ("users:read", "users", "View user accounts"),
    ("users:manage", "users", "Activate, deactivate, or update user accounts"),
    ("audit:read", "audit", "View platform security and financial audit logs"),
    # Sellers & Stores
    ("sellers:apply", "sellers", "Submit a seller application"),
    ("sellers:read_all", "sellers", "View all seller applications and stores"),
    ("sellers:approve", "sellers", "Approve, reject, or suspend seller accounts"),
    ("sellers:manage_own", "sellers", "Manage own seller profile, store, and documents"),
    ("sellers:manage_staff", "sellers", "Add or manage staff members for own seller account"),
    # Categories & Products
    ("categories:manage", "categories", "Create, update, and delete global categories"),
    ("products:read_all", "products", "View all products across all sellers"),
    ("products:approve", "products", "Approve or reject seller-submitted products"),
    ("products:manage_all", "products", "Create, edit, or deactivate any product"),
    ("products:manage_own", "products", "Create, edit, and manage own seller products"),
    ("inventory:manage_own", "inventory", "Manage stock levels for own seller products"),
    ("inventory:manage_all", "inventory", "Manage stock levels platform-wide"),
    # Buyer Shopping
    ("cart:use", "cart", "Add items to cart and checkout"),
    ("wishlist:use", "wishlist", "Manage personal wishlist"),
    ("orders:create", "orders", "Place marketplace COD orders"),
    ("orders:read_own", "orders", "View own buyer orders and tracking"),
    ("returns:create", "returns", "Request returns on delivered seller orders"),
    # Seller & Admin Orders
    ("orders:read_all", "orders", "View all parent orders and seller orders"),
    ("orders:manage_all", "orders", "Update order statuses platform-wide"),
    ("seller_orders:read_own", "orders", "View seller orders belonging to own store"),
    ("seller_orders:manage_own", "orders", "Confirm, pack, and dispatch own seller orders"),
    # Delivery & Shipments
    ("delivery:assign", "delivery", "Assign delivery partners and delivery staff to shipments"),
    ("delivery:manage_own", "delivery", "Manage seller-arranged shipments and tracking"),
    ("delivery:execute", "delivery", "View assigned deliveries, update shipment status, confirm delivery"),
    # COD & Financial System
    ("cod:collect", "cod", "Record Cash on Delivery collection from buyer"),
    ("cod:handover", "cod", "Submit COD cash handover to NovaMart finance"),
    ("cod:reconcile", "cod", "Verify cash handovers, reconcile COD, record shortages/overages"),
    ("commissions:manage", "finance", "Configure global, category, and seller commission rates"),
    ("ledger:read_own", "finance", "View own seller financial ledger and earnings"),
    ("ledger:read_all", "finance", "View all seller ledgers and platform financial audit trail"),
    ("settlements:manage", "finance", "Create, approve, and pay seller settlements"),
    ("settlements:read_own", "finance", "View own seller settlements and payout history"),
    # Support & Operations
    ("support:create_ticket", "support", "Create support tickets"),
    ("support:manage_tickets", "support", "View, reply to, update, and escalate customer/seller tickets"),
    ("analytics:read", "analytics", "View admin dashboard KPIs and platform reports"),
    ("coupons:manage", "marketing", "Manage platform promotional coupons"),
    ("reviews:moderate", "reviews", "Approve or delete product reviews"),
]

ROLE_PERMISSION_MAP: dict[str, list[str]] = {
    "super_admin": [code for code, _, _ in PERMISSION_DEFINITIONS],
    "admin": [
        "users:read",
        "users:manage",
        "audit:read",
        "sellers:read_all",
        "sellers:approve",
        "categories:manage",
        "products:read_all",
        "products:approve",
        "products:manage_all",
        "inventory:manage_all",
        "orders:read_all",
        "orders:manage_all",
        "delivery:assign",
        "cod:reconcile",
        "commissions:manage",
        "ledger:read_all",
        "settlements:manage",
        "support:manage_tickets",
        "analytics:read",
        "coupons:manage",
        "reviews:moderate",
    ],
    "buyer": [
        "sellers:apply",
        "cart:use",
        "wishlist:use",
        "orders:create",
        "orders:read_own",
        "returns:create",
        "support:create_ticket",
    ],
    "customer": [
        "sellers:apply",
        "cart:use",
        "wishlist:use",
        "orders:create",
        "orders:read_own",
        "returns:create",
        "support:create_ticket",
    ],
    "seller": [
        "sellers:apply",
        "sellers:manage_own",
        "sellers:manage_staff",
        "products:manage_own",
        "inventory:manage_own",
        "seller_orders:read_own",
        "seller_orders:manage_own",
        "delivery:manage_own",
        "cod:collect",
        "cod:handover",
        "ledger:read_own",
        "settlements:read_own",
        "support:create_ticket",
    ],
    "seller_staff": [
        "products:manage_own",
        "inventory:manage_own",
        "seller_orders:read_own",
        "seller_orders:manage_own",
        "delivery:manage_own",
        "ledger:read_own",
        "settlements:read_own",
        "support:create_ticket",
    ],
    "support_agent": [
        "orders:read_all",
        "support:manage_tickets",
        "users:read",
        "sellers:read_all",
    ],
    "delivery_staff": [
        "delivery:execute",
        "cod:collect",
        "cod:handover",
        "support:create_ticket",
    ],
}


def seed_rbac(db: Session) -> dict[str, Role]:
    """Idempotently seed all 7 primary roles (+ customer alias), permissions, and role_permissions."""
    role_map: dict[str, Role] = {}
    for role_name, desc in ROLE_DEFINITIONS:
        role = db.scalar(select(Role).where(Role.name == role_name))
        if not role:
            role = Role(name=role_name, description=desc)
            db.add(role)
            db.flush()
        role_map[role_name] = role

    perm_map: dict[str, Permission] = {}
    for code, module, desc in PERMISSION_DEFINITIONS:
        perm = db.scalar(select(Permission).where(Permission.code == code))
        if not perm:
            perm = Permission(code=code, module=module, description=desc)
            db.add(perm)
            db.flush()
        perm_map[code] = perm

    for role_name, perm_codes in ROLE_PERMISSION_MAP.items():
        role = role_map[role_name]
        existing_perm_ids = set(
            db.scalars(select(RolePermission.permission_id).where(RolePermission.role_id == role.id)).all()
        )
        for code in perm_codes:
            perm = perm_map[code]
            if perm.id not in existing_perm_ids:
                db.add(RolePermission(role_id=role.id, permission_id=perm.id))

    db.flush()
    return role_map


def ensure_user_role(db: Session, user_id: int, role_id: int, assigned_by: Optional[int] = None) -> None:
    """Attach a role to user_roles if not already present."""
    exists = db.scalar(
        select(UserRole.id).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
    )
    if not exists:
        db.add(UserRole(user_id=user_id, role_id=role_id, assigned_by=assigned_by))
        db.flush()


def get_user_role_names(user: User) -> set[str]:
    """Return all role names assigned to a user (primary role + user_roles)."""
    names: set[str] = set()
    if user.role and user.role.name:
        names.add(user.role.name)
    for ur in getattr(user, "user_roles", []) or []:
        if ur.role and ur.role.name:
            names.add(ur.role.name)
    return names


def get_user_permissions(db: Session, user: User) -> set[str]:
    """Resolve all effective permission codes for a user from DB role_permissions."""
    role_ids: set[int] = set()
    if user.role_id:
        role_ids.add(user.role_id)
    for ur in getattr(user, "user_roles", []) or []:
        role_ids.add(ur.role_id)

    role_names = get_user_role_names(user)
    # Multiple assigned roles combine their permissions; super_admin is the sole all-permissions exception.
    if "super_admin" in role_names:
        return {code for code, _, _ in PERMISSION_DEFINITIONS}

    if not role_ids:
        return set()

    rows = db.scalars(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id.in_(role_ids))
    ).all()
    if rows:
        return set(rows)

    # Fallback to canonical map if role_permissions not yet populated in an older DB
    fallback: set[str] = set()
    for rname in role_names:
        fallback.update(ROLE_PERMISSION_MAP.get(rname, []))
    return fallback


def log_audit(
    db: Session,
    *,
    actor_id: Optional[int],
    action: str,
    entity_type: str,
    entity_id: Optional[Any] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    """Append an immutable audit log entry inside the current DB session."""
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details_json=details,
        ip_address=ip_address,
    )
    db.add(entry)
    return entry


def create_notification(
    db: Session,
    *,
    user_id: int,
    title: str,
    message: str,
    notification_type: str = "info",
    link_url: Optional[str] = None,
) -> Notification:
    """Create an in-app notification for a user."""
    notif = Notification(
        user_id=user_id,
        title=title[:160],
        message=message,
        notification_type=notification_type,
        link_url=link_url,
        is_read=False,
    )
    db.add(notif)
    return notif
