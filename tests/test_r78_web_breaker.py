# -*- coding: utf-8 -*-
"""R78 断网熔断：一次失败不该让后面每一问都白等 6 s。"""
import os
import tempfile

import pytest

os.environ.setdefault("COGNITION_DB", os.path.join(tempfile.gettempdir(), "cg-test-r78b.db"))
os.environ["COGNITION_KEY"] = os.path.join(tempfile.gettempdir(), "cg-test-r78b.key")
os.environ["COGNITION_WEB"] = "0"          # 默认离线，测熔断时单独打开

from app import cognition as cg  # noqa: E402


@pytest.fixture(autouse=True)
def _reset():
    cg._WEB_DOWN["until"] = 0.0
    yield
    cg._WEB_DOWN["until"] = 0.0


class _Boom:
    name = "boom"

    def search(self, query, k=3):
        raise TimeoutError("ConnectTimeout")


def test_mark_down_blocks_provider(monkeypatch):
    monkeypatch.setenv("COGNITION_WEB", "1")
    assert cg._web_down_left() == 0
    assert isinstance(cg._provider(), cg.WebProvider)
    cg._web_mark_down(60)
    assert cg._web_down_left() > 0
    assert isinstance(cg._provider(), cg.NullProvider), "熔断期内必须直接不发请求"


def test_lookup_trips_breaker_and_reports_cooling(monkeypatch):
    monkeypatch.setenv("COGNITION_WEB", "1")
    monkeypatch.setattr(cg, "_provider", lambda: _Boom())
    got = cg.lookup("这条路有多长", budget=3, allow_web=True)
    assert "web:error" in got["tiers"] and got["web_error"]
    assert cg._web_down_left() > 0, "报错就要熔断"

    monkeypatch.setattr(cg, "_provider", lambda: cg.WebProvider())
    got2 = cg.lookup("这条路有多长", budget=3, allow_web=True)
    assert "web:cooling" in got2["tiers"], "熔断中要显式说明没查，而不是让你以为查了没结果"
    assert got2["web_error"] == ""


def test_offline_env_never_trips(monkeypatch):
    monkeypatch.setenv("COGNITION_WEB", "0")
    got = cg.lookup("这条路有多长", budget=3, allow_web=True)
    assert "web:offline" in got["tiers"]
    assert cg._web_down_left() == 0
