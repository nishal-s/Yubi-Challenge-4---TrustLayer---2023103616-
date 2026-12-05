"""Authentication routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token, get_current_user, verify_password
from app.database.session import get_db
from app.models.models import User
from app.schemas.auth import LoginRequest, TokenResponse, UserProfile
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate user credentials and return a signed JWT access token."""
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    role_name = user.role.name if user.role else "viewer"
    token = create_access_token(user_id=user.id, email=user.email, role=role_name)
    record_audit_event(
        db=db,
        action="USER_LOGIN",
        resource_type="user",
        resource_id=user.id,
        details={"email": user.email, "role": role_name},
        actor_id=user.id,
        actor_email=user.email,
        actor_role=role_name,
    )
    db.commit()

    settings = get_settings()
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=UserProfile(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=role_name,
            is_active=user.is_active,
        ),
    )


@router.get("/me", response_model=UserProfile)
def get_me(current_user: User = Depends(get_current_user)):
    """Return authenticated user profile."""
    return UserProfile(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role.name if current_user.role else "viewer",
        is_active=current_user.is_active,
    )
