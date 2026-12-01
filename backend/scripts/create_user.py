"""Creates (or updates the password of) a login user. Reusable beyond the
first seed user - every teammate who needs to log into the UI gets one.

Run with: python -m scripts.create_user --email you@dynatechconsultancy.com --name "Your Name" --role admin
Prompts for the password interactively so it's never left in shell history.
"""
from __future__ import annotations

import argparse
import getpass

from app.auth import hash_password
from app.db.models import User
from app.db.session import get_session


def create_or_update_user(email: str, name: str, password: str, role: str = "user") -> None:
    email = email.strip().lower()
    with get_session() as session:
        user = session.query(User).filter_by(email=email).one_or_none()
        if user is None:
            user = User(email=email, name=name, role=role)
            session.add(user)
        else:
            user.name = name
            user.role = role
        user.password_hash = hash_password(password)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create or update a login user.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", default="user", choices=["user", "marketing_head", "admin"])
    parser.add_argument(
        "--password",
        default=None,
        help="Omit to be prompted interactively (recommended - keeps it out of shell history).",
    )
    args = parser.parse_args()

    password = args.password or getpass.getpass("Password: ")
    create_or_update_user(args.email, args.name, password, args.role)
    print(f"User {args.email} is ready.")
