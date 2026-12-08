from __future__ import annotations

from datetime import datetime, timezone

from ..storage.db import Database, dumps


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record(db: Database, action: str, fixture_id: str | None = None, actor: str = "user", **detail) -> None:
    db.conn.execute("INSERT INTO audit_events (ts, actor, action, fixture_id, detail) VALUES (?,?,?,?,?)",
                    (now(), actor, action, fixture_id, dumps(detail)))
