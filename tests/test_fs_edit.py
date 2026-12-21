"""R27：本机文件编辑 —— 根目录之外写不进去、覆盖必先备份、并发冲突要拦。

这些用例刻意不测"接口能返回 200"，而是测三条硬约束：
1) 根目录外（含 `..` 穿越）一律 403；
2) 覆盖前有备份、数据库里有审计（改前改后摘要与字节数）；
3) 拿旧摘要写 → 409，不许后写覆盖先写。
"""

import os
from pathlib import Path

import pytest

from app import fs_edit
from app.db import get_conn


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_FS_ROOTS", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    fs_edit.BACKUP_DIR = tmp_path / "home" / "backup"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("# 标题\n原始内容\n", encoding="utf-8")
    return tmp_path


def test_roots_and_listing(root, client):
    r = client.get("/api/fs/roots").json()
    assert str(root) in r["roots"]
    d = client.get("/api/fs/list", params={"path": str(root)}).json()
    names = {e["name"] for e in d["entries"]}
    assert {"docs"} <= names and d["entries"][0]["dir"] is True


def test_read_returns_text_and_digest(root, client):
    p = root / "docs" / "a.md"
    d = client.get("/api/fs/read", params={"path": str(p)}).json()
    assert d["text"].startswith("# 标题") and d["encoding"] == "utf-8"
    assert d["digest"] == fs_edit.digest_bytes(p.read_bytes()) and d["editable"] is True


def test_path_traversal_and_outside_root_are_refused(root, client):
    outside = root.parent / "secret.txt"
    outside.write_text("不该被读到", encoding="utf-8")
    for bad in (str(outside), str(root / ".." / "secret.txt")):
        r = client.get("/api/fs/read", params={"path": bad})
        assert r.status_code == 403, bad
    r = client.post("/api/fs/write", json={"path": str(outside), "content": "x"})
    assert r.status_code == 403
    assert outside.read_text(encoding="utf-8") == "不该被读到", "根目录外的文件被改了"


def test_write_backs_up_and_audits(root, client):
    p = root / "docs" / "a.md"
    old = p.read_bytes()
    d = client.post("/api/fs/write", json={"path": str(p), "content": "# 标题\n改过的内容\n"}).json()
    assert d["created"] is False and d["previous_digest"] == fs_edit.digest_bytes(old)
    assert d["digest"] != d["previous_digest"]
    assert d["backup"] and Path(d["backup"]).read_bytes() == old, "备份不是改前内容"
    rows = client.get("/api/fs/history", params={"path": str(p)}).json()["edits"]
    assert rows and rows[0]["bytes_before"] == len(old) and rows[0]["bytes_after"] == d["bytes"]
    assert rows[0]["actor"] == "workbench"


def test_stale_digest_is_a_conflict_not_an_overwrite(root, client):
    p = root / "docs" / "a.md"
    stale = client.get("/api/fs/read", params={"path": str(p)}).json()["digest"]
    client.post("/api/fs/write", json={"path": str(p), "content": "别人先写的", "expect_digest": stale})
    r = client.post("/api/fs/write", json={"path": str(p), "content": "我后写的", "expect_digest": stale})
    assert r.status_code == 409
    assert p.read_text(encoding="utf-8") == "别人先写的"


def test_binary_is_read_only(root, client):
    b = root / "blob.bin"
    b.write_bytes(b"\x00\x01\x02binary")
    assert client.get("/api/fs/read", params={"path": str(b)}).status_code == 415
    assert client.post("/api/fs/write", json={"path": str(b), "content": "text"}).status_code == 415


def test_create_new_file_and_mkdir(root, client):
    d = client.post("/api/fs/write", json={"path": str(root / "new" / "n.md"), "content": "hi"}).json()
    assert d["created"] is True and (root / "new" / "n.md").read_text(encoding="utf-8") == "hi"
    assert client.post("/api/fs/mkdir", json={"path": str(root / "sub" / "deep")}).json()["ok"] is True
    assert (root / "sub" / "deep").is_dir()


def test_copilot_file_write_requires_confirmation(root, client):
    from app import ai_copilot
    p = str(root / "docs" / "a.md")
    calls = ai_copilot.plan(f"把 {p} 改成 hello")
    assert calls and calls[0]["tool"] == "file.write" and calls[0]["args"]["content"] == "hello"
    evs = list(ai_copilot.respond_events(1, f"把 {p} 改成 hello", confirm=False))
    assert any(e["type"] == "pending" for e in evs)
    assert Path(p).read_text(encoding="utf-8").startswith("# 标题"), "没确认就改了文件"


def test_stats_counts_distinct_files(root, client):
    client.post("/api/fs/write", json={"path": str(root / "docs" / "a.md"), "content": "1"})
    client.post("/api/fs/write", json={"path": str(root / "docs" / "a.md"), "content": "2"})
    s = client.get("/api/fs/roots").json()["stats"]
    assert s["edits"] >= 2 and s["files_touched"] >= 1
