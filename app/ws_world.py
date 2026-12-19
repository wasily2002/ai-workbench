"""世界实时通道：两套并存的路由。

1. `/ws/world/{world_id}`（ws_api.py）—— 前端世界房间的"动作透传"，用下面的 WorldHub。
   连接身份用自增序号（`client_id`）而不是 `id(ws)`：后者是内存地址，
   既不稳定也会泄漏进程内信息，前端拿到也没法用来做"谁在动"的判定。
2. `/ws/worlds/{world_id}`（本模块 router，阶段 A 新增）—— 事件流通道：
   订阅 `world_events` 表，新事件按 id 游标轮询后广播；连上先回填最近 20 条。
   事件来源是 worlds_api 写入的链式哈希事件，用于联邦/多端观察同一世界的状态。
"""
import asyncio
import json
import logging
from typing import Dict, Set

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from app.db import get_conn

logger = logging.getLogger("workbench.ws_world")

router = APIRouter()

_rooms: Dict[str, Set[WebSocket]] = {}
_cursors: Dict[str, int] = {}


class WorldHub:
    def __init__(self):
        self.rooms = {}
        self._seq = 0
        self._ids = {}

    async def join(self, wid, ws):
        await ws.accept()
        self._seq += 1
        self._ids[ws] = self._seq
        self.rooms.setdefault(wid, set()).add(ws)
        await self._broadcast(wid, {"type": "join", "clients": len(self.rooms[wid]),
                                    "client_id": self._seq})

    async def leave(self, wid, ws):
        room = self.rooms.get(wid, set())
        cid = self._ids.pop(ws, 0)
        room.discard(ws)
        if not room:
            self.rooms.pop(wid, None)
        else:
            await self._broadcast(wid, {"type": "leave", "clients": len(room), "client_id": cid})

    async def relay(self, wid, sender, msg):
        room = self.rooms.get(wid, set())
        payload = json.dumps({"type": "state", "from": self._ids.get(sender, 0), **msg})
        for ws in list(room):
            if ws is sender:
                continue
            try:
                await ws.send_text(payload)
            except Exception:
                room.discard(ws)

    async def _broadcast(self, wid, msg):
        text = json.dumps(msg)
        for ws in list(self.rooms.get(wid, set())):
            try:
                await ws.send_text(text)
            except Exception:
                self.rooms.get(wid, set()).discard(ws)


hub = WorldHub()


# ---------------- 阶段 A：world_events 事件流 ----------------

def _room(world_id: str) -> Set[WebSocket]:
    return _rooms.setdefault(world_id, set())


async def broadcast(world_id: str, event: dict):
    dead = []
    for ws in list(_room(world_id)):
        try:
            if ws.client_state == WebSocketState.CONNECTED:
                await ws.send_json(event)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _room(world_id).discard(ws)


async def relay_ship(world_id: str, sender, data: dict):
    """把一艘飞船的位置转发给同房间其它连接（多人飞行）。

    白名单字段 + 数值裁剪，避免客户端塞任意大对象把房间打爆。
    """
    def num(k, lo=-1e6, hi=1e6, default=0.0):
        try:
            return max(lo, min(hi, float(data.get(k, default))))
        except Exception:
            return default
    payload = {
        "type": "ship",
        "id": str(data.get("id") or "")[:64],
        "name": str(data.get("name") or "anon")[:40],
        "x": num("x"), "y": num("y"), "z": num("z"),
        "h": num("h", -7, 7), "energy": num("energy", 0, 100, 100),
    }
    text = json.dumps(payload)
    dead = []
    for ws in list(_room(world_id)):
        if ws is sender:
            continue
        try:
            if ws.client_state == WebSocketState.CONNECTED:
                await ws.send_text(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _room(world_id).discard(ws)


async def _fanout_once():
    with get_conn() as conn:
        worlds = [r["world_id"] for r in conn.execute(
            "SELECT DISTINCT world_id FROM world_events").fetchall()]
        for world_id in worlds:
            if world_id not in _rooms:
                continue
            cursor = _cursors.get(world_id, 0)
            rows = conn.execute(
                "SELECT id, world_id, event_type, payload_json, actor, hash, created_at "
                "FROM world_events WHERE world_id=? AND id>? ORDER BY id ASC LIMIT 100",
                (world_id, cursor)).fetchall()
            for r in rows:
                _cursors[world_id] = r["id"]
                event = dict(r)
                try:
                    event["payload"] = json.loads(event.pop("payload_json") or "{}")
                except Exception:
                    event["payload"] = {}
                await broadcast(world_id, {"type": "event", **event})
                asyncio.create_task(_relay_forward(world_id, event))


async def fanout_loop(interval: float = 1.0):
    """轮询 world_events 新行并广播。lifespan 里注册为后台任务。"""
    while True:
        try:
            await _fanout_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("ws_world fanout error")
        await asyncio.sleep(interval)


async def _relay_forward(world_id: str, event: dict):
    try:
        from app.relay import forward_world_event
        await asyncio.to_thread(forward_world_event, world_id, event)
    except Exception:
        logger.debug("relay forward skipped for %s", world_id)


@router.websocket("/ws/worlds/{world_id}")
async def world_events_ws(websocket: WebSocket, world_id: str):
    await websocket.accept()
    _room(world_id).add(websocket)
    try:
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT id, event_type, payload_json, actor, hash, created_at "
                "FROM world_events WHERE world_id=? ORDER BY id DESC LIMIT 20",
                (world_id,)).fetchall()
            # 回填后把游标推到当前最大 id，避免同一批事件被 fanout 再推一次
            if rows:
                _cursors[world_id] = max(_cursors.get(world_id, 0), rows[0]["id"])
        for r in reversed(rows):
            ev = dict(r)
            try:
                ev["payload"] = json.loads(ev.pop("payload_json") or "{}")
            except Exception:
                ev["payload"] = {}
            await websocket.send_json({"type": "backfill", **ev})
        await websocket.send_json({"type": "joined", "world_id": world_id})
        while True:
            msg = await websocket.receive_text()
            if msg:
                try:
                    data = json.loads(msg)
                    if data.get("type") == "ping":
                        await websocket.send_json({"type": "pong"})
                    elif data.get("type") == "ship":
                        # 多人：飞船状态只转发、不入库（存档走 PUT /api/worlds/{id}/ship）
                        await relay_ship(world_id, websocket, data)
                except Exception:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        _room(world_id).discard(websocket)
        if not _room(world_id):
            _rooms.pop(world_id, None)
