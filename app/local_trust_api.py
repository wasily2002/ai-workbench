"""R251：本机信任开关（设置页里那一个）。

背景：`app/local_trust.py` 从 R242 起就只认环境变量 `WB_LOCAL_TRUST`，改一次得关掉
服务、改启动参数、再起来 —— 用户看不出这个开关存在，也不知道自己为什么"什么都看不到"。
这里把它做成一份真配置：读当前状态、在设置页一键开/关、落 `settings` 表立即生效。

口径没变：**只有回环地址**来的无会话请求才落到本机操作者账号；局域网/公网照样要登录。
所以这个开关是"给自己省登录"，不是"给外人开门"。
"""
from __future__ import annotations

from fastapi import APIRouter

from app import local_trust
from app.db import get_conn

router = APIRouter()


@router.get("/api/local-trust")
def get_trust():
    from app.local_trust import _setting
    s = _setting()
    env = local_trust.os.environ.get("WB_LOCAL_TRUST")
    return {
        "ok": True,
        "enabled": local_trust.trust_enabled(),
        "source": "setting" if s is not None else ("env" if env is not None else "default"),
        "env": env,
        "scope": "仅回环地址（127.0.0.1 / ::1）的无会话请求走本机操作者账号；局域网与公网仍需登录",
    }


@router.post("/api/local-trust")
def set_trust(body: dict):
    v = (body or {}).get("enabled")
    if v not in (True, False, 0, 1):
        return {"ok": False, "error": "enabled 只能是 true/false"}
    with get_conn() as c:
        c.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (local_trust.SETTING_KEY, "1" if v in (True, 1) else "0"))
        c.commit()
    return {"ok": True, "enabled": local_trust.trust_enabled(), "source": "setting"}
