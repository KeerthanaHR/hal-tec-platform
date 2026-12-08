"""SQLAlchemy database setup and SQLite startup backup."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import (
    BACKUP_DIR,
    DATA_DIR,
    DATABASE_URL,
    DB_PATH,
    DOCUMENTS_DIR,
    EXPORTS_DIR,
    SUBMISSIONS_DIR,
)


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False, "timeout": 15} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def ensure_directories() -> None:
    for directory in (DATA_DIR, DOCUMENTS_DIR, SUBMISSIONS_DIR, EXPORTS_DIR, BACKUP_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def _ensure_sqlite_columns() -> None:
    if not DATABASE_URL.startswith("sqlite"):
        return
    migrations = [
        ("forms", "updated_by", "TEXT NOT NULL DEFAULT ''"),
        ("form_versions", "updated_by", "TEXT NOT NULL DEFAULT ''"),
        ("evaluations", "updated_by", "TEXT NOT NULL DEFAULT ''"),
        ("audit_events", "actor_email", "TEXT NOT NULL DEFAULT ''"),
        ("audit_events", "actor_role", "TEXT NOT NULL DEFAULT ''"),
        ("audit_events", "ip_address", "TEXT NOT NULL DEFAULT ''"),
        ("users", "phone", "TEXT NOT NULL DEFAULT ''"),
        ("users", "designation", "TEXT NOT NULL DEFAULT ''"),
        ("users", "avatar_data", "TEXT NOT NULL DEFAULT ''"),
    ]
    with engine.begin() as conn:
        for table, col, col_def in migrations:
            cols = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}
            if col not in cols:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def init_db() -> None:
    ensure_directories()
    import app.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()


def backup_sqlite_database() -> Path | None:
    if not DATABASE_URL.startswith("sqlite") or not DB_PATH.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    destination = BACKUP_DIR / f"tec_platform_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.db"
    with sqlite3.connect(DB_PATH) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)
    return destination


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
