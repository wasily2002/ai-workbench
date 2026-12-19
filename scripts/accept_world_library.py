"""v4.0 世界图书馆验收（规格第 6 节，脚本化）。"""
import os
import tempfile
import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.db import apply_migrations, get_conn

apply_migrations(verbose=False)
c = TestClient(app)

# 1) 注册 → 自动默认图书馆世界
u = f"u_{uuid.uuid4().hex[:6]}"
r = c.post("/api/auth/register", json={"username": u, "password": "pass1234"})
assert r.status_code == 200, r.text
tid = r.json().get("tenant_id")
login = c.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()
h = {"Authorization": f"Bearer {login['token']}"}
wid = None
worlds = c.get("/api/worlds", headers=h).json()
lib = [w for w in worlds if w.get("is_default_library")]
assert len(lib) == 1, worlds
wid = lib[0]["world_id"]
print("1) default library:", wid, "tenant:", tid)

# 2) 导入文件 → 自动进入默认图书馆
p = tempfile.mktemp(suffix=".md")
with open(p, "w", encoding="utf-8") as f:
    f.write("# 测试文档\n这是一段用于世界图书馆测试的内容，关键词：紫色彗星。\n")
imp = c.post("/api/files/import", json={"path": p, "source_type": "test", "tenant_id": tid},
             headers=h).json()
assert imp.get("ok"), imp
fid = imp["file_id"]
print("2) import:", fid, "world_ref:", imp.get("world_id"))
files = c.get(f"/api/worlds/{wid}/library/files", headers=h).json()
assert any(f["id"] == fid for f in files), files

# 3) 世界内搜索 / 问答
sr = c.post(f"/api/worlds/{wid}/library/search", json={"query": "紫色彗星"}, headers=h).json()
print("3) search hits:", len(sr["hits"]))
assert sr["hits"], sr
ar = c.post(f"/api/worlds/{wid}/library/ask", json={"query": "测试文档讲了什么"}, headers=h).json()
print("3) ask:", str(ar.get("answer"))[:60].replace("\n", " "), "| sources:", len(ar.get("sources", [])))
assert ar.get("world_id") == wid and "answer" in ar, ar

# 3.5) overview + 默认图书馆入口
ov = c.get(f"/api/worlds/{wid}/library", headers=h).json()
print("3.5) overview stats:", ov["stats"], "settings.kind:", ov["settings"].get("kind"),
      "is_default:", ov["settings"].get("is_default_library"))
dflt = c.get("/api/library/default", headers={**h, "X-Tenant-Id": tid}).json()
assert dflt["world_id"] == wid, dflt
print("3.5) /api/library/default ->", dflt["world_id"], dflt["url"])

# 4) 移出世界不删文件
dm = c.delete(f"/api/worlds/{wid}/library/files/{fid}", headers=h).json()
assert dm["removed"], dm
with get_conn() as conn:
    alive = conn.execute("SELECT id FROM files WHERE id=?", (fid,)).fetchone()
    ref = conn.execute("SELECT id FROM world_file_refs WHERE world_id=? AND file_id=?",
                       (wid, fid)).fetchone()
assert alive is not None and ref is None
print("4) remove ok, file still exists:", alive["id"])

# 5) Fork 复制引用（加回文件后 fork）
c.post(f"/api/worlds/{wid}/library/files", json={"file_id": fid}, headers=h)
fk = c.post(f"/api/worlds/{wid}/fork", json={"name": "我的图书馆 (fork)"}, headers=h).json()
child = fk["world_id"]
with get_conn() as conn:
    n = conn.execute("SELECT COUNT(*) c FROM world_file_refs WHERE world_id=?", (child,)).fetchone()["c"]
print("5) fork:", child, "refs copied:", n)
assert n >= 1

# 6) 清理：删世界引用/世界/文件/用户（保持库干净）
with get_conn() as conn:
    conn.execute("DELETE FROM world_file_refs WHERE world_id IN (?,?)", (wid, child))
    conn.execute("DELETE FROM world_library_settings WHERE world_id IN (?,?)", (wid, child))
    conn.execute("DELETE FROM world_events WHERE world_id IN (?,?)", (wid, child))
    conn.execute("DELETE FROM world_members WHERE world_id IN (?,?)", (wid, child))
    conn.execute("DELETE FROM fork_records WHERE parent_world_id=? OR child_world_id=?", (wid, child))
    conn.execute("DELETE FROM worlds WHERE world_id IN (?,?)", (wid, child))
    conn.execute("DELETE FROM files WHERE id=?", (fid,))
    conn.execute("DELETE FROM file_versions WHERE file_id=?", (fid,))
    conn.execute("DELETE FROM chunks WHERE file_id=?", (fid,))
    conn.execute("DELETE FROM file_tags WHERE file_id=?", (fid,))
    conn.execute("DELETE FROM user_sessions WHERE user_id=(SELECT id FROM users WHERE username=?)", (u,))
    conn.execute("DELETE FROM user_roles WHERE user_id=(SELECT id FROM users WHERE username=?)", (u,))
    conn.execute("DELETE FROM tenant_members WHERE user_id=(SELECT id FROM users WHERE username=?)", (u,))
    conn.execute("DELETE FROM user_tenant_context WHERE user_id=(SELECT id FROM users WHERE username=?)", (u,))
    conn.execute("DELETE FROM users WHERE username=?", (u,))
    conn.execute("DELETE FROM tenants WHERE id=?", (tid,))
    conn.execute("DELETE FROM subscriptions WHERE tenant_id=?", (tid,))
    conn.commit()
try:
    os.remove(p)
except OSError:
    pass
print("world library ok")
