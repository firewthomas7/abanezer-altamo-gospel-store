import os
import sqlite3
import threading
from pathlib import Path
from contextlib import contextmanager, closing

BASE_DIR = Path(__file__).resolve().parents[2]

DATABASE_BACKEND = os.getenv("DATABASE_BACKEND", "sqlite").strip().lower()
if DATABASE_BACKEND not in {"sqlite", "postgresql"}:
    raise RuntimeError(
        "DATABASE_BACKEND must be either 'sqlite' or 'postgresql'"
    )

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

_raw_path = os.getenv("DATABASE_PATH", "").strip()
DATABASE_PATH = (
    Path(_raw_path) if _raw_path else BASE_DIR / "music_store.db"
)

SQLITE_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
POSTGRES_SCHEMA_PATH = Path(__file__).with_name("schema_postgres.sql")

_WRITE_LOCK = threading.RLock()


def _convert_qmark_to_pyformat(sql):
    """Convert SQL ? placeholders to Psycopg %s safely."""
    result = []
    i = 0
    state = "normal"

    while i < len(sql):
        char = sql[i]
        next_char = sql[i + 1] if i + 1 < len(sql) else ""

        if state == "normal":
            if char == "'":
                state = "single"
                result.append(char)
            elif char == '"':
                state = "double"
                result.append(char)
            elif char == "-" and next_char == "-":
                state = "line_comment"
                result.extend([char, next_char])
                i += 1
            elif char == "/" and next_char == "*":
                state = "block_comment"
                result.extend([char, next_char])
                i += 1
            elif char == "?":
                result.append("%s")
            else:
                result.append(char)

        elif state == "single":
            result.append(char)
            if char == "'" and next_char == "'":
                result.append(next_char)
                i += 1
            elif char == "'":
                state = "normal"

        elif state == "double":
            result.append(char)
            if char == '"' and next_char == '"':
                result.append(next_char)
                i += 1
            elif char == '"':
                state = "normal"

        elif state == "line_comment":
            result.append(char)
            if char == "\n":
                state = "normal"

        elif state == "block_comment":
            result.append(char)
            if char == "*" and next_char == "/":
                result.append(next_char)
                i += 1
                state = "normal"

        i += 1

    return "".join(result)


class _PostgresConnection:
    """Small compatibility wrapper for existing SQLite-style SQL calls."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, params=()):
        sql = _convert_qmark_to_pyformat(sql)
        return self._connection.execute(sql, params)

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def get_connection():
    if DATABASE_BACKEND == "postgresql":
        if not DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is required when DATABASE_BACKEND=postgresql"
            )

        import psycopg
        from psycopg.rows import dict_row

        con = psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=15,
            application_name="abanezer-gospel-store",
        )
        return _PostgresConnection(con)

    con = sqlite3.connect(DATABASE_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def initialize_database():
    if DATABASE_BACKEND == "postgresql":
        schema = POSTGRES_SCHEMA_PATH.read_text(encoding="utf-8")

        with closing(get_connection()) as con:
            try:
                for statement in schema.split(";"):
                    statement = statement.strip()

                    if statement:
                        con.execute(statement)

                con.commit()

            except Exception:
                con.rollback()
                raise

        return

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with closing(get_connection()) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(
            SQLITE_SCHEMA_PATH.read_text(encoding="utf-8")
        )

        # Safe additive migrations for older SQLite databases.
        migrations = [
            ("albums", "is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("albums", "cover_file_id", "TEXT"),
            ("payments", "transaction_reference", "TEXT"),
            ("orders", "selected_payment_method_id", "INTEGER"),
        ]

        for table, column, declaration in migrations:
            columns = {
                row["name"]
                for row in con.execute(f"PRAGMA table_info({table})")
            }

            if column not in columns:
                con.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} {declaration}"
                )

        con.commit()


@contextmanager
def connection(write=False):
    lock = _WRITE_LOCK if write else _NullLock()

    with lock:
        con = get_connection()

        try:
            if write and DATABASE_BACKEND == "sqlite":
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
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
