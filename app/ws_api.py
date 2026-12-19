"""世界实时通道：`/ws/world/{world_id}`。

切片 6 补齐（2026-12-19）：此前 `app/ws_world.py` 里的 WorldHub 没有任何路由挂上去，
前端 universe.html 连不上、也无法验证"两个客户端互见"。本模块只做三件事：

1. 建连校验：`WORKBENCH_API_TOKEN` 已配置时要求 `?token=` 或 `X-LAN-Token` 头一致；
   带 `?session=` 时按 world_sessions 校验"这张票属于这个 world 且未过期/未关闭"。
2. 加入 / 离开：广播 `{"type":"join","clients":n}`，离开同理。
3. 透传：把任意 JSON 消息转给同房间的其他人（不回发给自己），
   统一加 `type=state` 与 `from`（发送方连接序号），前端据此区分是谁在动。

不在这里做世界逻辑（掉落、结算），那些在 world orchestrator 里，属 P2。
"""
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.ws_world import hub

router = APIRouter()


def _token_ok(ws):
    expected = settings.WORKBENCH_API_TOKEN
    if not expected:
        return True
    supplied = ws.query_params.get("token") or ws.headers.get("x-lan-token") or ""
    if supplied == expected:
        return True
    auth = ws.headers.get("authorization", "")
    return auth.lower().startswith("bearer ") and auth[7:].strip() == expected


def _session_ok(world_id, session_token):
    """带了 session 就必须是有效票；没带则放行（开发/内网直连）。"""
    if not session_token:
        return True
    from datetime import datetime, timedelta, timezone

    from app.db import get_conn

    beijing = timezone(timedelta(hours=8))
    with get_conn() as conn:
        row = conn.execute("SELECT world_id, expires_at, closed_at FROM world_sessions WHERE token=?",
                           (session_token,)).fetchone()
    if not row or row["world_id"] != world_id or row["closed_at"]:
        return False
    return (row["expires_at"] or "") > datetime.now(beijing).strftime("%Y-%m-%d %H:%M:%S")


@router.websocket("/ws/world/{world_id}")
async def world_socket(ws: WebSocket, world_id: str):
    if not _token_ok(ws):
        await ws.close(code=4401)
        return
    if not _session_ok(world_id, ws.query_params.get("session")):
        await ws.close(code=4403)
        return
    await hub.join(world_id, ws)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    payload = {"value": payload}
            except Exception:
                payload = {"raw": raw}
            await hub.relay(world_id, ws, payload)
    except WebSocketDisconnect:
        pass
    finally:
        await hub.leave(world_id, ws)


@router.get("/api/ws/rooms")
def rooms():
    """当前房间与在线连接数——给状态页和联调用。"""
    return {"rooms": [{"world_id": wid, "clients": len(conns)} for wid, conns in hub.rooms.items()]}
