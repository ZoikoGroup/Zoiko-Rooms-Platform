from datetime import datetime

from app.schemas.common import CamelModel


class UserLoginRequest(CamelModel):
    email: str
    password: str
    # "Remember me for 30 days" -- off unless the sign-in page asks for it.
    remember: bool = False


class UserRegisterRequest(CamelModel):
    email: str
    password: str
    full_name: str
    phone: str = ""


class UserRegisterResponse(CamelModel):
    message: str
    user_id: int | None = None


class UserRead(CamelModel):
    id: int
    email: str
    full_name: str
    phone: str
    party_id: int | None
    email_verified: bool
    is_active: bool
    created_at: datetime
    has_avatar: bool = False
    avatar_updated_at: datetime | None = None
    # False for an account made through Google sign-in until the person sets a password.
    has_password: bool = True


class UserPasswordChangeRequest(CamelModel):
    current_password: str
    new_password: str


class UserProfileUpdateRequest(CamelModel):
    full_name: str
    phone: str = ""


class ForgotPasswordRequest(CamelModel):
    email: str


class ForgotPasswordResponse(CamelModel):
    message: str


class ResetPasswordRequest(CamelModel):
    token: str
    new_password: str
