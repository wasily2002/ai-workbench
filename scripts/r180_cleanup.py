# -*- coding: utf-8 -*-
"""清掉自检脚本产生的会话（只删标题在名单里的）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.db import get_conn  # noqa: E402

TITLES = ["R179 自检", "R180 反问自检", "R180 看图自检", "R181 缺参数自检",
          "R182 规格自检", "R182 候选取证", "R183 浏览自检", "看看文件",
          "这台机器今天表现怎么样啊哈哈", "R189 建模自检"]
# 截图脚本每跑一次都会用「用户首句」当标题，直接按正文前缀收
PREFIXES = ["做一个 600×400×10 的铝板"]
n = 0
with get_conn() as c:
    for t in TITLES:
        for r in c.execute("SELECT id FROM ai_sessions WHERE title=?", (t,)):
            c.execute("DELETE FROM ai_messages WHERE session_id=?", (r["id"],))
            c.execute("DELETE FROM ai_sessions WHERE id=?", (r["id"],))
            n += 1
    for p in PREFIXES:
        for r in c.execute("SELECT id FROM ai_sessions WHERE title LIKE ?", (p + "%",)):
            c.execute("DELETE FROM ai_messages WHERE session_id=?", (r["id"],))
            c.execute("DELETE FROM ai_sessions WHERE id=?", (r["id"],))
            n += 1
    c.commit()
print("deleted sessions:", n)
