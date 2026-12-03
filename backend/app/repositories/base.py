"""Reusable SQLAlchemy repository pattern; keep business rules in services."""

from typing import Any, Generic, TypeVar

from sqlalchemy.orm import DeclarativeBase, Session

ModelT = TypeVar("ModelT", bound=DeclarativeBase)


class BaseRepository(Generic[ModelT]):
    """Small data-access base class with no Flask or business-logic imports."""

    def __init__(self, session: Session, model: type[ModelT]) -> None:
        self.session = session
        self.model = model

    def get(self, identifier: Any) -> ModelT | None:
        return self.session.get(self.model, identifier)
