"""Fills the database with the starting data. Runs on every start, and only adds what is missing,
so it never overwrites a change made in the app (for example a deactivated user)."""
from sqlalchemy.orm import Session

from . import config
from .models import User
from .security import hash_password

# The three demo accounts the UI's login page shows (api.md backend checklist, item 1).
DEMO_USERS = [
    ("u1", "ayesha", "Ayesha Khan", "clinic_staff"),
    ("u2", "daniyal", "Daniyal Mirza", "kb_reviewer"),
    ("u3", "zara", "Zara Siddiqui", "admin"),
]


def seed_users(db: Session) -> int:
    added = 0
    for uid, username, name, role in DEMO_USERS:
        if not db.query(User).filter_by(username=username).first():
            db.add(User(id=uid, username=username, display_name=name, role=role,
                        password_hash=hash_password(config.DEMO_PASSWORD)))
            added += 1
    db.commit()
    return added


def run_all(db: Session) -> None:
    seed_users(db)
    from .services.records import load_from_repos
    load_from_repos(db)        # rule records + review items (only adds or refreshes; keeps decisions)
    from .services.extraction import fail_stale_runs
    fail_stale_runs(db)        # an upload cut off by a restart is marked failed
    from .services.patients import load_folder
    load_folder(db)            # patients (needs the rule records first; skips files already read)
