"""Step 7 - Opening SQLite connections the safe way.

get_connection()                -> normal read/write connection
get_connection(read_only=True)  -> the file is opened read-only AT THE DATABASE LEVEL.
                                   The customer-DB MCP server (Step 15) uses this, so even a bug
                                   or a prompt-injected agent cannot change data through it.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "data" / "voxnerve.db"


def db_path() -> Path:
    """DB_PATH from the environment (set in .env from Step 10 on), else data/voxnerve.db."""
    raw = os.environ.get("DB_PATH")
    if not raw:
        return DEFAULT_DB
    p = Path(raw)
    return p if p.is_absolute() else ROOT / p


def get_connection(read_only: bool = False, path: Path | None = None) -> sqlite3.Connection:
    path = Path(path) if path else db_path()
    if read_only:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row            # rows behave like dicts: row["customer_id"]
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite ignores foreign keys unless you switch this on
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    """All-or-nothing block: commits on success, rolls back on any exception."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
