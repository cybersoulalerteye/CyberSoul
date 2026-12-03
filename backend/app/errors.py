"""Typed application errors and a consistent JSON error response envelope."""

from typing import Any

from flask import Flask, current_app, jsonify
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    """An expected application error that is safe to return to an API client."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def _error_response(
    code: str, message: str, details: dict[str, Any] | None, status_code: int
):
    return jsonify(
        error={"code": code, "message": message, "details": details or {}}
    ), status_code


def register_error_handlers(app: Flask) -> None:
    """Register API handlers without leaking exception internals to clients."""

    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError):
        return _error_response(
            error.code, error.message, error.details, error.status_code
        )

    @app.errorhandler(ValidationError)
    def handle_validation_error(error: ValidationError):
        fields = [
            {
                "field": ".".join(str(part) for part in item["loc"]),
                "code": item["type"],
                "message": item["msg"],
            }
            for item in error.errors(include_url=False)
        ]
        return _error_response(
            "validation_error", "Request validation failed.", {"fields": fields}, 400
        )

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        status_code = error.code or 500
        codes = {
            400: "validation_error",
            401: "unauthenticated",
            403: "forbidden",
            404: "not_found",
            409: "invalid_transition",
            413: "upload_too_large",
            422: "unprocessable",
        }
        return _error_response(
            codes.get(status_code, "http_error"),
            error.description,
            {},
            status_code,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(_error: Exception):
        current_app.logger.exception("Unhandled API exception")
        return _error_response(
            "internal_error", "Something went wrong.", {}, 500
        )
