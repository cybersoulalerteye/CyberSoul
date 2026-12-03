"""Pydantic request-body parsing helpers for HTTP routes."""

from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..errors import ApiError

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def validate_request(schema: type[SchemaT], payload: Any) -> SchemaT:
    """Validate untrusted request data and raise a safe 400 API error."""
    try:
        return schema.model_validate(payload)
    except ValidationError as error:
        fields = [
            {
                "field": ".".join(str(part) for part in item["loc"]),
                "code": item["type"],
                "message": item["msg"],
            }
            for item in error.errors(include_url=False)
        ]
        raise ApiError(
            "validation_error",
            "Request validation failed.",
            400,
            {"fields": fields},
        ) from error
