"""Reusable service transaction pattern, independent of Flask request state."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session


class BaseService:
    def __init__(self, session: Session) -> None:
        self.session = session

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.session.begin():
            yield
