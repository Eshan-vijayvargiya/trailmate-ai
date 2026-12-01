"""One small database layer for the whole app.

- No DATABASE_URL: SQLite in backend/data (local runs and tests).
- DATABASE_URL=postgresql://... (e.g. a free Neon database): Postgres, so accounts and bookings
  survive server restarts and redeploys.

The rest of the code writes plain SQL with `?` placeholders and reads rows by column name;
this module smooths over the few differences between the two databases.
"""
import os
import re
import sqlite3

URL = os.environ.get("DATABASE_URL", "").strip()
PG = URL.startswith(("postgres://", "postgresql://"))

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, name TEXT, phone TEXT,
        activity_id TEXT, activity TEXT, travel_date TEXT, people INTEGER, total INTEGER,
        temperature TEXT, reason TEXT, followups TEXT, whatsapp TEXT, source TEXT)""",
    """CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, name TEXT,
        phone TEXT UNIQUE, email TEXT, pw_hash TEXT, salt TEXT, consent_call INTEGER, consent_at TEXT,
        last_seen TEXT)""",
    "CREATE TABLE IF NOT EXISTS tokens (token TEXT PRIMARY KEY, user_id INTEGER, created_at REAL)",
    """CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, at TEXT,
        kind TEXT, activity_id TEXT, detail TEXT, total INTEGER)""",
]
# columns added after the first release; created on old databases automatically
LATER_COLUMNS = {"leads": ["status TEXT", "advance INTEGER", "hold_until TEXT", "paid_at TEXT",
                           "payment_id TEXT", "order_id TEXT"]}
TABLES_WITH_ID = ("leads", "users", "activity")
_ready = set()


class Row(dict):
    """A row you can read by column name (row["phone"]) or by position (row[0])."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return dict.__getitem__(self, key)


def _pg_sql(sql):
    sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
    sql = sql.replace("created_at REAL", "created_at DOUBLE PRECISION")
    return sql.replace("%", "%%").replace("?", "%s")


class Cursor:
    def __init__(self, rows, lastrowid=None):
        self._rows, self.lastrowid = rows, lastrowid

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class Connection:
    """Use as `with connect(path) as con:`. Commits on success, rolls back on error, always closes."""

    def __init__(self, sqlite_path):
        if PG:
            import psycopg
            # prepare_threshold=None: no server-side prepared statements, which connection poolers (Neon) can't share
            self.raw = psycopg.connect(URL, connect_timeout=15, prepare_threshold=None)
        else:
            fresh = not os.path.exists(sqlite_path)       # a deleted file needs its tables again
            self.raw = sqlite3.connect(sqlite_path)
            self.raw.row_factory = sqlite3.Row
            if fresh:
                _ready.discard(str(sqlite_path))
        self.key = URL if PG else str(sqlite_path)
        if self.key not in _ready:
            self._create_schema()
            _ready.add(self.key)

    def execute(self, sql, params=()):
        if not PG:
            cur = self.raw.execute(sql, params)
            rows = [Row(zip(r.keys(), tuple(r))) for r in cur.fetchall()] if cur.description else []
            return Cursor(rows, cur.lastrowid)
        q = _pg_sql(sql)
        returning = bool(re.match(r"\s*INSERT\s+INTO\s+(%s)\b" % "|".join(TABLES_WITH_ID), q, re.I))
        if returning:
            q += " RETURNING id"
        with self.raw.cursor() as cur:
            cur.execute(q, tuple(params))
            rows = []
            if cur.description:
                names = [d.name for d in cur.description]
                rows = [Row(zip(names, r)) for r in cur.fetchall()]
        return Cursor([] if returning else rows, rows[0]["id"] if returning and rows else None)

    def columns(self, table):
        if PG:
            rows = self.execute("SELECT column_name FROM information_schema.columns WHERE table_name = ?", (table,))
            return {r["column_name"] for r in rows}
        return {r[1] for r in self.raw.execute(f"PRAGMA table_info({table})")}

    def _create_schema(self):
        for sql in SCHEMA:
            self.execute(sql)
        for table, cols in LATER_COLUMNS.items():
            have = self.columns(table)
            for col in cols:
                if col.split()[0] not in have:
                    self.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        self.raw.commit()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        try:
            if exc_type:
                self.raw.rollback()
            else:
                self.raw.commit()
        finally:
            self.raw.close()
        return False


def connect(sqlite_path):
    return Connection(sqlite_path)


def describe():
    return "postgres" if PG else "sqlite (resets when the free server restarts)"
