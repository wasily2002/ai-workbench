# -*- coding: utf-8 -*-
"""R261：邮箱附件「直接看」——xlsx/csv 拆成表格、图片走 raw、文件真丢了给人话而不是 JSON。"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import mail_att_view, mail_client  # noqa: E402
from app.db import get_conn  # noqa: E402


def _tmp_att(tmp_path, name, data: bytes, msg_id=991001):
    d = tmp_path / "mail_atts" / str(msg_id)
    d.mkdir(parents=True, exist_ok=True)
    p = d / ("00-" + name)
    p.write_bytes(data)
    return p, msg_id


def test_csv_becomes_table(tmp_path, monkeypatch):
    p, msg_id = _tmp_att(tmp_path, "工序卡.csv", "工序,设备\n下料,带锯床\n".encode("utf-8"))
    monkeypatch.setattr(mail_client, "HOME", tmp_path)
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
            (msg_id, "工序卡.csv", "text/csv", p.stat().st_size, str(p)),
        )
        att_id = cur.lastrowid
        c.commit()
    v = mail_att_view.view(att_id)
    assert v["ok"] is True and v["kind"] == "sheet"
    assert v["sheets"][0]["rows"][0] == ["工序", "设备"]
    assert v["sheets"][0]["n_cols"] == 2


def test_image_is_raw_inline(tmp_path, monkeypatch):
    png = (b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    p, msg_id = _tmp_att(tmp_path, "logo.png", png)
    monkeypatch.setattr(mail_client, "HOME", tmp_path)
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
            (msg_id, "logo.png", "image/png", len(png), str(p)),
        )
        att_id = cur.lastrowid
        c.commit()
    v = mail_att_view.view(att_id)
    assert v["ok"] is True and v["kind"] == "raw" and v["raw_kind"] == "image"


def test_stale_path_healed_to_current_workspace(tmp_path, monkeypatch):
    """库里的绝对路径指着旧工作目录（C 盘）时，工作目录搬家后要能按 msg_id 找回来。"""
    p, msg_id = _tmp_att(tmp_path, "a.txt", b"hello")
    stale = str(tmp_path / "old-home" / "mail_atts" / str(msg_id) / p.name)
    monkeypatch.setattr(mail_client, "HOME", tmp_path)
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
            (msg_id, "a.txt", "text/plain", 5, stale),
        )
        att_id = cur.lastrowid
        c.commit()
    v = mail_att_view.view(att_id)
    assert v["ok"] is True and v["kind"] == "text"
    with get_conn() as c:
        row = c.execute("SELECT path FROM mail_atts WHERE id=?", (att_id,)).fetchone()
    assert row["path"] == str(p)          # 顺手改了库，下次不用再找


def test_really_gone_gives_human_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(mail_client, "HOME", tmp_path)
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
            (991777, "没了.xlsx", "application/vnd.ms-excel", 1, str(tmp_path / "nowhere" / "没了.xlsx")),
        )
        att_id = cur.lastrowid
        c.commit()
    v = mail_att_view.view(att_id)
    assert v["ok"] is False and v["error"] == "file_gone"
    assert "补拉附件" in v["hint"]      # 前端 pviewErr 就是按这句提示给人话卡片


def test_repair_paths_is_idempotent(tmp_path, monkeypatch):
    p, msg_id = _tmp_att(tmp_path, "b.txt", b"x")
    monkeypatch.setattr(mail_client, "HOME", tmp_path)
    with get_conn() as c:
        c.execute(
            "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
            (msg_id, "b.txt", "text/plain", 1, str(tmp_path / "old" / "mail_atts" / str(msg_id) / p.name)),
        )
        c.commit()
    assert mail_client.repair_att_paths() >= 1
    assert mail_client.repair_att_paths() == 0
