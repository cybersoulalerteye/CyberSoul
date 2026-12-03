"""Health use case coordinating the repository liveness check."""

from sqlalchemy.exc import SQLAlchemyError

from ..errors import ApiError
from ..repositories.health import HealthRepository


class HealthService:
    def __init__(self, repository: HealthRepository | None = None) -> None:
        self.repository = repository or HealthRepository()

    def check(self) -> None:
        try:
            self.repository.check_database()
        except SQLAlchemyError as error:
            raise ApiError(
                "database_unavailable", "Database is unavailable.", 503
            ) from error
