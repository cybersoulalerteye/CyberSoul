"""Validated authentication and user-management payloads."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _password_size(value: str) -> str:
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 UTF-8 bytes.")
    return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)

    @field_validator("password")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return _password_size(value)


class ChangePasswordRequest(BaseModel):
    current: str = Field(min_length=1)
    new: str = Field(min_length=12)

    @field_validator("current", "new")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return _password_size(value)


class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12)
    role: Literal["admin", "manager", "operator", "viewer"]
    site_ids: list[UUID] = Field(default_factory=list)

    @field_validator("password")
    @classmethod
    def password_limit(cls, value: str) -> str:
        return _password_size(value)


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
