# -*- coding: utf-8 -*-
"""R263：邮箱附件里的 .xls（Excel 97-2003）也要能直接看 —— 以前只会说「没装解析器」。

样本 `tests/fixtures/xls_sample.xls` 由 `scripts/make_r263_xls_fixture.py` 生成
（生成需要 xlwt，跑测试不需要）。
"""
from __future__ import annotations

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import mail_att_view, mail_client  # noqa: E402
from app.db import get_conn  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "xls_sample.xls")


def _att(tmp_path, monkeypatch, name, src=None, data=None):
    d = tmp_path / "mail_atts" / "771001"
    d.mkdir(parents=True, exist_ok=True)
    p = d / ("00-" + name)
    if src:
        shutil.copy(src, p)
    else:
        p.write_bytes(data)
    monkeypatch.setattr(mail_client, "HOME", tmp_path)
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
            (771001, name, "application/vnd.ms-excel", p.stat().st_size, str(p)))
        rid = cur.lastrowid
        c.commit()
    return rid, p


def test_xls_is_readable_as_sheets(tmp_path, monkeypatch):
    att, _ = _att(tmp_path, monkeypatch, "工序卡.xls", src=FIXTURE)
    v = mail_att_view.view(att)
    assert v["ok"] is True and v["kind"] == "sheet", v
    names = [s["name"] for s in v["sheets"]]
    assert names == ["工序卡", "合计"], names
    first = v["sheets"][0]
    assert first["rows"][0] == ["工序", "设备", "工时(min)", "刀具"]
    assert first["rows"][1][0] == "下料" and first["n_cols"] == 4
    # 数字格不能变成 6.5 / 14.2 之外的东西（xlrd 给 float，_cell 转字符串）
    assert first["rows"][1][2].startswith("6.5")
    assert v["sheets"][1]["rows"][1] == ["合计（未税）", "9740.0"]


def test_broken_xls_reports_parse_failed_not_a_json_dump(tmp_path, monkeypatch):
    att, _ = _att(tmp_path, monkeypatch, "坏的.xls", data=b"not really a workbook")
    v = mail_att_view.view(att)
    assert v["ok"] is False and v["error"] == "parse_failed", v
    assert "解析失败" in v["hint"]


def test_old_excel_hint_is_gone(tmp_path, monkeypatch):
    """.xls 已经能读了，不许再回「没装 xlrd 解析器，另存为 xlsx」那套话。"""
    att, _ = _att(tmp_path, monkeypatch, "工序卡.xls", src=FIXTURE)
    v = mail_att_view.view(att)
    assert v.get("error") != "old_excel"
