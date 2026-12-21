"""R36：编辑器补齐"一个真编辑器该有的动作"。

R35 巡检把文件编辑列为 P0：只能读一个、写一个，没有删除/改名/移动，
副驾连一句「读一下 README.md」都执行不了（槽位只认盘符路径）。

这里测的是行为，不是 200：
1) 改名 / 移动 / 删除（软删进回收站）/ 撤销恢复，且目标已存在时必须拒绝；
2) 裸文件名能被找到并打开，重名时老实报 ambiguous 而不是随便挑一个；
3) 副驾与槽位共用同一条解析路径。
"""

import json
import os

import pytest

from app import ai_copilot, evolve, fs_edit


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_FS_ROOTS", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    fs_edit.BACKUP_DIR = tmp_path / "home" / "backup"
    fs_edit.TRASH_DIR = tmp_path / "home" / "trash"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("# 标题\n原始内容\n", encoding="utf-8")
    (tmp_path / "docs" / "notes.md").write_text("笔记\n", encoding="utf-8")
    (tmp_path / "other").mkdir()
    return tmp_path


def test_rename_keeps_content_and_refuses_existing(root):
    p = root / "docs" / "a.md"
    d = fs_edit.rename(str(p), "b.md")
    assert d["name"] == "b.md"
    assert (root / "docs" / "b.md").read_text(encoding="utf-8").startswith("# 标题")
    assert not p.exists()
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.rename(str(root / "docs" / "b.md"), "notes.md")
    assert e.value.code == "exists", "目标已存在必须拒绝，不能静默覆盖"
    assert (root / "docs" / "notes.md").read_text(encoding="utf-8") == "笔记\n"


def test_rename_rejects_path_characters_and_dirs(root):
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.rename(str(root / "docs" / "a.md"), "../逃逸.md")
    assert e.value.code == "bad_name"
    with pytest.raises(fs_edit.FsError) as e2:
        fs_edit.rename(str(root / "docs"), "x")
    assert e2.value.code == "is_a_dir"


def test_move_between_dirs_inside_roots(root):
    d = fs_edit.move(str(root / "docs" / "a.md"), str(root / "other"))
    assert d["path"].endswith("a.md")
    assert (root / "other" / "a.md").exists()
    (root / "docs" / "a.md").write_text("新的一份\n", encoding="utf-8")
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.move(str(root / "other" / "a.md"), str(root / "docs"))
    assert e.value.code == "exists", "同名目标已在就不能覆盖"
    assert (root / "docs" / "a.md").read_text(encoding="utf-8") == "新的一份\n"


def test_delete_is_soft_and_restorable(root):
    p = root / "docs" / "a.md"
    body = p.read_text(encoding="utf-8")
    d = fs_edit.delete(str(p))
    assert not p.exists() and os.path.exists(d["trash"]), "删除要真的移走"
    assert fs_edit.restore(d["edit_id"])["ok"] is True
    assert p.read_text(encoding="utf-8") == body, "撤销后内容要一模一样"
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.restore(d["edit_id"])          # 回收站里已经没有了
    assert e.value.code == "not_found"


def test_restore_refuses_when_target_taken(root):
    p = root / "docs" / "a.md"
    d = fs_edit.delete(str(p))
    p.write_text("别人新建的同名文件\n", encoding="utf-8")
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.restore(d["edit_id"])
    assert e.value.code == "exists"


def test_find_by_bare_name_and_ambiguity(root):
    hits = fs_edit.find("notes")
    assert hits and hits[0]["name"] == "notes.md" and hits[0]["exact"] is False
    assert str(fs_edit.resolve_lenient("notes.md")) == str(root / "docs" / "notes.md")
    (root / "other" / "notes.md").write_text("另一份\n", encoding="utf-8")
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.resolve_lenient("notes.md")
    assert e.value.code == "ambiguous", "重名要报出来让人选，不能猜"


def test_wrong_relative_path_falls_back_to_name(root):
    """模型常把路径写成 `docs/README.md` 或 `sub/a.md`；写错目录不该等于读不到。"""
    assert fs_edit.resolve_lenient("不对的目录/notes.md") == root / "docs" / "notes.md"
    assert fs_edit.resolve_lenient("notes.md") == root / "docs" / "notes.md"
    with pytest.raises(fs_edit.FsError) as e:
        fs_edit.resolve_lenient("哪里都没有/x.md")
    assert e.value.code == "not_found"


def test_copilot_reads_by_bare_filename(root):
    r = ai_copilot.run_one(0, {"tool": "file.read", "args": {"path": "a.md"}})
    blob = r["text"] + json.dumps(r.get("card") or {}, ensure_ascii=False)
    assert r["ok"] is True and "原始内容" in blob, "裸文件名要能真的读出内容"


def test_copilot_write_creates_missing_name_in_first_root(root):
    r = ai_copilot.run_one(0, {"tool": "file.write",
                               "args": {"path": "fresh.md", "content": "新的一行\n"}})
    assert r["ok"] is True
    assert (root / "fresh.md").read_text(encoding="utf-8") == "新的一行\n"


def test_slot_accepts_bare_filename():
    assert evolve.slotify("写进 notes.md", "file.write")["args"] == {"path": "notes.md"}
    got = evolve.slotify("读一下 README.md", "file.read")
    assert got and got["template"] == "读一下 @"


def test_fs_api_ops_roundtrip(root, client):
    p = str(root / "docs" / "a.md")
    r = client.post("/api/fs/rename", json={"path": p, "name": "c.md"})
    assert r.status_code == 200 and r.json()["name"] == "c.md"
    p2 = str(root / "docs" / "c.md")
    assert client.post("/api/fs/move", json={"path": p2, "dest_dir": str(root / "other")}).status_code == 200
    d = client.post("/api/fs/delete", json={"path": str(root / "other" / "c.md")}).json()
    assert client.post("/api/fs/restore", json={"edit_id": d["edit_id"]}).status_code == 200
    assert client.get("/api/fs/find", params={"name": "c.md"}).json()["hits"]
    assert client.post("/api/fs/delete", json={"path": str(root / "docs")}).status_code == 400
