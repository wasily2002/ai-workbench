# -*- coding: utf-8 -*-
"""清掉 R194 自检在副驾里留下的测试会话（只删正文含那句测试指令的最近 5 条）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn          # noqa: E402

KEY = "我要给你升级"
with get_conn() as c:
    tabs = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    print("has ai_sessions:", "ai_sessions" in tabs)
    if "ai_sessions" not in tabs:
        print("RESULT R194-CLEAN2-SKIP")
        sys.exit(0)
    rows = c.execute(
        "SELECT DISTINCT s.id, s.title FROM ai_sessions s JOIN ai_messages m ON m.session_id=s.id "
        "WHERE m.content LIKE ? ORDER BY s.id DESC LIMIT 5", ("%" + KEY + "%",)).fetchall()
    ids = [r["id"] for r in rows]
    print("targets:", [(r["id"], r["title"]) for r in rows])
    for sid in ids:
        c.execute("DELETE FROM ai_messages WHERE session_id=?", (sid,))
        c.execute("DELETE FROM ai_actions WHERE session_id=?", (sid,))
        c.execute("DELETE FROM ai_sessions WHERE id=?", (sid,))
    c.commit()
    left = c.execute("SELECT COUNT(*) n FROM ai_sessions").fetchone()["n"]
print("RESULT R194-CLEAN2-OK ids=%s left=%s" % (ids, left))
