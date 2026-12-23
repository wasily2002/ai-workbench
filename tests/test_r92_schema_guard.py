"""R92：启动即自检库是否落后于代码 + 缺表端点不许 500。

现场（2026-12-24，本机 metadata.db）：代码已到迁移 103，库停在 102，
`/api/revrelay/stats` 直接 500 `no such table: relay_events`；驾驶舱只在
「迁移版本」卡片上显示 102，没有任何东西把它判成问题。
"""
import sqlite3

from fastapi.testclient import TestClient

from app import revrelay, schema_guard
from app import db as dbm


def test_status_is_clean_after_migrations():
    st = schema_guard.status()
    assert st["ok"] is True, st
    assert st["pending"] == []
    assert st["expected"] == len(dbm._list_migration_files())
    assert st["lag"] == 0


def test_status_flags_pending(monkeypatch):
    real = dbm.migration_status
    monkeypatch.setattr(schema_guard.dbm, "migration_status",
                        lambda: {**real(), "pending": ["999"]})
    st = schema_guard.status()
    assert st["ok"] is False
    assert st["pending"] == ["999"]
    assert st["lag"] == 1
    hf = schema_guard.health_fields()
    assert hf["schema_ok"] is False
    assert hf["schema_pending"] == ["999"]


def test_ensure_is_noop_when_current():
    rep = schema_guard.ensure()
    assert rep["ok"] is True
    assert rep["applied"] == []


def test_ensure_respects_autorigrate_off(monkeypatch):
    real = dbm.migration_status
    monkeypatch.setattr(schema_guard.dbm, "migration_status",
                        lambda: {**real(), "pending": ["999"]})
    monkeypatch.setenv("WORKBENCH_AUTOMIGRATE", "0")
    rep = schema_guard.ensure()
    assert rep["ok"] is False
    assert rep.get("skipped") is True
    assert rep["pending"] == ["999"]


def test_ensure_applies_when_lagging(monkeypatch):
    real = dbm.migration_status

    def fake_status():
        s = real()
        return {**s, "pending": ["999"] if _state["lag"] else []}

    _state = {"lag": True}

    def fake_apply(verbose=False):
        _state["lag"] = False
        return {"applied": ["999"], "skipped": [], "failed": [], "db": "x"}

    monkeypatch.setattr(schema_guard.dbm, "migration_status", fake_status)
    monkeypatch.setattr(schema_guard.dbm, "apply_migrations", fake_apply)
    rep = schema_guard.ensure()
    assert rep["ok"] is True
    assert rep["applied"] == ["999"]


def test_health_exposes_schema_fields(client):
    body = client.get("/api/health").json()
    assert body["schema_ok"] is True
    assert body["schema_pending"] == []
    assert body["schema_version"] == schema_guard.status()["version"]
    assert body["schema_expected"] == len(dbm._list_migration_files())


def test_degraded_names_the_pending_migrations(monkeypatch):
    """库落后必须进 degraded_reasons——否则面板只会显示一个没人追问的计数。"""
    real = dbm.migration_status
    monkeypatch.setattr(schema_guard.dbm, "migration_status",
                        lambda: {**real(), "pending": ["999"]})
    with TestClient(__import__("app.main", fromlist=["app"]).app) as c:
        body = c.get("/api/health").json()
    assert body["degraded"] is True
    assert any(r.startswith("schema_pending:") for r in body["degraded_reasons"])


def _bare_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def test_revrelay_stats_tolerates_missing_table():
    conn = _bare_conn()   # 只有内存库，没有 relay_events
    st = revrelay.stats(conn)
    assert st["ready"] is False
    assert st["events"] == 0 and st["head"] == 0
    assert "103" in st["reason"]
    assert revrelay.head(conn) == 0
    assert revrelay.cursor_get(conn) == 0


def test_revrelay_stats_ready_when_table_exists():
    conn = _bare_conn()
    conn.execute("CREATE TABLE relay_events(seq INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT)")
    conn.execute("INSERT INTO relay_events(ref) VALUES ('a')")
    conn.commit()
    st = revrelay.stats(conn)
    assert st["ready"] is True and st["events"] == 1 and st["head"] == 1
