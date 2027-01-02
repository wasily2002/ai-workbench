# -*- coding: utf-8 -*-
"""R261 实测：先修库里过期的附件路径，再逐个调 /view 看能不能直接看。"""
import json
import os
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
os.environ.setdefault("WORKBENCH_WORKSPACE", r"D:\ai-workbench-data")

from app import mail_client, mail_att_view  # noqa: E402
from app.db import get_conn  # noqa: E402

print("修复条数", mail_client.repair_att_paths())
with get_conn() as c:
    ids = [r["id"] for r in c.execute("SELECT id FROM mail_atts ORDER BY id").fetchall()]

for i in ids:
    v = mail_att_view.view(i)
    head = {k: v.get(k) for k in ("ok", "att_id", "filename", "kind", "error", "size")}
    extra = ""
    if v.get("kind") == "sheet":
        s = v["sheets"][0]
        extra = f" sheets={len(v['sheets'])} rows={s['rows']} n_cols={s['n_cols']} trunc={s['truncated']}"
    print(json.dumps(head, ensure_ascii=False) + extra)
