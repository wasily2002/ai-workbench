# -*- coding: utf-8 -*-
"""R254：汇率接真实源。

三条底线：
1. 真实源写成 `live:*` 的今日汇率行，`as_of` 用提供方公布的报价日；
2. **手工改过的行不被自动刷新覆盖**（财务手工校正优先）；
3. 拉不到就是 `ok:false` + 错误原文，界面上必须能看出「哪些还在用演示值」。
"""
import json
import os

from app import fx, fx_source
from app.db import get_conn


def _snap(as_of="2030-01-02"):
    return {"ok": True, "provider": "test-source", "as_of": as_of,
            "fetched_at": fx_source._now(), "error": None,
            "per_cny": {"USD": 0.125, "EUR": 0.1}}   # 1 CNY = 0.125 USD → 1 USD = 8 CNY


def test_apply_writes_inverse_rate_and_source():
    n = fx_source.apply(_snap(as_of="2031-03-04"))
    assert n >= 2
    r = fx.get_rate("USD", "CNY", "2031-03-04")
    assert abs(r["rate"] - 8.0) < 1e-9, r
    assert r["source"] == "live:test-source"
    assert r["as_of"] == "2031-03-04"


def test_apply_does_not_overwrite_manual_rate():
    fx.set_rate("USD", "CNY", 7.5, "2031-05-06", source="manual")
    fx_source.apply(_snap(as_of="2031-05-06"))
    r = fx.get_rate("USD", "CNY", "2031-05-06")
    assert abs(r["rate"] - 7.5) < 1e-9, "自动刷新把手工汇率覆盖了"
    assert r["source"] == "manual"


def test_status_flags_seed_rows_as_demo():
    fx.set_rate("GBP", "CNY", 9.1, "2032-01-01", source="seed:2032-01-01")
    st = fx_source.status()
    assert "GBP" in st["seeded"]
    assert st["is_demo"] is True


def test_fetch_falls_back_to_second_provider(monkeypatch):
    calls = []

    def fake(url):
        calls.append(url)
        if "er-api" in url:
            raise OSError("blocked")
        return {"date": "2031-07-08", "cny": {"usd": 0.2, "eur": 0.1}}

    snap = fx_source.fetch_once.__globals__["_http_json"]
    monkeypatch.setattr(fx_source, "_http_json", fake)
    out = fx_source.fetch_once()
    assert out["ok"] is True
    assert out["provider"] == "currency-api"
    assert out["as_of"] == "2031-07-08"
    assert len(calls) == 2
    assert snap is not None


def test_status_reports_error_when_both_providers_fail(monkeypatch):
    def boom(url):
        raise OSError("no network")

    monkeypatch.setattr(fx_source, "_http_json", boom)
    st = fx_source.refresh(force=True)
    assert st["ok"] is False
    assert "no network" in (st["error"] or "")


def test_api_exposes_live_status(client):
    j = client.get("/api/finance/fx/live").json()
    for k in ("ok", "provider", "as_of", "is_demo", "seeded", "live", "missing", "providers"):
        assert k in j, k
    assert j["ttl_hours"] == fx_source.TTL_HOURS


def test_frontend_shows_source_and_demo_badge():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "hud", "finance.html"), encoding="utf-8").read()
    assert "fxLivePill" in src and "立即拉取真实汇率" in src
    assert "演示值" in src, "来源列没把演示值标出来"
    assert "/api/finance/fx/live" in src and "/api/finance/fx/refresh" in src
