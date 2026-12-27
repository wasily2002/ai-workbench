# -*- coding: utf-8 -*-
"""清掉本轮自检脚本产生的空会话（只删标题为「R179 自检」的）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import ai_copilot  # noqa: E402
from app.db import get_conn  # noqa: E402

n = 0
with get_conn() as c:
    ids = [r["id"] for r in c.execute("SELECT id FROM ai_sessions WHERE title='R179 自检'")]
    for sid in ids:
        c.execute("DELETE FROM ai_messages WHERE session_id=?", (sid,))
        c.execute("DELETE FROM ai_sessions WHERE id=?", (sid,))
        n += 1
    c.commit()
print("deleted sessions:", n)
