"""Passwords, login sessions and role checks (SDS 4.5).

In a route:
    user: User = Depends(require("clinic_staff"))            only clinic staff
    user: User = Depends(require("kb_reviewer", "clinic_staff"))
    user: User = Depends(current_user)                        anyone logged in

A wrong role gets 403 before the route runs, so no data is read (SDS 4.5).
"""
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .errors import ApiError
from .models import User, UserSession
from .timeutil import as_utc, now

ROLES = ("clinic_staff", "kb_reviewer", "admin")
_hasher = PasswordHasher()


def hash_password(pw: str) -> str:
    return _hasher.hash(pw)


def check_password(pw: str, stored: str) -> bool:
    try:
        return _hasher.verify(stored, pw)
    except (VerificationError, InvalidHashError):
        return False


def start_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(UserSession(id=token, user_id=user.id))
    return token


def end_session(db: Session, token: str | None) -> None:
    s = db.get(UserSession, token) if token else None
    if s and not s.ended_at:
        s.ended_at = now()


def set_cookie(response, token: str) -> None:
    # HttpOnly: page scripts can't read it. SameSite=Lax: fine because localhost:3000 and :8000 are the same site.
    # No Secure flag on localhost (api.md backend checklist).
    response.set_cookie(config.SESSION_COOKIE, token, httponly=True, samesite="lax", path="/",
                        max_age=config.SESSION_TIMEOUT_MINUTES * 60)


def clear_cookie(response) -> None:
    response.delete_cookie(config.SESSION_COOKIE, path="/")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(config.SESSION_COOKIE)
    s = db.get(UserSession, token) if token else None
    if not s or s.ended_at:
        raise ApiError(401, "NOT_LOGGED_IN", "Please sign in.")
    t = now()
    if as_utc(s.last_activity_at) + timedelta(minutes=config.SESSION_TIMEOUT_MINUTES) < t:
        s.ended_at = t
        db.commit()
        raise ApiError(401, "SESSION_EXPIRED", "You were signed out after a period without activity. Please sign in again.")
    user = db.get(User, s.user_id)
    if not user or not user.is_active:
        s.ended_at = t
        db.commit()
        raise ApiError(401, "INACTIVE", "This account has been deactivated.")
    s.last_activity_at = t
    db.commit()
    return user


def require(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise ApiError(403, "FORBIDDEN", "Your role can't do this.")
        return user
    return dep


def user_out(u: User) -> dict:
    """The User shape in api.md."""
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role}
