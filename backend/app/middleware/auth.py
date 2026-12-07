"""Authentication, permission-based RBAC guards, seller ownership resolver, and sliding-window rate limiting."""

from collections import defaultdict, deque
from threading import Lock
import time
from typing import Callable, Optional

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Seller, SellerStaff, User, UserRole
from app.services.rbac_service import get_user_permissions, get_user_role_names
from app.utils.security import InvalidTokenError, decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)

BUYER_ROLES = {"buyer", "customer"}
ADMIN_ROLES = {"admin", "super_admin"}
SELLER_ROLES = {"seller", "seller_staff"}


class RateLimiter:
    """In-memory sliding-window rate limiter keyed by client IP and route scope."""

    def __init__(self, max_requests: int = 20, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def reset(self) -> None:
        """Clear recorded hits (useful in test suites)."""
        with self._lock:
            self._hits.clear()

    def __call__(self, request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        key = f"{request.url.path}:{client_ip}"
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again shortly.",
                )
            bucket.append(now)


auth_rate_limiter = RateLimiter(max_requests=25, window_seconds=60)
checkout_rate_limiter = RateLimiter(max_requests=15, window_seconds=60)


def _load_user_from_token(token: str, db: Session) -> User:
    try:
        payload = decode_access_token(token)
        sub = payload.get("sub")
        user_id = int(sub) if sub is not None else None
    except (InvalidTokenError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # The token identifies the account only; reload roles from the database so changed permissions take effect immediately.
    user = db.scalar(
        select(User)
        .options(
            joinedload(User.role),
            joinedload(User.user_roles).joinedload(UserRole.role),
        )
        .where(User.id == user_id)
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is deactivated. Please contact support.",
        )
    return user


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Require a valid Bearer JWT and return the active User with roles loaded."""
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _load_user_from_token(credentials.credentials, db)


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Return the authenticated User if a Bearer token is supplied, else None."""
    if not credentials or credentials.scheme.lower() != "bearer":
        return None
    return _load_user_from_token(credentials.credentials, db)


def require_roles(*allowed_roles: str) -> Callable[..., User]:
    """Dependency factory requiring the authenticated user to hold at least one of allowed_roles."""
    allowed_set = set(allowed_roles)

    def _dependency(current_user: User = Depends(get_current_user)) -> User:
        user_roles = get_user_role_names(current_user)
        # super_admin is the only role that bypasses a role-list check; other roles do not inherit one another.
        if "super_admin" in user_roles:
            return current_user
        if not user_roles.intersection(allowed_set):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have the required role for this operation.",
            )
        return current_user

    return _dependency


def require_permissions(*required_perms: str) -> Callable[..., User]:
    """Dependency factory enforcing granular backend RBAC permissions."""
    needed = set(required_perms)

    def _dependency(
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        user_perms = get_user_permissions(db, current_user)
        if not needed.issubset(user_perms):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this operation.",
            )
        return current_user

    return _dependency


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Restrict access to platform administrators ('admin' or 'super_admin')."""
    if not get_user_role_names(current_user).intersection(ADMIN_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges are required.",
        )
    return current_user


def require_customer(current_user: User = Depends(get_current_user)) -> User:
    """Restrict buyer shopping and order operations strictly to buyer/customer accounts."""
    role_names = get_user_role_names(current_user)
    if not role_names.intersection(BUYER_ROLES) or role_names.intersection(ADMIN_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Buyer access is required for this operation.",
        )
    return current_user


def get_customer_or_guest(
    current_user: Optional[User] = Depends(get_optional_user),
) -> Optional[User]:
    """Allow guest carts while preventing admins/staff from using buyer shopping cart APIs."""
    if current_user:
        role_names = get_user_role_names(current_user)
        if not role_names.intersection(BUYER_ROLES) or role_names.intersection(ADMIN_ROLES):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Buyer access is required for this operation.",
            )
    return current_user


def resolve_active_seller_for_user(
    db: Session,
    user: User,
    *,
    require_approved: bool = False,
) -> Seller:
    """Resolve the Seller account owned by a seller user or delegated to a seller_staff user."""
    seller = db.scalar(
        select(Seller)
        .options(joinedload(Seller.store))
        .where(Seller.user_id == user.id)
    )
    if not seller:
        staff = db.scalar(
            select(SellerStaff)
            .options(joinedload(SellerStaff.seller).joinedload(Seller.store))
            .where(SellerStaff.user_id == user.id, SellerStaff.is_active.is_(True))
        )
        if staff:
            seller = staff.seller

    if not seller:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active seller account associated with this user.",
        )
    if require_approved and seller.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Seller account must be approved to perform this action (current status: {seller.status}).",
        )
    return seller


def require_seller(
    current_user: User = Depends(require_roles("seller", "seller_staff")),
    db: Session = Depends(get_db),
) -> tuple[User, Seller]:
    """Return (user, seller) for any seller or active seller_staff account."""
    seller = resolve_active_seller_for_user(db, current_user, require_approved=False)
    return current_user, seller


def require_approved_seller(
    current_user: User = Depends(require_roles("seller", "seller_staff")),
    db: Session = Depends(get_db),
) -> tuple[User, Seller]:
    """Return (user, seller) only if the seller account is approved."""
    seller = resolve_active_seller_for_user(db, current_user, require_approved=True)
    return current_user, seller


def get_cart_session_id(x_session_id: Optional[str] = Header(default=None)) -> Optional[str]:
    """Read optional anonymous guest cart session identifier from header."""
    if x_session_id:
        cleaned = x_session_id.strip()
        return cleaned[:120] if cleaned else None
    return None
