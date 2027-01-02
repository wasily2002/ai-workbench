"""R249 自检：文件管理器的真动作在临时授权根上跑一遍（不碰用户文件）。

用法：python scripts/r249_check.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="wb_r249_", dir="D:\\wbshots"))
os.environ["WORKBENCH_FS_ROOTS"] = str(ROOT)
os.environ["WORKBENCH_WORKSPACE"] = str(ROOT / "_ws")
os.environ.setdefault("ALLOW_X_USER_ID", "true")

from fastapi.testclient import TestClient  # noqa: E402

from app.db import apply_migrations  # noqa: E402

apply_migrations()

from app.main import app  # noqa: E402

c = TestClient(app)
ok, bad = [], []


def chk(name, cond, detail=""):
    (ok if cond else bad).append(f"{name} {detail}")
    print(("PASS " if cond else "FAIL ") + name + (" " + str(detail) if detail else ""))


def j(r):
    try:
        return r.json()
    except Exception:
        return {"_raw": r.text}


# 1) 授权根
r = c.get("/api/fm/roots")
chk("roots", r.status_code == 200 and j(r)["home"] == str(ROOT), j(r).get("home"))

# 2) 新建文件夹
r = c.post("/api/fm/mkdir", json={"path": str(ROOT), "name": "图纸"})
chk("mkdir", r.status_code == 200 and Path(ROOT / "图纸").is_dir(), r.text[:120])

# 3) 放两个文件进去（模拟上传）
(ROOT / "a.txt").write_text("hello", encoding="utf-8")
(ROOT / "b.xlsx").write_bytes(b"x" * 100)
r = c.get("/api/fm/list", params={"path": str(ROOT)})
d = j(r)
chk("list", r.status_code == 200 and any(e["name"] == "图纸" for e in d["entries"]),
    f"{len(d.get('entries', []))} items")
chk("list counts", d["counts"]["dirs"] >= 1 and d["counts"]["files"] == 2, d["counts"])

# 4) 目录改名（fs_edit 不支持，靠 files_manage 补）
r = c.post("/api/fm/rename", json={"path": str(ROOT / "图纸"), "name": "图纸v2"})
chk("rename dir", r.status_code == 200 and (ROOT / "图纸v2").is_dir(), r.text[:120])

# 5) 复制 / 移动
r = c.post("/api/fm/copy", json={"sources": [str(ROOT / "a.txt")], "dest_dir": str(ROOT / "图纸v2")})
chk("copy", r.status_code == 200 and (ROOT / "图纸v2" / "a.txt").is_file(), r.text[:160])
r = c.post("/api/fm/copy", json={"sources": [str(ROOT / "a.txt")], "dest_dir": str(ROOT / "图纸v2")})
chk("copy dedupe", r.status_code == 200 and (ROOT / "图纸v2" / "a (2).txt").is_file(),
    [p.name for p in (ROOT / "图纸v2").iterdir()])
r = c.post("/api/fm/move", json={"sources": [str(ROOT / "b.xlsx")], "dest_dir": str(ROOT / "图纸v2")})
chk("move", r.status_code == 200 and not (ROOT / "b.xlsx").exists()
    and (ROOT / "图纸v2" / "b.xlsx").is_file(), r.text[:160])
r = c.post("/api/fm/move", json={"sources": [str(ROOT / "图纸v2")], "dest_dir": str(ROOT / "图纸v2")})
chk("move into self refused", r.status_code == 200 and not j(r)["ok"]
    and (ROOT / "图纸v2").is_dir(), r.text[:120])

# 6) 删除 → 回收站 → 还原
r = c.post("/api/fm/delete", json={"paths": [str(ROOT / "图纸v2")]})
d = j(r)
chk("delete dir", r.status_code == 200 and d.get("ok") and not (ROOT / "图纸v2").exists(), r.text[:200])
edit_id = ((d.get("deleted") or [{}])[0]).get("edit_id")
r = c.get("/api/fm/trash")
chk("trash list", r.status_code == 200 and j(r).get("items"), r.text[:160])
if edit_id:
    r = c.post("/api/fm/restore", json={"edit_id": edit_id})
    chk("restore dir", r.status_code == 200 and (ROOT / "图纸v2").is_dir(), r.text[:200])
else:
    bad.append("restore dir 拿不到 edit_id：" + r.text[:200])

# 7) 搜索 / 占用 / 打包 / 上传
r = c.get("/api/fm/search", params={"path": str(ROOT), "q": "a"})
chk("search", r.status_code == 200 and j(r)["hits"], r.text[:120])
r = c.get("/api/fm/stats", params={"path": str(ROOT)})
chk("stats", r.status_code == 200 and j(r)["files"] >= 2, j(r).get("total_text"))
r = c.post("/api/fm/zip", json={"paths": [str(ROOT / "a.txt")]})
chk("zip", r.status_code == 200 and r.content[:2] == b"PK", len(r.content))
r = c.post("/api/fm/upload", params={"dest": str(ROOT)},
           files={"files": ("c.md", b"# hi", "text/markdown")})
chk("upload", r.status_code == 200 and (ROOT / "c.md").is_file(), r.text[:160])

# 8) 越界拒
r = c.get("/api/fm/list", params={"path": "C:\\Windows"})
chk("outside roots 403", r.status_code == 403, r.text[:100])

# 9) AI 计划 → 执行
r = c.post("/api/fm/ai", json={"text": "新建文件夹 归档", "scope": str(ROOT)})
d = j(r)
chk("ai plan mkdir", r.status_code == 200 and d.get("ok") and d["steps"][0]["action"] == "mkdir", d)
r2 = c.post("/api/fm/ai/run", json={"steps": d["steps"]})
chk("ai run mkdir", r2.status_code == 200 and (ROOT / "归档").is_dir(), r2.text[:200])

r = c.post("/api/fm/ai", json={"text": "把 a.txt 复制到 归档", "scope": str(ROOT)})
d = j(r)
ok_plan = r.status_code == 200 and d.get("ok") and d["steps"][0]["action"] == "copy"
chk("ai plan copy", ok_plan, d)
if ok_plan:
    r2 = c.post("/api/fm/ai/run", json={"steps": d["steps"]})
    chk("ai run copy", r2.status_code == 200 and (ROOT / "归档" / "a.txt").is_file(), r2.text[:200])

(ROOT / "整理测试").mkdir()
(ROOT / "整理测试" / "p.png").write_bytes(b"P" * 10)
(ROOT / "整理测试" / "q.pdf").write_bytes(b"Q" * 10)
r = c.post("/api/fm/ai", json={"text": "把 整理测试 按类型整理", "scope": str(ROOT)})
d = j(r)
chk("ai plan organize", r.status_code == 200 and d.get("kind") == "organize", d.get("kind"))
if d.get("kind") == "organize":
    r2 = c.post("/api/fm/ai/run", json={"steps": d["steps"]})
    chk("ai run organize", r2.status_code == 200
        and (ROOT / "整理测试" / "图片" / "p.png").is_file()
        and (ROOT / "整理测试" / "文档" / "q.pdf").is_file(), r2.text[:220])
r = c.post("/api/fm/ai", json={"text": "今天天气不错", "scope": str(ROOT)})
chk("ai plan miss -> ask", r.status_code == 200 and not j(r).get("ok") and j(r).get("ask"),
    (j(r).get("ask") or "")[:40])

# 10) 远程位置：建/列/未装 paramiko 要明确报错
r = c.get("/api/fm/conns")
chk("conns list", r.status_code == 200 and "proto" in j(r), j(r).get("sftp_ready"))
r = c.post("/api/fm/conns", json={"name": "测试", "proto": "sftp", "host": "127.0.0.1", "username": "u",
                                  "secret": "p"})
cid = j(r).get("id")
chk("conns save", r.status_code == 200 and cid, r.text[:150])
r = c.post(f"/api/fm/conns/{cid}/test")
e = j(r).get("error", "")
# 装了 paramiko 就是真去连（连不上要老实报连接错误）；没装则是「装完就能用」
chk("sftp honest", r.status_code == 200 and not j(r)["ok"]
    and ("paramiko" in e or "connect" in e.lower() or "10061" in e), e)
r = c.post("/api/fm/conns", json={"name": "坏", "proto": "webdav", "host": "127.0.0.1", "port": 9,
                                  "tls": 0, "username": "u", "secret": "p"})
cid2 = j(r).get("id")
r = c.post(f"/api/fm/conns/{cid2}/test")
chk("webdav unreachable reported", r.status_code == 200 and not j(r)["ok"], (j(r).get("error") or "")[:60])
r = c.delete(f"/api/fm/conns/{cid}")
chk("conns delete", r.status_code == 200, r.text[:80])

# 11) 副驾只读技能
from app.ai_copilot import SKILLS  # noqa: E402
for k in ("fm.list", "fm.search", "fm.stats", "fm.plan"):
    chk(f"skill {k} registered", k in SKILLS)
r = SKILLS["fm.list"]["run"]({"path": str(ROOT)})
chk("skill fm.list runs", bool(r.get("text")), r.get("text")[:60])

print("\n== %d passed, %d failed ==" % (len(ok), len(bad)))
for b in bad:
    print(" - " + b)
shutil.rmtree(str(ROOT), ignore_errors=True)
sys.exit(1 if bad else 0)
