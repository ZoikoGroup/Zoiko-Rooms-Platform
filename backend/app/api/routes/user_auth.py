from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import USER_COOKIE_NAME, get_current_user
from app.core.config import settings
from app.core.mailer import send_password_reset_email, send_signup_email_confirmation_email, send_welcome_email
from app.core.no_password import require_password
from app.core.password_policy import require_strong
from app.core.rate_limit import login_limiter
from app.core.security import create_access_token, decode_access_token_claims, verify_password
from app.crud import notification as notif_crud
from app.crud.password_reset import create_reset_token, reset_password_with_token
from app.crud.user import (
    authenticate_user,
    create_user,
    get_user_by_email,
    update_user_password,
    update_user_profile,
)
from app.db.session import get_db
from app.models.user_account import UserAccount
from app.schemas.user import (
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    UserLoginRequest,
    UserPasswordChangeRequest,
    UserProfileUpdateRequest,
    UserRead,
    UserRegisterRequest,
    UserRegisterResponse,
)

router = APIRouter(prefix="/api/users", tags=["user-auth"])

# Identical regardless of whether the email matched an account, so this endpoint
# can't be used to enumerate registered users.
GENERIC_FORGOT_PASSWORD_MESSAGE = "If an account exists for that email, a password reset link has been sent."


def session_remembered(token: str | None) -> bool:
    """Whether the current session was signed in with "Remember me"."""
    claims = decode_access_token_claims(token) if token else None
    return bool(claims and claims.get("rem"))


def _set_user_cookie(response: Response, email: str, remember: bool = False) -> None:
    minutes = settings.user_remember_days * 24 * 60 if remember else settings.jwt_expire_minutes
    token = create_access_token(subject=email, token_type="user", expire_minutes=minutes, remember=remember)
    response.set_cookie(
        key=USER_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        # SameSite=None is required for the cookie to be sent on cross-site requests
        # (frontend and backend on different domains) -- but browsers only honor
        # None when Secure is also set, so fall back to Lax for local http dev.
        samesite="none" if settings.cookie_secure else "lax",
        domain=settings.cookie_domain or None,
        max_age=minutes * 60,
        path="/",
    )


def send_email_confirmation(db: Session, user: UserAccount) -> None:
    """Emails the confirm-your-email link (signup, and resend from settings)."""
    from app.crud.user_settings import create_email_confirmation_token

    raw = create_email_confirmation_token(db, user)
    link = f"{settings.email_site_url}/account/confirm-email?token={raw}&signup=1"
    send_signup_email_confirmation_email(
        user.email, link, settings.email_confirm_token_expire_minutes // 60, user.full_name,
    )


@router.post("/register", response_model=UserRegisterResponse, status_code=status.HTTP_201_CREATED)
def register_user(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    """Register a new user account."""
    if get_user_by_email(db, payload.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    # The server decides: the register form can be bypassed, and any password used to be accepted here (BUG-005).
    require_strong(payload.password, email=payload.email, name=payload.full_name)

    try:
        user = create_user(db, payload.email, payload.password, payload.full_name, payload.phone)
        notif_crud.notify_user(
            db, user.id,
            title="Welcome to Zoiko Rooms",
            message="Your account is ready. Verify your identity to start renting or hosting.",
            notification_type="user.registered",
        )
        db.commit()
        send_welcome_email(user.email, user.full_name)
        send_email_confirmation(db, user)
        return UserRegisterResponse(message="Registration successful", user_id=user.id)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.post("/login", response_model=UserRead)
def login_user(payload: UserLoginRequest, response: Response, db: Session = Depends(get_db)):
    """Authenticate user and set cookie."""
    if not login_limiter.allow(f"login:{payload.email.lower()}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many login attempts. Please wait a moment and try again.")
    user = authenticate_user(db, payload.email, payload.password)
    if not user:
        existing = get_user_by_email(db, payload.email)
        if existing is not None and existing.has_password is False:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "This account uses Google sign-in. Choose \"Continue with Google\", or use \"Forgot password\" to set a password.",
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated")

    _set_user_cookie(response, user.email, remember=payload.remember)
    return user


class _StepUpBody(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@router.post("/step-up")
def step_up(
    payload: _StepUpBody, response: Response,
    user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db),
):
    """Confirm the password again to get a fresh session (ZR-EXT-OC-002 SS9.2). Needed before a renter authorizes or
    releases a disclosure; the same attempt limit as signing in applies."""
    if not login_limiter.allow(f"step-up:{user.email.lower()}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait a moment and try again.")
    require_password(user, http_status=status.HTTP_400_BAD_REQUEST)
    if authenticate_user(db, user.email, payload.password) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That password is not correct")
    _set_user_cookie(response, user.email)
    return {"ok": True}


@router.post("/logout")
def logout_user(response: Response):
    """Logout user by deleting cookie."""
    response.delete_cookie(USER_COOKIE_NAME, path="/", domain=settings.cookie_domain)
    return {"ok": True}


@router.get("/me", response_model=UserRead)
def get_current_user_profile(user: UserAccount = Depends(get_current_user)):
    """Get authenticated user's profile."""
    return user


@router.put("/profile")
def update_profile(
    payload: UserProfileUpdateRequest,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update user profile (full_name, phone)."""
    updated_user = update_user_profile(db, user, payload.full_name, payload.phone)
    return updated_user


@router.put("/password")
def change_user_password(
    payload: UserPasswordChangeRequest,
    response: Response,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
    zoiko_user_token: str | None = Cookie(default=None, alias=USER_COOKIE_NAME),
):
    """Change user password. Signs out every other session; this one gets a
    fresh cookie."""
    require_password(user)
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    require_strong(payload.new_password, email=user.email, name=user.full_name)
    from app.crud.user_settings import revoke_sessions

    update_user_password(db, user, payload.new_password)
    revoke_sessions(db, user)
    _set_user_cookie(response, user.email, remember=session_remembered(zoiko_user_token))
    return {"ok": True}


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(payload: ForgotPasswordRequest, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Requests a password reset. Always returns the same response, whether or not
    the email belongs to an account -- never reveals which."""
    user = get_user_by_email(db, payload.email)
    if user and user.is_active:
        raw_token = create_reset_token(db, user)
        reset_link = f"{settings.email_site_url}/account/reset-password?token={raw_token}"
        # Sent after the response: SMTP can be slow, and the reply is identical either way.
        background.add_task(
            send_password_reset_email, user.email, reset_link, settings.password_reset_token_expire_minutes, user.full_name,
        )
    return ForgotPasswordResponse(message=GENERIC_FORGOT_PASSWORD_MESSAGE)


@router.post("/reset-password", response_model=ForgotPasswordResponse)
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Consumes a reset token issued by /forgot-password. Every USER session issued
    before this call succeeds is invalidated -- see get_current_user."""
    require_strong(payload.new_password)
    if not reset_password_with_token(db, payload.token, payload.new_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link is invalid or has expired")
    return ForgotPasswordResponse(message="Your password has been reset. You can now sign in.")
