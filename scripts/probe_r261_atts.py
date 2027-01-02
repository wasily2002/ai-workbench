# -*- coding: utf-8 -*-
"""R261 体检：库里附件里哪些能直接看、哪些文件已经丢了。"""
import os
import sqlite3

c = sqlite3.connect(r"D:\ai-workbench-data\index\metadata.db")
c.row_factory = sqlite3.Row
rows = c.execute("SELECT id, msg_id, filename, mime, size, path FROM mail_atts").fetchall()
print("附件总数", len(rows))
by_ext = {}
gone = []
for r in rows:
    name = (r["filename"] or "").lower()
    ext = os.path.splitext(name)[1] or "(none)"
    by_ext[ext] = by_ext.get(ext, 0) + 1
    if not os.path.exists(r["path"] or ""):
        gone.append(dict(r))
print("按后缀", sorted(by_ext.items(), key=lambda x: -x[1])[:12])
print("文件丢了", len(gone))
for g in gone[:6]:
    print("  ", g["id"], g["msg_id"], g["filename"], g["path"])
print("--- 可预览的 office 样本 ---")
for r in rows:
    if os.path.splitext(r["filename"] or "")[1].lower() in (".xlsx", ".docx", ".pptx", ".csv"):
        print("  ", r["id"], r["msg_id"], r["filename"], os.path.exists(r["path"] or ""))
