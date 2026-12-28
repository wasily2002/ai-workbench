# -*- coding: utf-8 -*-
"""R195 收尾：清掉自检造的会话与补丁记录（只按显式条件，不做模糊删除）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.db import get_conn

TITLES = ("搜一下 故宫博物院 开放时间", "打个补丁：app/web_search.py 把「CACHE_TTL = 120.0」换成「CACHE_TTL = 121.0  # r195 探针」")
with get_conn() as c:
    rows = c.execute("SELECT id, title, created_at FROM ai_sessions ORDER BY id DESC LIMIT 40").fetchall()
    kill = []
    for r in rows:
        t = (r["title"] or "")
        if t.startswith("搜一下 故宫博物院") or t.startswith("打个补丁：app/web_search.py"):
            kill.append((r["id"], t, r["created_at"]))
    print("candidates:")
    for k in kill:
        print("  #%s %s %s" % k)
    for pid, _, _ in kill:
        c.execute("DELETE FROM ai_messages WHERE session_id=?", (pid,))
        c.execute("DELETE FROM ai_sessions WHERE id=?", (pid,))
    c.execute("DELETE FROM self_patch")
    c.commit()
    n = c.execute("SELECT COUNT(*) n FROM ai_sessions").fetchone()["n"]
    m = c.execute("SELECT COUNT(*) n FROM self_patch").fetchone()["n"]
print("deleted sessions:", len(kill), "sessions left:", n, "self_patch rows:", m)
