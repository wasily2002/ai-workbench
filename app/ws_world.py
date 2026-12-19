"""世界房间广播（进程内）。

连接身份用自增序号（`client_id`）而不是 `id(ws)`：后者是内存地址，
既不稳定也会泄漏进程内信息，前端拿到也没法用来做"谁在动"的判定。
"""
import json

from fastapi import WebSocket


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
