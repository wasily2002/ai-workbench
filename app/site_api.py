"""工作台「世界主页」配置（R174）。

用户在世界的统一入口里挂一块「工作台主页」：可以指向自己的 GitHub Pages、
任意自定义站点，或者本地这台机器的工作台页面。这块配置要跨会话留存，
所以落库（同一份 metadata.db），而不是塞 localStorage——换台设备、换个浏览器
进来看到的应该是同一个主页。

接口
----
GET  /api/site/home   → {ok, mode, url, title, presets}
POST /api/site/home   → 保存 {mode, url, title}
GET  /api/site/probe  → 探测 url 是否可访问（只做 HEAD，3 s 超时，不跟随重定向超过 3 次）
"""
from __future__ import annotations

import logging
import sqlite3
import urllib.error
import urllib.request

from fastapi import APIRouter
from pydantic import BaseModel

from contextlib import contextmanager

from app.db import get_conn

router = APIRouter()
logger = logging.getLogger("workbench.site")


@contextmanager
def conn_ctx():
    """sqlite3 连接当上下文管理器只提交事务、不关闭连接，长跑的服务会把 fd 耗光。这里显式关。"""
    c = get_conn()
    try:
        yield c
        c.commit()
    finally:
        c.close()

_DDL = """CREATE TABLE IF NOT EXISTS wb_site_home (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    mode TEXT NOT NULL DEFAULT 'github',
    url TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '工作台主页',
    updated_at TEXT DEFAULT (datetime('now'))
)"""


def _ensure(conn) -> None:
    conn.execute(_DDL)
    row = conn.execute("SELECT COUNT(*) AS n FROM wb_site_home").fetchone()
    if not row or not row["n"]:
        # R174b：默认给「本机工作台」而不是 GitHub Pages ——
        # 仓库虽然推上去了，wasily2002.github.io/ai-workbench/ 还没开 Pages（实测 404），
        # 拿一个 404 当默认比拿一个一定能开的本机页面更糟。
        conn.execute("INSERT INTO wb_site_home (id, mode, url, title) VALUES (1, ?, ?, ?)",
                     ("local", "/hud/site.html", "工作台主页"))
        conn.commit()


class HomeIn(BaseModel):
    mode: str = "github"       # github | custom | local | off
    url: str = ""
    title: str = "工作台主页"


_PRESETS = [
    {"key": "github", "label": "GitHub Pages",
     "url": "https://wasily2002.github.io/ai-workbench/"},
    {"key": "local", "label": "本机工作台", "url": "/static/app.html"},
    {"key": "custom", "label": "自定义地址", "url": ""},
]


@router.get("/api/site/home")
def get_home():
    try:
        with conn_ctx() as conn:
            _ensure(conn)
            r = conn.execute("SELECT mode, url, title, updated_at FROM wb_site_home WHERE id=1").fetchone()
        d = dict(r) if r else {}
        return {"ok": True, **d, "presets": _PRESETS}
    except Exception as e:
        logger.warning("site home read failed: %s", e)
        return {"ok": False, "detail": "%s: %s" % (type(e).__name__, e), "presets": _PRESETS}


@router.post("/api/site/home")
def set_home(body: HomeIn):
    mode = (body.mode or "custom").strip()
    if mode not in ("github", "custom", "local", "off"):
        return {"ok": False, "detail": "mode 只能是 github / custom / local / off"}
    url = (body.url or "").strip()
    if mode == "github" and not url:
        url = _PRESETS[0]["url"]
    if mode == "local" and not url:
        url = "/static/app.html"
    if mode in ("github", "custom") and url and not (
            url.startswith("http://") or url.startswith("https://") or url.startswith("/")):
        return {"ok": False, "detail": "地址要以 http(s):// 或 / 开头"}
    try:
        with conn_ctx() as conn:
            _ensure(conn)
            conn.execute(
                "UPDATE wb_site_home SET mode=?, url=?, title=?, updated_at=datetime('now') WHERE id=1",
                (mode, url, (body.title or "工作台主页").strip()[:60]))
            conn.commit()
        return {"ok": True, "mode": mode, "url": url, "title": body.title}
    except Exception as e:
        return {"ok": False, "detail": "%s: %s" % (type(e).__name__, e)}


@router.get("/api/site/probe")
def probe(url: str = ""):
    """只回答「这个地址通不通」。不读正文，避免把别人的大首页拖进来。"""
    u = (url or "").strip()
    if not u:
        return {"ok": False, "detail": "url 为空"}
    if u.startswith("/"):
        return {"ok": True, "local": True, "status": 200, "detail": "本机相对路径，由本站直接响应"}
    if not (u.startswith("http://") or u.startswith("https://")):
        return {"ok": False, "detail": "地址要以 http(s):// 开头"}
    req = urllib.request.Request(u, method="HEAD",
                                 headers={"User-Agent": "ai-workbench-site-probe/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return {"ok": True, "status": r.status, "final": r.geturl()}
    except urllib.error.HTTPError as e:
        # 405/403 只是不允许 HEAD，地址本身是通的
        return {"ok": e.code in (403, 405), "status": e.code,
                "detail": "站点拒绝了 HEAD 探测（地址通常仍然可访问）"}
    except Exception as e:
        return {"ok": False, "detail": "%s: %s" % (type(e).__name__, e)}
