# -*- coding: utf-8 -*-
"""R253：工单/SLA/值班表四张死表物理清掉（迁移 123），并且不能再被任何代码引用。

R246 已经把代码删干净，但老库里 tickets / ticket_replies / ticket_events / oncall_roster 还留着。
直接删 033/044/049/051 这些历史迁移会让老库与新库的 schema_migrations 账本对不上，
所以用「追加一条删除迁移」的方式收口：新库先建后删，老库只删，两边最终表集合一致。
"""
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEAD = ("tickets", "ticket_replies", "ticket_events", "oncall_roster")


def test_migration_file_exists():
    p = os.path.join(ROOT, "app", "migrations", "123_drop_dead_tables.sql")
    assert os.path.exists(p)
    sql = open(p, encoding="utf-8").read().upper()
    for t in DEAD:
        assert "DROP TABLE IF EXISTS " + t.upper() in sql, t


def test_fresh_db_has_no_dead_tables(client):
    """conftest 的 client 跑的是「从零建库 + 全量迁移」，说明 123 在新库上也能正常执行。"""
    from app.db import get_conn
    with get_conn() as c:
        names = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    left = [t for t in DEAD if t in names]
    assert left == [], f"新库里还留着死表：{left}"


def test_code_does_not_touch_dead_tables():
    import glob
    hits = []
    for pat in ("app/*.py", "hud/*.html", "hud/js/*.js"):
        for path in glob.glob(os.path.join(ROOT, pat)):
            text = open(path, encoding="utf-8", errors="ignore").read().lower()
            for t in DEAD:
                if "from " + t in text or "join " + t in text or "into " + t in text:
                    hits.append((os.path.basename(path), t))
    assert hits == [], hits[:5]
