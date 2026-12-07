"""Authentication, user profile, and customer address routes."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.middleware.auth import (
    auth_rate_limiter,
    get_cart_session_id,
    get_current_user,
)
from app.models import Address, Role, User, UserRole, Wishlist
from app.services.rbac_service import ensure_user_role, get_user_permissions, get_user_role_names
from app.schemas.auth import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
    ChangePasswordRequest,
    TokenResponse,
    UserLoginRequest,
    UserProfileUpdateRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.schemas.common import MessageResponse
from app.services.cart_service import get_or_create_cart
from app.utils.security import create_access_token, hash_password, verify_password

router = APIRouter(tags=["Authentication & Profile"])


def _serialize_user(user: User, db: Optional[Session] = None) -> UserResponse:
    role_names = sorted(get_user_role_names(user))
    perms = sorted(get_user_permissions(db, user)) if db is not None else []
    return UserResponse(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        phone=user.phone,
        role=user.role.name if user.role else "customer",
        roles=role_names or [user.role.name if user.role else "customer"],
        permissions=perms,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
    )


@router.post(
    "/api/auth/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limiter)],
)
def register_customer(
    payload: UserRegisterRequest,
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Register a new customer account and issue a JWT access token."""
    normalized_email = str(payload.email).strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    customer_role = db.scalar(select(Role).where(Role.name == "customer"))
    if not customer_role:
        customer_role = Role(name="customer", description="Standard storefront shopper")
        db.add(customer_role)
        db.flush()

    user = User(
        role_id=customer_role.id,
        full_name=payload.full_name.strip(),
        email=normalized_email,
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=False,
    )
    db.add(user)
    db.flush()
    ensure_user_role(db, user.id, customer_role.id)

    db.add(Wishlist(user_id=user.id))
    get_or_create_cart(db, user=user, session_id=session_id)
    db.commit()

    user_loaded = db.scalar(
        select(User)
        .options(
            joinedload(User.role),
            joinedload(User.user_roles).joinedload(UserRole.role),
        )
        .where(User.id == user.id)
    )
    assert user_loaded is not None

    settings = get_settings()
    token = create_access_token(subject=user_loaded.id, role=user_loaded.role.name)
    return TokenResponse(
        access_token=token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=_serialize_user(user_loaded, db),
    )


@router.post(
    "/api/auth/login",
    response_model=TokenResponse,
    dependencies=[Depends(auth_rate_limiter)],
)
def login_user(
    payload: UserLoginRequest,
    session_id: Optional[str] = Depends(get_cart_session_id),
    db: Session = Depends(get_db),
):
    """Authenticate customer or admin user and return a JWT access token."""
    normalized_email = str(payload.email).strip().lower()
    user = db.scalar(
        select(User)
        .options(
            joinedload(User.role),
            joinedload(User.user_roles).joinedload(UserRole.role),
        )
        .where(User.email == normalized_email)
    )
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is deactivated. Please contact support.",
        )

    if session_id and (user.role and user.role.name in {"customer", "buyer"}):
        get_or_create_cart(db, user=user, session_id=session_id)
        db.commit()

    settings = get_settings()
    token = create_access_token(subject=user.id, role=user.role.name)
    return TokenResponse(
        access_token=token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=_serialize_user(user, db),
    )


@router.post("/api/auth/logout", response_model=MessageResponse)
def logout_user():
    """Acknowledge client-side logout (stateless JWT)."""
    return MessageResponse(message="Logged out successfully.")


@router.get("/api/auth/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return the authenticated user's profile, roles, and permissions."""
    return _serialize_user(current_user, db)


@router.put("/api/auth/me", response_model=UserResponse)
def update_me(
    payload: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update authenticated user's profile fields."""
    if payload.full_name is not None:
        current_user.full_name = payload.full_name.strip()
    if payload.phone is not None:
        current_user.phone = payload.phone.strip() or None
    db.commit()
    db.refresh(current_user)
    return _serialize_user(current_user, db)


@router.post("/api/auth/change-password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change authenticated user's password after verifying current password."""
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    current_user.password_hash = hash_password(payload.new_password)
    db.commit()
    return MessageResponse(message="Password updated successfully.")


@router.get("/api/addresses", response_model=list[AddressResponse])
def list_addresses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List saved shipping addresses for the authenticated customer."""
    stmt = (
        select(Address)
        .where(Address.user_id == current_user.id)
        .order_by(Address.is_default.desc(), Address.created_at.desc())
    )
    return list(db.scalars(stmt).all())


@router.post(
    "/api/addresses",
    response_model=AddressResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_address(
    payload: AddressCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new shipping address for the authenticated customer."""
    if payload.is_default:
        db.execute(
            update(Address)
            .where(Address.user_id == current_user.id)
            .values(is_default=False)
        )

    address = Address(
        user_id=current_user.id,
        label=payload.label,
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip(),
        address_line1=payload.address_line1.strip(),
        address_line2=payload.address_line2.strip() if payload.address_line2 else None,
        city=payload.city.strip(),
        state=payload.state.strip() if payload.state else None,
        postal_code=payload.postal_code.strip(),
        country=payload.country.strip(),
        is_default=payload.is_default,
    )
    db.add(address)
    db.commit()
    db.refresh(address)
    return address


@router.put("/api/addresses/{address_id}", response_model=AddressResponse)
def update_address(
    address_id: int,
    payload: AddressUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update a saved shipping address owned by the authenticated customer."""
    address = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == current_user.id)
    )
    if not address:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found.")

    update_data = payload.model_dump(exclude_unset=True)
    if update_data.get("is_default") is True:
        db.execute(
            update(Address)
            .where(Address.user_id == current_user.id, Address.id != address_id)
            .values(is_default=False)
        )

    for key, value in update_data.items():
        setattr(address, key, value.strip() if isinstance(value, str) else value)

    db.commit()
    db.refresh(address)
    return address


@router.delete("/api/addresses/{address_id}", response_model=MessageResponse)
def delete_address(
    address_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a saved shipping address owned by the authenticated customer."""
    address = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == current_user.id)
    )
    if not address:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found.")
    db.delete(address)
    db.commit()
    return MessageResponse(message="Address deleted successfully.")
