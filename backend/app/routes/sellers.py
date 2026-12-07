"""Seller onboarding, KYC documents, stores, seller staff, and admin seller approval routes."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import BASE_DIR, get_settings
from app.database import get_db
from app.middleware.auth import (
    auth_rate_limiter,
    get_current_user,
    require_permissions,
    require_seller,
)
from app.models import Role, Seller, SellerDocument, SellerStaff, Store, User, UserRole
from app.schemas.auth import TokenResponse
from app.schemas.common import MessageResponse
from app.routes.auth import _serialize_user
from app.services.rbac_service import create_notification, ensure_user_role, log_audit
from app.utils.security import create_access_token, hash_password, slugify

router = APIRouter(tags=["Sellers & Stores"])

ALLOWED_DOC_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
MAX_DOC_BYTES = 5 * 1024 * 1024


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    seller_id: int
    name: str
    slug: str
    description: Optional[str] = None
    logo_url: Optional[str] = None
    banner_url: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    pickup_address: Optional[str] = None
    pickup_city: Optional[str] = None
    pickup_postal_code: Optional[str] = None
    pickup_country: str
    supports_platform_delivery: bool
    supports_seller_delivery: bool
    is_active: bool
    rating_avg: Decimal
    total_sales: int


class SellerDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    seller_id: int
    document_type: str
    file_name: str
    file_url: str
    verification_status: str
    notes: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    created_at: datetime


class SellerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    business_name: str
    legal_name: Optional[str] = None
    business_type: str
    tax_id: Optional[str] = None
    business_email: str
    business_phone: str
    business_address: str
    city: str
    country: str
    status: str
    rejection_reason: Optional[str] = None
    verified_at: Optional[datetime] = None
    commission_rate: Optional[Decimal] = None
    delivery_mode_preference: str
    store: Optional[StoreOut] = None
    documents: list[SellerDocumentOut] = Field(default_factory=list)
    created_at: datetime


class SellerRegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str = Field(min_length=5, max_length=30)
    password: str = Field(min_length=8, max_length=128)
    business_name: str = Field(min_length=2, max_length=180)
    legal_name: Optional[str] = Field(default=None, max_length=200)
    business_type: str = Field(default="individual", max_length=50)
    tax_id: Optional[str] = Field(default=None, max_length=80)
    business_address: str = Field(min_length=4, max_length=500)
    city: str = Field(min_length=2, max_length=100)
    country: str = Field(default="United States", min_length=2, max_length=100)
    store_name: str = Field(min_length=2, max_length=180)
    store_description: Optional[str] = None
    delivery_mode_preference: str = Field(default="hybrid")


class SellerApplyRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=180)
    legal_name: Optional[str] = Field(default=None, max_length=200)
    business_type: str = Field(default="individual", max_length=50)
    tax_id: Optional[str] = Field(default=None, max_length=80)
    business_email: EmailStr
    business_phone: str = Field(min_length=5, max_length=30)
    business_address: str = Field(min_length=4, max_length=500)
    city: str = Field(min_length=2, max_length=100)
    country: str = Field(default="United States", min_length=2, max_length=100)
    store_name: str = Field(min_length=2, max_length=180)
    store_description: Optional[str] = None
    delivery_mode_preference: str = Field(default="hybrid")


class SellerRegisterResponse(BaseModel):
    auth: TokenResponse
    seller: SellerOut


class StoreUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=180)
    description: Optional[str] = None
    logo_url: Optional[str] = None
    banner_url: Optional[str] = None
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = None
    pickup_address: Optional[str] = None
    pickup_city: Optional[str] = None
    pickup_postal_code: Optional[str] = None
    pickup_country: Optional[str] = None
    supports_platform_delivery: Optional[bool] = None
    supports_seller_delivery: Optional[bool] = None


class SellerApprovalRequest(BaseModel):
    reason: Optional[str] = None
    commission_rate: Optional[Decimal] = Field(default=None, ge=0, le=100)


class SellerStaffCreateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=30)
    password: str = Field(min_length=8, max_length=128)
    staff_role: str = Field(default="manager")


class SellerStaffUpdateRequest(BaseModel):
    staff_role: Optional[str] = None
    is_active: Optional[bool] = None


class SellerStaffOut(BaseModel):
    id: int
    seller_id: int
    user_id: int
    full_name: str
    email: str
    phone: Optional[str] = None
    staff_role: str
    is_active: bool
    created_at: datetime


def _unique_store_slug(db: Session, name: str, exclude_id: Optional[int] = None) -> str:
    base = slugify(name) or "store"
    candidate = base
    suffix = 1
    while True:
        stmt = select(Store.id).where(Store.slug == candidate)
        if exclude_id is not None:
            stmt = stmt.where(Store.id != exclude_id)
        if not db.scalar(stmt):
            return candidate
        suffix += 1
        candidate = f"{base}-{suffix}"


def _load_seller(db: Session, seller_id: int) -> Optional[Seller]:
    return db.scalar(
        select(Seller)
        .options(joinedload(Seller.store), joinedload(Seller.documents))
        .where(Seller.id == seller_id)
        .execution_options(populate_existing=True)
    )


# ---------------------------------------------------------------------------
# Seller Registration & Application
# ---------------------------------------------------------------------------


@router.post(
    "/api/sellers/register",
    response_model=SellerRegisterResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limiter)],
)
def register_seller(payload: SellerRegisterRequest, db: Session = Depends(get_db)):
    """Register a new seller user account with business application and draft store (pending admin approval)."""
    if payload.delivery_mode_preference not in {"platform", "seller", "hybrid"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid delivery_mode_preference.")

    email = str(payload.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    seller_role = db.scalar(select(Role).where(Role.name == "seller"))
    if not seller_role:
        seller_role = Role(name="seller", description="Marketplace seller")
        db.add(seller_role)
        db.flush()

    user = User(
        role_id=seller_role.id,
        full_name=payload.full_name.strip(),
        email=email,
        phone=payload.phone.strip(),
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=False,
    )
    db.add(user)
    db.flush()
    ensure_user_role(db, user.id, seller_role.id)

    seller = Seller(
        user_id=user.id,
        business_name=payload.business_name.strip(),
        legal_name=payload.legal_name.strip() if payload.legal_name else None,
        business_type=payload.business_type.strip(),
        tax_id=payload.tax_id.strip() if payload.tax_id else None,
        business_email=email,
        business_phone=payload.phone.strip(),
        business_address=payload.business_address.strip(),
        city=payload.city.strip(),
        country=payload.country.strip(),
        status="pending",
        delivery_mode_preference=payload.delivery_mode_preference,
    )
    db.add(seller)
    db.flush()

    store = Store(
        seller_id=seller.id,
        name=payload.store_name.strip(),
        slug=_unique_store_slug(db, payload.store_name),
        description=payload.store_description,
        contact_email=email,
        contact_phone=payload.phone.strip(),
        pickup_address=payload.business_address.strip(),
        pickup_city=payload.city.strip(),
        pickup_country=payload.country.strip(),
        supports_platform_delivery=payload.delivery_mode_preference in {"platform", "hybrid"},
        supports_seller_delivery=payload.delivery_mode_preference in {"seller", "hybrid"},
        is_active=False,  # Activated upon admin approval
    )
    db.add(store)

    log_audit(
        db,
        actor_id=user.id,
        action="seller.registered",
        entity_type="seller",
        entity_id=seller.id,
        details={"business_name": seller.business_name, "store_name": store.name},
    )
    db.commit()

    user_loaded = db.scalar(
        select(User)
        .options(joinedload(User.role), joinedload(User.user_roles).joinedload(UserRole.role))
        .where(User.id == user.id)
    )
    seller_loaded = _load_seller(db, seller.id)
    assert user_loaded is not None and seller_loaded is not None

    settings = get_settings()
    token = create_access_token(subject=user_loaded.id, role=user_loaded.role.name)
    return SellerRegisterResponse(
        auth=TokenResponse(
            access_token=token,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=_serialize_user(user_loaded, db),
        ),
        seller=SellerOut.model_validate(seller_loaded),
    )


@router.post("/api/sellers/apply", response_model=SellerOut, status_code=status.HTTP_201_CREATED)
def apply_as_seller(
    payload: SellerApplyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Allow an existing authenticated user to apply for a seller account."""
    if db.scalar(select(Seller.id).where(Seller.user_id == current_user.id)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Seller application already exists for this account.")

    seller = Seller(
        user_id=current_user.id,
        business_name=payload.business_name.strip(),
        legal_name=payload.legal_name.strip() if payload.legal_name else None,
        business_type=payload.business_type.strip(),
        tax_id=payload.tax_id.strip() if payload.tax_id else None,
        business_email=str(payload.business_email).strip().lower(),
        business_phone=payload.business_phone.strip(),
        business_address=payload.business_address.strip(),
        city=payload.city.strip(),
        country=payload.country.strip(),
        status="pending",
        delivery_mode_preference=payload.delivery_mode_preference,
    )
    db.add(seller)
    db.flush()

    store = Store(
        seller_id=seller.id,
        name=payload.store_name.strip(),
        slug=_unique_store_slug(db, payload.store_name),
        description=payload.store_description,
        contact_email=seller.business_email,
        contact_phone=seller.business_phone,
        pickup_address=seller.business_address,
        pickup_city=seller.city,
        pickup_country=seller.country,
        supports_platform_delivery=payload.delivery_mode_preference in {"platform", "hybrid"},
        supports_seller_delivery=payload.delivery_mode_preference in {"seller", "hybrid"},
        is_active=False,
    )
    db.add(store)

    seller_role = db.scalar(select(Role).where(Role.name == "seller"))
    if seller_role:
        ensure_user_role(db, current_user.id, seller_role.id)

    log_audit(
        db,
        actor_id=current_user.id,
        action="seller.applied",
        entity_type="seller",
        entity_id=seller.id,
        details={"business_name": seller.business_name},
    )
    db.commit()
    loaded = _load_seller(db, seller.id)
    assert loaded is not None
    return SellerOut.model_validate(loaded)


@router.get("/api/sellers/me", response_model=SellerOut)
def get_my_seller_profile(
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Return the authenticated seller's profile, store, and verification documents."""
    _, seller = seller_ctx
    loaded = _load_seller(db, seller.id)
    assert loaded is not None
    return SellerOut.model_validate(loaded)


@router.post("/api/sellers/me/documents", response_model=SellerDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_seller_document(
    document_type: str = Form(min_length=2, max_length=60),
    file: UploadFile = File(...),
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Upload a KYC/business verification document for admin review."""
    user, seller = seller_ctx
    original_name = file.filename or "document.pdf"
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_DOC_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported document type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_DOC_EXTENSIONS))}",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(content) > MAX_DOC_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Document exceeds 5MB limit.")

    settings = get_settings()
    target_dir = BASE_DIR / settings.UPLOAD_DIR / "seller_docs"
    target_dir.mkdir(parents=True, exist_ok=True)
    generated = f"{uuid.uuid4().hex}{ext}"
    (target_dir / generated).write_bytes(content)

    doc = SellerDocument(
        seller_id=seller.id,
        document_type=document_type.strip(),
        file_name=original_name[:255],
        file_url=f"/uploads/seller_docs/{generated}",
        verification_status="pending",
    )
    db.add(doc)
    if seller.status == "pending":
        seller.status = "under_review"

    log_audit(
        db,
        actor_id=user.id,
        action="seller.document.uploaded",
        entity_type="seller_document",
        entity_id=seller.id,
        details={"document_type": document_type, "file_name": original_name},
    )
    db.commit()
    db.refresh(doc)
    return SellerDocumentOut.model_validate(doc)


@router.get("/api/stores/me", response_model=StoreOut)
def get_my_store(
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Return the authenticated seller's store profile."""
    _, seller = seller_ctx
    store = db.scalar(select(Store).where(Store.seller_id == seller.id))
    if not store:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Store not found.")
    return StoreOut.model_validate(store)


@router.put("/api/stores/me", response_model=StoreOut)
def update_my_store(
    payload: StoreUpdateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Update the authenticated seller's store profile and pickup details."""
    user, seller = seller_ctx
    store = db.scalar(select(Store).where(Store.seller_id == seller.id))
    if not store:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Store not found.")

    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"]:
        data["name"] = data["name"].strip()
        store.slug = _unique_store_slug(db, data["name"], exclude_id=store.id)
    for k, v in data.items():
        setattr(store, k, v.strip() if isinstance(v, str) else v)

    log_audit(db, actor_id=user.id, action="store.updated", entity_type="store", entity_id=store.id)
    db.commit()
    db.refresh(store)
    return StoreOut.model_validate(store)


@router.get("/api/stores", response_model=list[StoreOut])
def list_public_stores(db: Session = Depends(get_db)):
    """List active stores belonging to approved sellers."""
    stores = list(
        db.scalars(
            select(Store)
            .join(Seller, Store.seller_id == Seller.id)
            .where(Store.is_active.is_(True), Seller.status == "approved")
            .order_by(Store.name.asc())
        ).all()
    )
    return [StoreOut.model_validate(s) for s in stores]


@router.get("/api/stores/{slug}", response_model=StoreOut)
def get_public_store(slug: str, db: Session = Depends(get_db)):
    """Retrieve public store profile by slug."""
    store = db.scalar(
        select(Store)
        .join(Seller, Store.seller_id == Seller.id)
        .where(Store.slug == slug, Store.is_active.is_(True), Seller.status == "approved")
    )
    if not store:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Store not found.")
    return StoreOut.model_validate(store)


# ---------------------------------------------------------------------------
# Seller Staff Management
# ---------------------------------------------------------------------------


@router.get("/api/sellers/me/staff", response_model=list[SellerStaffOut])
def list_my_staff(
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """List staff members belonging to the authenticated seller."""
    _, seller = seller_ctx
    rows = list(
        db.scalars(
            select(SellerStaff)
            .options(joinedload(SellerStaff.user))
            .where(SellerStaff.seller_id == seller.id)
            .order_by(SellerStaff.created_at.desc())
        ).all()
    )
    return [
        SellerStaffOut(
            id=r.id,
            seller_id=r.seller_id,
            user_id=r.user_id,
            full_name=r.user.full_name,
            email=r.user.email,
            phone=r.user.phone,
            staff_role=r.staff_role,
            is_active=r.is_active,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/api/sellers/me/staff", response_model=SellerStaffOut, status_code=status.HTTP_201_CREATED)
def add_seller_staff(
    payload: SellerStaffCreateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Create a seller_staff user account and assign it to the seller's store."""
    user, seller = seller_ctx
    if seller.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the primary seller owner can manage staff.")
    if payload.staff_role not in {"manager", "catalog", "fulfillment", "finance"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid staff_role.")

    email = str(payload.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A user with this email already exists.")

    staff_role_rec = db.scalar(select(Role).where(Role.name == "seller_staff"))
    if not staff_role_rec:
        staff_role_rec = Role(name="seller_staff", description="Seller staff member")
        db.add(staff_role_rec)
        db.flush()

    staff_user = User(
        role_id=staff_role_rec.id,
        full_name=payload.full_name.strip(),
        email=email,
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=True,
    )
    db.add(staff_user)
    db.flush()
    ensure_user_role(db, staff_user.id, staff_role_rec.id, assigned_by=user.id)

    link = SellerStaff(
        seller_id=seller.id,
        user_id=staff_user.id,
        staff_role=payload.staff_role,
        is_active=True,
    )
    db.add(link)
    log_audit(
        db,
        actor_id=user.id,
        action="seller.staff.added",
        entity_type="seller_staff",
        entity_id=staff_user.id,
        details={"seller_id": seller.id, "staff_role": payload.staff_role},
    )
    db.commit()
    db.refresh(link)
    return SellerStaffOut(
        id=link.id,
        seller_id=link.seller_id,
        user_id=staff_user.id,
        full_name=staff_user.full_name,
        email=staff_user.email,
        phone=staff_user.phone,
        staff_role=link.staff_role,
        is_active=link.is_active,
        created_at=link.created_at,
    )


@router.patch("/api/sellers/me/staff/{staff_id}", response_model=SellerStaffOut)
def update_seller_staff(
    staff_id: int,
    payload: SellerStaffUpdateRequest,
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """Update a seller staff member's role or active status (strictly owned by this seller)."""
    user, seller = seller_ctx
    if seller.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the primary seller owner can manage staff.")
    link = db.scalar(
        select(SellerStaff)
        .options(joinedload(SellerStaff.user))
        .where(SellerStaff.id == staff_id, SellerStaff.seller_id == seller.id)
    )
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found.")

    if payload.staff_role is not None:
        if payload.staff_role not in {"manager", "catalog", "fulfillment", "finance"}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid staff_role.")
        link.staff_role = payload.staff_role
    if payload.is_active is not None:
        link.is_active = payload.is_active
        link.user.is_active = payload.is_active

    db.commit()
    db.refresh(link)
    return SellerStaffOut(
        id=link.id,
        seller_id=link.seller_id,
        user_id=link.user_id,
        full_name=link.user.full_name,
        email=link.user.email,
        phone=link.user.phone,
        staff_role=link.staff_role,
        is_active=link.is_active,
        created_at=link.created_at,
    )


# ---------------------------------------------------------------------------
# Admin Seller Verification, Approval, Rejection & Suspension
# ---------------------------------------------------------------------------


@router.get("/api/admin/sellers", response_model=list[SellerOut])
def admin_list_sellers(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = None,
    _: User = Depends(require_permissions("sellers:read_all")),
    db: Session = Depends(get_db),
):
    """List all seller applications and active/suspended sellers."""
    stmt = (
        select(Seller)
        .options(joinedload(Seller.store), joinedload(Seller.documents))
        .order_by(Seller.created_at.desc(), Seller.id.desc())
    )
    if status_filter:
        stmt = stmt.where(Seller.status == status_filter)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(Seller.business_name.ilike(term) | Seller.business_email.ilike(term))
    sellers = list(db.scalars(stmt).unique().all())
    return [SellerOut.model_validate(s) for s in sellers]


@router.post("/api/admin/sellers/{seller_id}/approve", response_model=SellerOut)
def admin_approve_seller(
    seller_id: int,
    payload: Optional[SellerApprovalRequest] = None,
    current_user: User = Depends(require_permissions("sellers:approve")),
    db: Session = Depends(get_db),
):
    """Approve a seller application and activate their store."""
    seller = _load_seller(db, seller_id)
    if not seller:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller not found.")

    seller.status = "approved"
    seller.rejection_reason = None
    seller.verified_at = datetime.now(timezone.utc)
    seller.verified_by = current_user.id
    if payload and payload.commission_rate is not None:
        seller.commission_rate = payload.commission_rate
    if seller.store:
        seller.store.is_active = True

    seller_role = db.scalar(select(Role).where(Role.name == "seller"))
    if seller_role:
        ensure_user_role(db, seller.user_id, seller_role.id, assigned_by=current_user.id)

    create_notification(
        db,
        user_id=seller.user_id,
        title="Seller Application Approved",
        message=f"Congratulations! Your business '{seller.business_name}' has been approved. You can now publish products and accept COD orders.",
        notification_type="success",
        link_url="/seller/dashboard.html",
    )
    log_audit(
        db,
        actor_id=current_user.id,
        action="seller.approved",
        entity_type="seller",
        entity_id=seller.id,
        details={"business_name": seller.business_name},
    )
    db.commit()
    return SellerOut.model_validate(_load_seller(db, seller.id))


@router.post("/api/admin/sellers/{seller_id}/reject", response_model=SellerOut)
def admin_reject_seller(
    seller_id: int,
    payload: SellerApprovalRequest,
    current_user: User = Depends(require_permissions("sellers:approve")),
    db: Session = Depends(get_db),
):
    """Reject a seller application with a reason."""
    seller = _load_seller(db, seller_id)
    if not seller:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller not found.")

    seller.status = "rejected"
    seller.rejection_reason = (payload.reason or "Application did not meet marketplace verification requirements.").strip()
    if seller.store:
        seller.store.is_active = False

    create_notification(
        db,
        user_id=seller.user_id,
        title="Seller Application Rejected",
        message=f"Your seller application for '{seller.business_name}' was rejected: {seller.rejection_reason}",
        notification_type="warning",
    )
    log_audit(
        db,
        actor_id=current_user.id,
        action="seller.rejected",
        entity_type="seller",
        entity_id=seller.id,
        details={"reason": seller.rejection_reason},
    )
    db.commit()
    return SellerOut.model_validate(_load_seller(db, seller.id))


@router.post("/api/admin/sellers/{seller_id}/suspend", response_model=SellerOut)
def admin_suspend_seller(
    seller_id: int,
    payload: SellerApprovalRequest,
    current_user: User = Depends(require_permissions("sellers:approve")),
    db: Session = Depends(get_db),
):
    """Suspend an active seller and deactivate their storefront visibility."""
    seller = _load_seller(db, seller_id)
    if not seller:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller not found.")

    seller.status = "suspended"
    seller.rejection_reason = (payload.reason or "Suspended by marketplace administrator.").strip()
    if seller.store:
        seller.store.is_active = False

    create_notification(
        db,
        user_id=seller.user_id,
        title="Seller Account Suspended",
        message=f"Your seller account '{seller.business_name}' has been suspended: {seller.rejection_reason}",
        notification_type="error",
    )
    log_audit(
        db,
        actor_id=current_user.id,
        action="seller.suspended",
        entity_type="seller",
        entity_id=seller.id,
        details={"reason": seller.rejection_reason},
    )
    db.commit()
    return SellerOut.model_validate(_load_seller(db, seller.id))
