"""Create the first organisation administrator through an interactive prompt."""

import argparse
from getpass import getpass

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db
from app.models import Organisation, User
from app.repositories.auth import AuditRepository
from app.schemas.auth import validate_strong_password
from app.services.auth import AuthService


def create_admin(organisation_name: str, email: str, password: str) -> None:
    try:
        validate_strong_password(password)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    try:
        normalized_email = str(TypeAdapter(EmailStr).validate_python(email)).lower()
    except ValidationError as exc:
        raise ValueError("Enter a valid email address.") from exc

    app = create_app()
    with app.app_context():
        try:
            organisation = Organisation(name=organisation_name.strip())
            db.session.add(organisation)
            db.session.flush()
            user = User(
                org_id=organisation.id,
                email=normalized_email,
                password_hash=AuthService.hash_password(password),
                role="admin",
                is_active=True,
            )
            db.session.add(user)
            db.session.flush()
            AuditRepository(db.session).record(
                action="admin_bootstrapped",
                object_type="user",
                object_id=str(user.id),
                user_id=user.id,
                org_id=organisation.id,
                ip=None,
                details={"role": "admin"},
            )
            db.session.commit()
        except IntegrityError as exc:
            db.session.rollback()
            raise ValueError("That email address is already registered.") from exc
        print(f"Created organisation {organisation.id} and administrator {user.id}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--organisation", required=True, help="Name for the new organisation")
    parser.add_argument("--email", required=True, help="Administrator email address")
    args = parser.parse_args()
    password = getpass("New administrator password (12+ chars, upper/lower, number, symbol): ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        parser.error("Passwords do not match.")
    try:
        create_admin(args.organisation, args.email, password)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
