from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError, ConflictError, PermissionDeniedError
from app.core.security import create_access_token, dummy_verify, hash_password, verify_password
from app.models.enums import Role
from app.models.user import User
from app.schemas.user import UserCreate

# Advisory lock key that serialises user creation, so two simultaneous
# "first user" registrations cannot both become OWNER.
USER_CREATION_LOCK = 7_310_001


def lock_user_changes(db: Session) -> None:
    db.execute(select(func.pg_advisory_xact_lock(USER_CREATION_LOCK)))


def needs_setup(db: Session) -> bool:
    return db.scalar(select(User.id).limit(1)) is None


def register_user(db: Session, data: UserCreate, current_user: User | None) -> User:
    """First user ever becomes OWNER (no login needed). After that, only an OWNER may create users."""
    lock_user_changes(db)

    if needs_setup(db):
        role = Role.OWNER
    else:
        if current_user is None:
            raise AuthenticationError("Only an owner can create users. Please log in.")
        if current_user.role != Role.OWNER:
            raise PermissionDeniedError("Only an owner can create users.")
        role = data.role or Role.SALES_STAFF

    email = data.email.lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise ConflictError("A user with this email already exists.", code="email_taken")

    user = User(
        name=data.name,
        email=email,
        password_hash=hash_password(data.password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> tuple[User, str, int]:
    """Return (user, token, expires_in_seconds) or raise AuthenticationError."""
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        dummy_verify(password)
        raise AuthenticationError("Invalid email or password.")
    if not verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid email or password.")
    if not user.is_active:
        raise AuthenticationError("This account has been deactivated.", code="account_inactive")
    token, expires_in = create_access_token(user_id=user.id, role=user.role.value)
    return user, token, expires_in
