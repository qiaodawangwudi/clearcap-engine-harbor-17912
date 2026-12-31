"""Hardened SQLite WAL connection helper for ClearCap-Engine (#17912)."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3

DEFAULT_DB_PATH = Path(os.environ.get("CLEARCAP_DB_PATH", "/app/data/clearcap.sqlite"))


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else Path(os.environ.get("CLEARCAP_DB_PATH", str(DEFAULT_DB_PATH)))


def get_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    target = resolve_db_path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn
