from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(RequestModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(RequestModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    display_name: str = Field(min_length=1, max_length=100)


class EmailRequest(RequestModel):
    email: EmailStr


class TokenRequest(RequestModel):
    token: str = Field(min_length=32, max_length=256)


class ChallengeRequest(RequestModel):
    challenge: str = Field(min_length=32, max_length=256)
    code: str = Field(pattern=r"^[0-9]{6}$")


class ResetPasswordRequest(RequestModel):
    token: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")


class ChangePasswordRequest(RequestModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
