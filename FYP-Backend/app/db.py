"""Database connection. Every route gets a session with `db: Session = Depends(get_db)`."""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL

_is_sqlite = DATABASE_URL.startswith("sqlite")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if _is_sqlite else {})

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_settings(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")      # SQLite ignores foreign keys unless told
        cur.execute("PRAGMA journal_mode=WAL")     # lets the upload thread write while the UI reads
        cur.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create any table that does not exist yet. Safe to run every start; never deletes data."""
    from . import models  # noqa: F401  (registers the tables)
    Base.metadata.create_all(engine)
    _add_missing_columns()


# Columns added after the first version of a table. create_all() never changes an existing table, so they are
# added here (and filled for the rows already there). Each runs once; nothing is deleted.
_NEW_COLUMNS = {
    "rule_records": [("base_id", "VARCHAR", "UPDATE rule_records SET base_id = record_id WHERE base_id IS NULL"),
                     ("version", "INTEGER NOT NULL DEFAULT 1", None),
                     ("in_use", "BOOLEAN NOT NULL DEFAULT 1", None),
                     ("source", "VARCHAR NOT NULL DEFAULT 'repo'", None),
                     ("run_id", "VARCHAR", None),
                     ("approved_into", "VARCHAR", None)],
    "review_items": [("corrected_params", "JSON", None)],
    "runs": [("mode", "VARCHAR", None), ("cost_usd", "FLOAT", None), ("log", "TEXT", None)],
}


def _add_missing_columns():
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in _NEW_COLUMNS.items():
            have = {c["name"] for c in insp.get_columns(table)}
            for name, sql_type, fill in cols:
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}"))
                    if fill:
                        conn.execute(text(fill))
