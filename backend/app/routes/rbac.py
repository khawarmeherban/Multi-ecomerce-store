"""RBAC management routes: roles, permissions, user role assignments, and audit logs."""

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import require_permissions
from app.models import AuditLog, Permission, Role, RolePermission, User, UserRole
from app.schemas.common import MessageResponse
from app.services.rbac_service import ensure_user_role, log_audit

router = APIRouter(prefix="/api/rbac", tags=["RBAC & Audit"])


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    module: str
    description: Optional[str] = None


class RoleOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    permissions: list[str] = Field(default_factory=list)


class RolePermissionsUpdateRequest(BaseModel):
    permission_codes: list[str]


class UserRoleAssignRequest(BaseModel):
    role_name: str
    set_primary: bool = True


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: Optional[int]
    action: str
    entity_type: str
    entity_id: Optional[str]
    details_json: Optional[dict[str, Any]]
    ip_address: Optional[str]
    created_at: datetime


@router.get("/permissions", response_model=list[PermissionOut])
def list_permissions(
    _: User = Depends(require_permissions("users:read")),
    db: Session = Depends(get_db),
):
    """List all granular platform permissions."""
    return list(db.scalars(select(Permission).order_by(Permission.module.asc(), Permission.code.asc())).all())


@router.get("/roles", response_model=list[RoleOut])
def list_roles(
    _: User = Depends(require_permissions("users:read")),
    db: Session = Depends(get_db),
):
    """List all roles along with their assigned permission codes."""
    roles = list(
        db.scalars(
            select(Role)
            .options(joinedload(Role.role_permissions).joinedload(RolePermission.permission))
            .order_by(Role.id.asc())
        )
        .unique()
        .all()
    )
    return [
        RoleOut(
            id=r.id,
            name=r.name,
            description=r.description,
            permissions=sorted([rp.permission.code for rp in r.role_permissions if rp.permission]),
        )
        for r in roles
    ]


@router.put("/roles/{role_id}/permissions", response_model=RoleOut)
def update_role_permissions(
    role_id: int,
    payload: RolePermissionsUpdateRequest,
    current_user: User = Depends(require_permissions("rbac:manage")),
    db: Session = Depends(get_db),
):
    """Replace the permission set for a role (Super Admin / rbac:manage only)."""
    role = db.get(Role, role_id)
    if not role:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    if role.name == "super_admin":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot modify super_admin permissions.")

    perms = list(db.scalars(select(Permission).where(Permission.code.in_(payload.permission_codes))).all())
    found_codes = {p.code for p in perms}
    missing = set(payload.permission_codes) - found_codes
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown permission codes: {', '.join(sorted(missing))}",
        )

    existing = list(db.scalars(select(RolePermission).where(RolePermission.role_id == role_id)).all())
    for rp in existing:
        db.delete(rp)
    db.flush()

    for p in perms:
        db.add(RolePermission(role_id=role_id, permission_id=p.id))

    log_audit(
        db,
        actor_id=current_user.id,
        action="rbac.role_permissions.updated",
        entity_type="role",
        entity_id=role_id,
        details={"role": role.name, "permissions": sorted(found_codes)},
    )
    db.commit()
    return RoleOut(id=role.id, name=role.name, description=role.description, permissions=sorted(found_codes))


@router.post("/users/{user_id}/roles", response_model=MessageResponse)
def assign_user_role(
    user_id: int,
    payload: UserRoleAssignRequest,
    current_user: User = Depends(require_permissions("rbac:manage")),
    db: Session = Depends(get_db),
):
    """Assign a role to a user."""
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    role = db.scalar(select(Role).where(Role.name == payload.role_name))
    if not role:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")

    ensure_user_role(db, user.id, role.id, assigned_by=current_user.id)
    if payload.set_primary:
        user.role_id = role.id

    log_audit(
        db,
        actor_id=current_user.id,
        action="rbac.user_role.assigned",
        entity_type="user",
        entity_id=user.id,
        details={"role": role.name, "set_primary": payload.set_primary},
    )
    db.commit()
    return MessageResponse(message=f"Role '{role.name}' assigned to user {user.email}.")


@router.get("/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permissions("audit:read")),
    db: Session = Depends(get_db),
):
    """View recent security, operational, and financial audit logs."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    return list(db.scalars(stmt).all())
