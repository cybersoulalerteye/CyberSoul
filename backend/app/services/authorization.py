"""Service-layer role and site access decisions."""

from uuid import UUID

from ..errors import ApiError
from ..models import User
from ..repositories.auth import SiteRepository, UserRepository


class AuthorizationService:
    def __init__(self, users: UserRepository, sites: SiteRepository) -> None:
        self.users = users
        self.sites = sites

    def require_role(self, user: User | None, roles: set[str]) -> User:
        if user is None:
            raise ApiError("unauthenticated", "Authentication is required.", 401)
        if user.role not in roles:
            raise ApiError("forbidden", "You do not have permission to access this resource.", 403)
        return user

    def allowed_site_ids(self, user: User) -> set[UUID]:
        if user.role in {"admin", "manager"}:
            return {site.id for site in self.sites.in_org(user.org_id)}
        return self.users.assigned_site_ids(user.id)

    def require_site(self, user: User | None, site_id: UUID) -> set[UUID]:
        if user is None:
            raise ApiError("unauthenticated", "Authentication is required.", 401)
        allowed = self.allowed_site_ids(user)
        if site_id not in allowed:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
        return allowed
