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


def trust_enabled() -> bool:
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
