"""Validated authentication and user-management payloads."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _password_size(value: str) -> str:
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 UTF-8 bytes.")
    return value


def validate_strong_password(value: str) -> str:
    _password_size(value)
    if len(value) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    if any(character.isspace() for character in value):
        raise ValueError("Password cannot contain whitespace.")
    if not any(character.isupper() for character in value):
        raise ValueError("Password must include an uppercase letter.")
    if not any(character.islower() for character in value):
        raise ValueError("Password must include a lowercase letter.")
    if not any(character.isdigit() for character in value):
        raise ValueError("Password must include a number.")
    if not any(not character.isalnum() for character in value):
        raise ValueError("Password must include a symbol.")
    if value.lower() in {"password123!", "qwerty123456!", "welcome123456!"}:
        raise ValueError("Choose a less common password.")
    return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)

    @field_validator("password")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return _password_size(value)


class RegisterRequest(BaseModel):
    organisation_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=12)

    @field_validator("organisation_name")
    @classmethod
    def organisation_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Organisation name cannot be blank.")
        return value

    @field_validator("password")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return validate_strong_password(value)


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=40, max_length=8192)
    organisation_name: str | None = Field(default=None, min_length=2, max_length=200)

    @field_validator("organisation_name")
    @classmethod
    def organisation_name_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Organisation name cannot be blank.")
        return value


class ChangePasswordRequest(BaseModel):
    current: str = Field(min_length=1)
    new: str = Field(min_length=12)

    @field_validator("current")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return _password_size(value)

    @field_validator("new")
    @classmethod
    def strong_new_password(cls, value: str) -> str:
        return validate_strong_password(value)


class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12)
    role: Literal["admin", "manager", "operator", "viewer"]
    site_ids: list[UUID] = Field(default_factory=list)

    @field_validator("password")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return validate_strong_password(value)


class PatchUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["admin", "manager", "operator", "viewer"] | None = None
    active: bool | None = None
    site_ids: list[UUID] | None = None


class PublicUser(BaseModel):
    id: UUID
    email: EmailStr
    role: str
    active: bool
    sites: list[dict[str, str]]
