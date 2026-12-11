import os
import sqlite3
import threading
from pathlib import Path
from contextlib import contextmanager, closing

BASE_DIR = Path(__file__).resolve().parents[2]
_raw_path = os.getenv("DATABASE_PATH", "").strip()
if _raw_path:
    DATABASE_PATH = Path(_raw_path)
else:
    DATABASE_PATH = BASE_DIR / "music_store.db"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_WRITE_LOCK = threading.RLock()


def get_connection():
    con = sqlite3.connect(DATABASE_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def initialize_database():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(get_connection()) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        # Safe additive migration for databases created by earlier project versions.
        for table, column, declaration in [
            ("albums", "is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("albums", "cover_file_id", "TEXT"),
            ("payments", "transaction_reference", "TEXT"),
            ("orders", "selected_payment_method_id", "INTEGER"),
        ]:
            cols = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        con.commit()


@contextmanager
def connection(write=False):
    lock = _WRITE_LOCK if write else _NullLock()
    with lock:
        con = get_connection()
        try:
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
            if write:
                con.commit()
        except Exception:
            if write:
                con.rollback()
            raise
        finally:
            con.close()


class _NullLock:
    def __enter__(self): return self
    def __exit__(self, *args): return False
