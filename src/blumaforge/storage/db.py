"""SQLite with versioned migrations and transactions. Tables hold identity, lifecycle, provenance and
documents; fixture semantics live only inside the FixtureIR document and are derived on read."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
    CREATE TABLE fixtures (
        id TEXT PRIMARY KEY,
        state TEXT NOT NULL DEFAULT 'DRAFT'
            CHECK (state IN ('DRAFT','PARSED','VALIDATED','CROSS_VERIFIED','PHYSICALLY_VERIFIED','CERTIFIED','ERROR')),
        source_format TEXT, source_name TEXT, source_sha256 TEXT,
        discovery_status TEXT NOT NULL DEFAULT 'NOT_RUN',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE fixture_documents (
        fixture_id TEXT NOT NULL REFERENCES fixtures(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL, fixtureir_version TEXT NOT NULL, sha256 TEXT NOT NULL,
        document TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (fixture_id, revision)
    );
    CREATE TABLE validation_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL REFERENCES fixtures(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL, status TEXT NOT NULL, report TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE conversion_jobs (
        id TEXT PRIMARY KEY, fixture_id TEXT REFERENCES fixtures(id) ON DELETE SET NULL,
        source_format TEXT NOT NULL, target_format TEXT NOT NULL,
        status TEXT NOT NULL, session TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE audit_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
        fixture_id TEXT, detail TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_audit_fixture ON audit_events(fixture_id);
    CREATE INDEX idx_reports_fixture ON validation_reports(fixture_id);
    """),
    (2, """
    CREATE TABLE fixture_manuals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL REFERENCES fixtures(id) ON DELETE CASCADE,
        file_name TEXT NOT NULL, stored_path TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL, added_at TEXT NOT NULL,
        UNIQUE (fixture_id, sha256)
    );
    CREATE INDEX idx_manuals_fixture ON fixture_manuals(fixture_id);
    """),
    (3, """
    CREATE TABLE edit_drafts (
        fixture_id TEXT PRIMARY KEY REFERENCES fixtures(id) ON DELETE CASCADE,
        base_revision INTEGER NOT NULL, document TEXT NOT NULL, saved_at TEXT NOT NULL
    );
    ALTER TABLE fixture_documents ADD COLUMN note TEXT NOT NULL DEFAULT ''
    """),
    (4, """
    CREATE TABLE discovery_candidates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL REFERENCES fixtures(id) ON DELETE CASCADE,
        source TEXT NOT NULL, source_ref TEXT NOT NULL, label TEXT NOT NULL,
        trust TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK (trust IN ('AUTHORITATIVE','VERIFIED_OFFICIAL_LIBRARY','COMMUNITY','UNKNOWN')),
        scores TEXT NOT NULL, overall REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW','EVIDENCE','REJECTED','IMPORTED')),
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_discovery_fixture ON discovery_candidates(fixture_id)
    """),
    (5, """
    ALTER TABLE discovery_candidates ADD COLUMN meta TEXT NOT NULL DEFAULT '{}'
    """),
    (6, """
    CREATE TABLE firmware_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL REFERENCES fixtures(id) ON DELETE CASCADE,
        version TEXT NOT NULL, released TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
        modes TEXT NOT NULL DEFAULT '[]', modes_known INTEGER NOT NULL DEFAULT 0,
        evidence TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
        UNIQUE (fixture_id, version)
    )
    """),
]
LATEST = MIGRATIONS[-1][0]


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None)  # explicit transactions
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    @contextmanager
    def transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self) -> None:
        current = self.version()
        if current > LATEST:
            raise RuntimeError(f"Database schema v{current} is newer than this application (v{LATEST}).")
        for ver, sql in MIGRATIONS:
            if ver > current:
                with self.transaction() as c:
                    for stmt in filter(None, (s.strip() for s in sql.split(";"))):
                        c.execute(stmt)
                    c.execute(f"PRAGMA user_version = {ver}")

    def integrity_ok(self) -> bool:
        return self.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    def close(self) -> None:
        self.conn.close()


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)
