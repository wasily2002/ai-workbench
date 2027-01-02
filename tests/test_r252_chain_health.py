# -*- coding: utf-8 -*-
"""R252：接口"整片没挂上"必须看得见。

现象来源：用户打开「门牌号链」，页面只会说「链数据读取失败：Not Found」——那是 FastAPI
对**不存在的路由**的默认回复，真实原因是进程启动时 `app/*_api` 没加载成功，或者跑的是旧版进程。
修法两条：
  1. 健康检查把没挂上的模块名（`routers_failed`）与降级原因列出来（`app/main.py`）；
  2. 链页遇到 `/api/chain/*` 404 时给一句人话 + 下一步动作（`hud/js/chain3d.js`）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_health_reports_router_failures(client):
    j = client.get("/api/health").json()
    assert "routers_failed" in j, "健康检查没有 routers_failed 字段"
    assert j["routers_failed"] == [], j["routers_failed"]
    assert j["schema_ok"] is True


def test_chain_routes_are_mounted(client):
    """链路由必须真的挂上 —— 这是用户报的那个错的正解。"""
    for path in ("/api/chain/stats", "/api/chain/blocks", "/api/chain/validators"):
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code)
        assert r.json() is not None


def test_chain_page_explains_missing_route():
    src = open(os.path.join(ROOT, "hud", "js", "chain3d.js"), encoding="utf-8").read()
    assert "链接口没挂上" in src, "链页对 404 仍然只会吐 Not Found"
    assert re.search(r"routers_failed", src), "链页没有指向 /api/health 的自查入口"
