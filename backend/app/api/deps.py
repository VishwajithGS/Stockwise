from collections.abc import Callable

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core import business

from app.core.db import get_db
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.security import decode_access_token
from app.models.enums import Role
from app.models.user import User

async def load_business(db: Session = Depends(get_db)) -> business.BusinessContext:
    """Router dependency: load the business context (mode, currency, time zone,
    calendar) for this request. Async on purpose: a context variable set here is
    seen by the endpoint, which a threadpool (sync) dependency could not do."""
    from app.services import business_service  # imported late: services import deps' models

    ctx = await run_in_threadpool(business_service.load, db)
    business.set_context(ctx)
    return ctx


bearer_scheme = HTTPBearer(auto_error=False, description="Paste the access_token from /api/auth/login")


def _user_from_token(db: Session, token: str) -> User:
    payload = decode_access_token(token)
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("Invalid authentication token.") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Your account is not active. Please log in again.")
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise AuthenticationError("Not authenticated.")
    return _user_from_token(db, credentials.credentials)


def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """None when no token is sent; still rejects a token that is sent but invalid."""
    if credentials is None:
        return None
    return _user_from_token(db, credentials.credentials)


def require_roles(*roles: Role) -> Callable[..., User]:
    allowed = set(roles)

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise PermissionDeniedError(
                "You do not have permission to do this.",
                details={"required_roles": sorted(r.value for r in allowed)},
            )
        return user

    return dependency


# Common role groups
MANAGERS = (Role.OWNER, Role.INVENTORY_MANAGER)
require_owner = require_roles(Role.OWNER)
require_manager = require_roles(*MANAGERS)
