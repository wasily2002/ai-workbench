"""P2：插件沙箱测试（静态校验 / 子进程执行 / 超时击杀 / 网络门禁）。"""
import os
import sys
import textwrap

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import plugin_sandbox as sb  # noqa: E402


def _write(tmp_path, name, src):
    p = tmp_path / name
    p.write_text(textwrap.dedent(src), encoding="utf-8")
    return str(p)


def test_validate_rejects_banned(tmp_path):
    bad = _write(tmp_path, "bad.py", """
        import sqlite3
        def on_tick(world_id, now, config, ctx):
            eval("1")
            return {"events": []}
    """)
    errs = sb.validate_source(bad)
    assert any("banned_import:sqlite3" in e for e in errs)
    assert any("banned_call:eval" in e for e in errs)


def test_validate_rejects_app_db(tmp_path):
    bad = _write(tmp_path, "bad2.py", """
        from app.db import get_conn
        def on_tick(w, n, c, ctx): return {}
    """)
    assert sb.validate_source(bad)


def test_run_on_tick_builtin_ok():
    entry = os.path.join(ROOT, "app", "builtin_plugins", "sim_clock.py")
    res = sb.run_on_tick(entry, "w_test", "2026-12-19T00:00:00+00:00",
                         {"tick_seconds": 30}, tick_no=7, timeout=20)
    assert res["ok"], res
    assert res["result"]["tick"] == 7
    assert res["events"][0]["event_type"] == "clock_tick"
    assert res["events"][0]["payload"]["tick_seconds"] == 30


def test_run_on_tick_timeout_killed(tmp_path):
    slow = _write(tmp_path, "slow.py", """
        import time
        def on_tick(world_id, now, config, ctx):
            time.sleep(6)
            return {"events": [{"event_type": "late", "payload": {}}]}
    """)
    res = sb.run_on_tick(slow, "w_test", "now", {}, timeout=1)
    assert res["ok"] is False
    assert res["timed_out"] is True
    assert res["error"] == "timeout"


def test_run_on_tick_net_gate(tmp_path):
    ok = _write(tmp_path, "net.py", """
        def on_tick(world_id, now, config, ctx):
            return {"events": []}
    """)
    res = sb.run_on_tick(ok, "w", "now", {"net_outbound": True}, timeout=10,
                         allowed_net=False)
    assert res["ok"] is False
    assert "net:outbound" in res["error"]


def test_run_on_tick_banned_source_blocked(tmp_path):
    bad = _write(tmp_path, "bad3.py", """
        import subprocess
        def on_tick(w, n, c, ctx): return {}
    """)
    res = sb.run_on_tick(bad, "w", "now")
    assert res["ok"] is False and res["error"].startswith("banned_api")
