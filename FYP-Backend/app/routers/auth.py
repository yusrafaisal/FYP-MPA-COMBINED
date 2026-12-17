"""POST /auth/login, POST /auth/logout, GET /me  (api.md)."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import audit, config
from ..db import get_db
from ..errors import ApiError
from ..models import User
from ..security import check_password, clear_cookie, current_user, end_session, set_cookie, start_session, user_out

router = APIRouter()


class LoginBody(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: LoginBody, response: Response, db: Session = Depends(get_db)):
    u = db.query(User).filter_by(username=body.username.strip().lower()).first()
    if not u or not check_password(body.password, u.password_hash):
        raise ApiError(401, "BAD_LOGIN", "That username and password don't match.")
    if not u.is_active:
        raise ApiError(401, "INACTIVE", "This account has been deactivated.")
    token = start_session(db, u)
    audit.write(db, u, "auth.login", u.username)
    db.commit()
    set_cookie(response, token)
    return {"user": user_out(u)}


@router.post("/auth/logout", status_code=204)
def logout(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    end_session(db, request.cookies.get(config.SESSION_COOKIE))
    audit.write(db, user, "auth.logout", user.username)
    db.commit()
    response = Response(status_code=204)
    clear_cookie(response)
    return response


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)
