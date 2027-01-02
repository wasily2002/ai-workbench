"""本机信任（R242）。

这台机器上跑的是用户自己的单机工作台：链节点、插件市场、邮箱都长在本机，
操作者就是本机主人。以前这些写接口一律 `login_required`，结果是链页全灰、
插件市场一片空白 —— 用户看到的就是「什么都看不到」。

口径：**只有回环地址来的请求**在没有会话时才落到固定的本地账号 `local`；
局域网/公网来的请求照样要登录。要临时关掉本地信任，启动时设 `WB_LOCAL_TRUST=0`。
"""
from __future__ import annotations

import os

from fastapi import Request

from app.db import get_conn

LOCAL_USERNAME = "local"
LOOPBACK = ("127.0.0.1", "::1", "localhost", "testclient")
SETTING_KEY = "local_trust.enabled"   # R251：设置页能改的那个开关（settings 表里存 "1"/"0"）


def _setting():
    """设置页的开关值；没设过（或库还没建好）就回 None，交给环境变量兜底。"""
    try:
        from app.db import get_conn
        with get_conn() as c:
            r = c.execute("SELECT value FROM settings WHERE key=?", (SETTING_KEY,)).fetchone()
        if r and r[0] in ("0", "1"):
            return r[0] == "1"
    except Exception:
        return None
    return None


def trust_enabled() -> bool:
    """开关优先级：设置页（settings 表）> 环境变量 `WB_LOCAL_TRUST` > 默认开。

    以前只有环境变量，改一次得重启进程；R251 起在「设置」里点一下就落库立即生效，
    环境变量仍然是"最后兜底"——没在界面上动过的时候，`WB_LOCAL_TRUST=0` 照样能关。
    """
    s = _setting()
    if s is not None:
        return s
    return os.environ.get("WB_LOCAL_TRUST", "1") != "0"


def is_loopback(request: Request | None) -> bool:
    try:
        host = (request.client.host or "") if (request and request.client) else ""
    except Exception:
        host = ""
    return host in LOOPBACK or host.startswith("127.")


def local_owner_id() -> int:
    """本机操作者账号：一次创建，之后一直是同一行。"""
    with get_conn() as c:
        r = c.execute("SELECT id FROM users WHERE username=?", (LOCAL_USERNAME,)).fetchone()
        if r:
            return int(r["id"])
        cur = c.execute("INSERT INTO users(username,password_hash,display_name) "
                        "VALUES(?,'!','本机操作者')", (LOCAL_USERNAME,))
        c.commit()
        return int(cur.lastrowid)
