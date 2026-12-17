"""The conversational Correct on a review item (see services/review_chat.py).

GET  /review-items/{id}/chat          kb_reviewer   the saved conversation
POST /review-items/{id}/chat          kb_reviewer   {text}: the reviewer's message -> the AI asks a question or proposes a fix
POST /review-items/{id}/chat/apply    kb_reviewer   {message_id}: save the proposed fix as this item's Correct decision
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..errors import ApiError
from ..models import ReviewChat, User
from ..security import require
from ..services import corrections as corr
from ..services import extraction as ex
from ..services import records as svc
from ..services import review_chat as rc
from ..timeutil import iso, now
from .records import _item, _record

router = APIRouter()


def _rows(db: Session, item_id: str) -> list[ReviewChat]:
    return list(db.scalars(select(ReviewChat).where(ReviewChat.item_id == item_id).order_by(ReviewChat.id)))


def _out(rows: list[ReviewChat], locked: bool) -> dict:
    last_open = max((r.id for r in rows if r.state == "open"), default=None)
    msgs = []
    for r in rows:
        m = {"id": r.id, "role": r.role, "author": r.author, "text": r.text, "at": iso(r.created_at), "proposal": None}
        if r.proposal:
            m["proposal"] = {**r.proposal, "state": r.state, "can_apply": r.state == "open" and r.id == last_open and not locked}
        msgs.append(m)
    return {"messages": msgs}


def _locked(db: Session, item) -> bool:
    return bool(_record(db, item.record_id).approved_into)


def _guard(db: Session, item):
    rec = _record(db, item.record_id)
    if rec.approved_into:
        raise ApiError(409, "ALREADY_APPROVED", f"This version was already approved as {rec.approved_into}; its decisions are final.")
    if item.criterion_key not in corr.leaf_keys(rec):
        raise ApiError(400, "BAD_CORRECTION", "This flag isn't about one requirement, so it can't be corrected. "
                                              "Approve it, or reject it and upload the policy again.")
    return rec


@router.get("/review-items/{item_id}/chat")
def get_chat(item_id: str, _: User = Depends(require("kb_reviewer")), db: Session = Depends(get_db)):
    it = _item(db, item_id)
    return _out(_rows(db, item_id), _locked(db, it))


class ChatBody(BaseModel):
    text: str


@router.post("/review-items/{item_id}/chat")
def send(item_id: str, body: ChatBody, user: User = Depends(require("kb_reviewer")), db: Session = Depends(get_db)):
    it = _item(db, item_id)
    text = body.text.strip()
    if not text:
        raise ApiError(400, "EMPTY_MESSAGE", "Type what is wrong with this line.")
    rec = _guard(db, it)
    parts = rc.ready()
    if not ex.RUN_LOCK.acquire(blocking=False):      # one AI job at a time: shares the lock with policy uploads
        raise ApiError(409, "AI_BUSY", "The AI is busy with an upload or another correction. Try again in a minute.")
    try:
        db.add(ReviewChat(item_id=item_id, role="user", author=user.username, text=text))
        audit.write(db, user, "review_chat.message", item_id)
        db.flush()
        history = _rows(db, item_id)
        answer = rc.respond(rec, it, history, parts)
        for r in history:                       # an earlier open proposal is replaced by this turn's answer
            if r.state == "open":
                r.state = "superseded"
        db.add(ReviewChat(item_id=item_id, role="assistant", author="AI", text=answer["text"],
                          proposal=answer["proposal"], state="open" if answer["proposal"] else None))
        db.commit()
    finally:
        ex.RUN_LOCK.release()
    return _out(_rows(db, item_id), False)


class ApplyBody(BaseModel):
    message_id: int


@router.post("/review-items/{item_id}/chat/apply")
def apply(item_id: str, body: ApplyBody, user: User = Depends(require("kb_reviewer")), db: Session = Depends(get_db)):
    it = _item(db, item_id)
    _guard(db, it)
    rows = _rows(db, item_id)
    msg = next((r for r in rows if r.id == body.message_id), None)
    if not msg or not msg.proposal or msg.state != "open" or msg.id != max(r.id for r in rows if r.state == "open"):
        raise ApiError(409, "STALE_PROPOSAL", "That proposal is no longer the current one. Look at the latest answer.")
    after = msg.proposal["after"]
    users = [r.text for r in rows if r.role == "user" and r.id < msg.id]
    it.status, it.decision = "decided", "correct"
    said = users[-1][:450] if users else "Corrected in the chat."
    it.note = ("Reviewer decision, not stated in the policy: " + said) if msg.proposal.get("override") else said
    it.corrected_check, it.corrected_params = after["check"], after["params"] or {}
    it.reviewer, it.decided_at = user.username, now()
    msg.state = "applied"
    audit.write(db, user, "review_item.correct", f"{item_id} (chat)")
    db.commit()
    return {"item": svc.item_out(it), **_out(_rows(db, item_id), False)}
