"""R248：界面偏好（很小的一块，但也是一份真配置）。

现在只有一项 `landing`：直接输地址进工作台时先落哪一页。
放在服务端（settings 表）而不是 localStorage —— 换台机器进来还是同一个落点，
和设置页里「改完立即生效、配置落在服务端」那句话一致。
"""
from __future__ import annotations

import json

from fastapi import APIRouter

from app.db import get_conn

router = APIRouter()

KEY = "ui.prefs"
LANDINGS = ("world", "home", "mailchat")
HREF = {
    "world": "/hud/universe3d.html?enter=1",
    "home": "/hud/home.html",
    "mailchat": "/hud/mailchat.html",
}


def prefs() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
    out = {"landing": "world"}
    if row and row[0]:
        try:
            out.update(json.loads(row[0]))
        except Exception:
            pass
    if out.get("landing") not in LANDINGS:
        out["landing"] = "world"
    return out


def landing_href() -> str:
    return HREF.get(prefs().get("landing") or "world", HREF["world"])


@router.get("/api/ui/prefs")
def get_prefs():
    return {"ok": True, **prefs()}


@router.post("/api/ui/prefs")
def set_prefs(body: dict):
    cur = prefs()
    landing = (body or {}).get("landing")
    if landing is not None:
        if landing not in LANDINGS:
            return {"ok": False, "error": f"landing 只能是 {'/'.join(LANDINGS)}"}
        cur["landing"] = landing
    with get_conn() as conn:
        conn.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (KEY, json.dumps(cur, ensure_ascii=False)))
        conn.commit()
    return {"ok": True, **cur}
