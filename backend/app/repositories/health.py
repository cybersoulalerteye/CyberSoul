"""Database liveness query; repositories contain SQL access only."""

from sqlalchemy import text

from ..extensions import db


class HealthRepository:
    def check_database(self) -> None:
        db.session.execute(text("SELECT 1"))
