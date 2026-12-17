"""Admin only: GET /users, POST /users, PATCH /users/{id}  (api.md)."""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..errors import ApiError
from ..models import User
from ..security import hash_password, require
from ..timeutil import iso

router = APIRouter()
Role = Literal["clinic_staff", "kb_reviewer", "admin"]


def admin_user_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role,
            "is_active": u.is_active, "created_at": iso(u.created_at)}


class NewUser(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = Field(min_length=1, max_length=80)
    role: Role
    password: str = Field(min_length=6)


class UserPatch(BaseModel):
    role: Role | None = None
    is_active: bool | None = None


@router.get("/users")
def list_users(_: User = Depends(require("admin")), db: Session = Depends(get_db)):
    return {"items": [admin_user_out(u) for u in db.query(User).order_by(User.created_at, User.username)]}


@router.post("/users", status_code=201)
def create_user(body: NewUser, me: User = Depends(require("admin")), db: Session = Depends(get_db)):
    username = body.username.strip().lower()
    if db.query(User).filter_by(username=username).first():
        raise ApiError(409, "USERNAME_TAKEN", "That username is already in use.")
    u = User(id=str(uuid.uuid4()), username=username, display_name=body.display_name.strip(), role=body.role,
             password_hash=hash_password(body.password))
    db.add(u)
    audit.write(db, me, "user.create", username)
    db.commit()
    return admin_user_out(u)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserPatch, me: User = Depends(require("admin")), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise ApiError(404, "NOT_FOUND", "No such user.")
    if u.id == me.id:
        raise ApiError(400, "SELF_CHANGE", "You can't change your own role or deactivate yourself.")
    if body.role is None and body.is_active is None:
        raise ApiError(400, "VALIDATION_ERROR", "Send a role or is_active to change.")
    if body.role is not None and body.role != u.role:
        u.role = body.role
        audit.write(db, me, "user.role_change", f"{u.username} -> {body.role}")
    if body.is_active is not None and body.is_active != u.is_active:
        u.is_active = body.is_active
        audit.write(db, me, "user.activate" if body.is_active else "user.deactivate", u.username)
    db.commit()
    return admin_user_out(u)
