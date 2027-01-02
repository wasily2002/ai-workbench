"""R249：文件管理器 —— 像资源管理器一样管文件，AI 说一句先出计划再确认。

测的是「代价不对称」的那几件事，不是「接口返回 200」：
1) 删除只进回收站，目录整棵能原样搬回来；
2) 复制/移动重名不覆盖（加 (2)），且不许把目录搬进它自己里面；
3) 越界（授权根之外）一律 403；
4) AI 计划：能听懂就给出**具体步骤**，听不懂就说听懂不了，绝不猜着执行。
"""
import io
import os
from pathlib import Path

import pytest

from app import files_manage as fm
from app import fs_edit


@pytest.fixture()
def root(tmp_path, monkeypatch):
    # pytest 的 tmp_path 在 C:\...\Temp 下，而 fs_edit 把系统临时目录列为「危险根」拒写；
    # 所以这里在 D 盘另开一个临时目录（跑完删掉）。
    import shutil
    import tempfile
    base = Path(tempfile.mkdtemp(prefix="wb_r249_t_", dir="D:\\wbshots"))
    monkeypatch.setenv("WORKBENCH_FS_ROOTS", str(base))
    monkeypatch.setenv("HOME", str(base / "home"))
    monkeypatch.setattr(fs_edit, "BACKUP_DIR", base / "home" / "backup", raising=False)
    monkeypatch.setattr(fm, "TRASH_DIR", base / "home" / "trash", raising=False)
    (base / "docs").mkdir()
    (base / "docs" / "a.md").write_text("# 标题\n", encoding="utf-8")
    (base / "docs" / "b.png").write_bytes(b"\x89PNG\r\n")
    yield base
    shutil.rmtree(str(base), ignore_errors=True)


def test_list_and_breadcrumbs(root, client):
    d = client.get("/api/fm/list", params={"path": str(root / "docs")}).json()
    names = {e["name"] for e in d["entries"]}
    assert names == {"a.md", "b.png"}
    assert d["counts"]["files"] == 2
    assert [c["name"] for c in d["breadcrumbs"]][-1] == "docs"
    assert d["parent"] == str(root)


def test_mkdir_and_rename_dir(root, client):
    assert client.post("/api/fm/mkdir", json={"path": str(root), "name": "图纸"}).json()["ok"]
    p = root / "图纸"
    assert p.is_dir()
    r = client.post("/api/fm/rename", json={"path": str(p), "name": "图纸 v2"}).json()
    assert r["name"] == "图纸 v2" and (root / "图纸 v2").is_dir()
    # 重名要拦
    assert client.post("/api/fm/rename", json={"path": str(root / "图纸 v2"),
                                               "name": "docs"}).status_code == 409


def test_copy_and_move_never_overwrite(root, client):
    (root / "docs" / "a (2).md").write_text("already here", encoding="utf-8")
    d = client.post("/api/fm/copy", json={"sources": [str(root / "docs" / "a.md")],
                                          "dest_dir": str(root / "docs")}).json()
    assert (root / "docs" / "a (3).md").is_file()
    assert d["copied"][0]["to"].endswith("a (3).md")
    # 原件内容没被覆盖
    assert (root / "docs" / "a (2).md").read_text(encoding="utf-8") == "already here"

    (root / "other").mkdir()
    client.post("/api/fm/move", json={"sources": [str(root / "docs" / "b.png")],
                                      "dest_dir": str(root / "other")})
    assert not (root / "docs" / "b.png").exists() and (root / "other" / "b.png").is_file()


def test_move_into_itself_refused(root, client):
    (root / "docs" / "sub").mkdir()
    d = client.post("/api/fm/move", json={"sources": [str(root / "docs")],
                                          "dest_dir": str(root / "docs" / "sub")}).json()
    assert d["ok"] is False and "自己里面" in d["failed"][0]["error"]
    assert (root / "docs").is_dir()


def test_delete_goes_to_trash_and_restores(root, client):
    (root / "old").mkdir()
    (root / "old" / "keep.txt").write_text("keep me", encoding="utf-8")
    d = client.post("/api/fm/delete", json={"paths": [str(root / "old")]}).json()
    assert not (root / "old").exists()
    eid = d["deleted"][0]["edit_id"]
    items = client.get("/api/fm/trash").json()["items"]
    assert any(i["id"] == eid for i in items)
    r = client.post("/api/fm/restore", json={"edit_id": eid}).json()
    assert r["ok"] and (root / "old" / "keep.txt").read_text(encoding="utf-8") == "keep me"


def test_outside_roots_blocked(root, client):
    assert client.get("/api/fm/list", params={"path": "C:\\Windows"}).status_code == 403


def test_search_and_type_stats(root, client):
    hits = client.get("/api/fm/search", params={"path": str(root), "q": "a.md"}).json()["hits"]
    assert hits and hits[0]["name"] == "a.md"
    st = client.get("/api/fm/stats", params={"path": str(root)}).json()
    kinds = {b["kind"] for b in st["items"]}
    assert "图片" in kinds and "文档" in kinds
    assert st["files"] == 2


def test_upload_dedupes(root, client):
    r = client.post("/api/fm/upload", params={"dest": str(root / "docs")},
                    files={"files": ("a.md", b"new body", "text/markdown")}).json()
    assert r["ok"] and (root / "docs" / "a (2).md").read_text(encoding="utf-8") == "new body"
    assert (root / "docs" / "a.md").read_text(encoding="utf-8") == "# 标题\n"   # 原件不动


def test_zip_streams_a_real_archive(root, client):
    r = client.post("/api/fm/zip", json={"paths": [str(root / "docs" / "a.md")]})
    assert r.status_code == 200 and r.content[:2] == b"PK"
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert "a.md" in z.namelist()


# ---------------------------------------------------------------- AI 计划
def test_ai_plan_mkdir_then_run(root, client):
    d = client.post("/api/fm/ai", json={"text": "新建文件夹 归档", "scope": str(root)}).json()
    assert d["ok"] and d["steps"][0]["action"] == "mkdir"
    assert not (root / "归档").exists()          # 只出计划，不动手
    client.post("/api/fm/ai/run", json={"steps": d["steps"]})
    assert (root / "归档").is_dir()


def test_ai_plan_copy_moves_nothing_before_confirm(root, client):
    (root / "归档").mkdir()
    d = client.post("/api/fm/ai", json={"text": "把 docs/a.md 复制到 归档", "scope": str(root)}).json()
    assert d["ok"] and d["steps"][0]["action"] == "copy"
    assert not (root / "归档" / "a.md").exists()
    client.post("/api/fm/ai/run", json={"steps": d["steps"]})
    assert (root / "归档" / "a.md").is_file()


def test_ai_plan_organize_by_kind(root, client):
    (root / "整理").mkdir()
    (root / "整理" / "x.png").write_bytes(b"P")
    (root / "整理" / "y.md").write_text("m", encoding="utf-8")
    d = client.post("/api/fm/ai", json={"text": "把 整理 按类型整理", "scope": str(root)}).json()
    assert d["ok"] and d["kind"] == "organize" and d["steps"]
    client.post("/api/fm/ai/run", json={"steps": d["steps"]})
    assert (root / "整理" / "图片" / "x.png").is_file()
    assert (root / "整理" / "文档" / "y.md").is_file()


def test_ai_plan_says_so_when_it_does_not_understand(root, client):
    d = client.post("/api/fm/ai", json={"text": "今天天气不错", "scope": str(root)}).json()
    assert d["ok"] is False and d["ask"]


def test_ai_plan_refuses_unknown_file(root, client):
    d = client.post("/api/fm/ai", json={"text": "把 不存在的东西 删除", "scope": str(root)}).json()
    assert d["ok"] is False and "没找到" in d["ask"]


# ---------------------------------------------------------------- 远程位置（只存连接，不搬文件）
def test_remote_conn_crud_and_honest_failure(root, client):
    r = client.post("/api/fm/conns", json={"name": "测试机", "proto": "sftp", "host": "127.0.0.1",
                                           "username": "u", "secret": "p"}).json()
    assert r["ok"] and r["id"]
    lst = client.get("/api/fm/conns").json()
    row = next(i for i in lst["items"] if i["id"] == r["id"])
    assert row["secret_set"] is True
    assert "secret_enc" not in row and "p" not in str(row.get("secret", ""))   # 密码本身不外露
    t = client.post(f"/api/fm/conns/{r['id']}/test").json()
    assert t["ok"] is False and t["error"]      # 真连不上就老实说，不假装
    assert client.delete(f"/api/fm/conns/{r['id']}").status_code == 200
    assert not client.get("/api/fm/conns").json()["items"]


def test_remote_bad_proto_rejected(root, client):
    r = client.post("/api/fm/conns", json={"name": "x", "proto": "smb", "host": "h"})
    assert r.status_code == 400


def test_bad_password_does_not_leak_in_error(root, client):
    r = client.post("/api/fm/conns", json={"name": "x", "proto": "ftp", "host": "127.0.0.1",
                                          "port": 9, "username": "u", "secret": "topsecret"}).json()
    t = client.post(f"/api/fm/conns/{r['id']}/test").json()
    assert "topsecret" not in str(t)


# ---------------------------------------------------------------- 副驾只读技能
def test_fm_readonly_skills_registered():
    from app.ai_copilot import SKILLS
    for k in ("fm.list", "fm.search", "fm.stats", "fm.plan"):
        assert k in SKILLS
    assert SKILLS["fm.plan"]["side_effect"] is False      # 计划不许有副作用


def test_fm_list_skill_speaks_plainly(root, client):
    from app.ai_copilot import SKILLS
    r = SKILLS["fm.list"]["run"]({"path": str(root / "docs")})
    assert "2 个文件" in r["text"] and r["card"]["type"] == "list"
