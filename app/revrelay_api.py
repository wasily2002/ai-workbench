"""撤回中继的 HTTP 面（R88）：`/api/revrelay/publish` / `poll` / `stats`。

为什么这几个端点不走用户登录
--------------------------
中继是**机器与机器**之间的通道，对端没有用户名密码，也不该拿到本工作台的 token。
鉴权换成两件事：

  * 可选共享令牌 `WORKBENCH_RELAY_TOKEN`（设了就必须带 `X-Relay-Token`）；
  * **真正的门槛在下游**：中继只排队，收件方 `ingest_revocation()` 一定验签，
    伪造的事件过不了签名这一关。中继被完全接管，也只能做到"多发垃圾 / 少发"，
    做不到"让某人看起来撤回了他没撤的东西"。

long-poll 为什么是 async
------------------------
一次 poll 可能挂 20–30 s。用同步 `def` 会占满 FastAPI 的线程池，几十个收件方就
能把整个进程的线程吃光——那比 R86 那个"写事务跨 I/O"的 bug 更致命。所以这里用
`async def` + `asyncio.sleep`，每次试探只做一次很快的只读查询。
"""
from __future__ import annotations

import asyncio
import os
import time

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.db import get_conn

router = APIRouter(prefix="/api/revrelay", tags=["revrelay"])


class PublishBody(BaseModel):
    event: dict | None = None
    events: list[dict] | None = None


def _guard(token: str | None) -> None:
    expected = os.getenv("WORKBENCH_RELAY_TOKEN", "")
    if expected and token != expected:
        raise HTTPException(401, "relay_token_required")


@router.post("/publish")
def post_publish(body: PublishBody, x_relay_token: str | None = Header(default=None)):
    """收一条或一批原始签名信封。中继不验签、不改字段、不重签。"""
    _guard(x_relay_token)
    from app import revrelay
    events = body.events if body.events else ([body.event] if body.event else [])
    if not events:
        raise HTTPException(422, "event_required")
    if len(events) > 128:
        raise HTTPException(413, "batch_too_large")
    outs = []
    with get_conn() as conn:
        for ev in events:
            outs.append(revrelay.publish(conn, ev))
        head = revrelay.head(conn)
    if len(outs) == 1:
        one = dict(outs[0])
        if one.get("ok") is False:
            raise HTTPException(422, one.get("reason") or "bad_event")
        one["head"] = head
        return one
    return {"ok": all(o.get("ok") is not False for o in outs), "count": len(outs),
            "dups": sum(1 for o in outs if o.get("dup")), "head": head, "items": outs}


@router.get("/poll")
async def get_poll(since: int = 0, wait: float = 20.0, limit: int = 128,
                   x_relay_token: str | None = Header(default=None)):
    """long-poll：`since` 之后有事件立刻回；没有就挂到 `wait`（服务端再压一道上限）。

    NAT 后面的节点只会出站，于是"推送"由**等待**来替代：TCP 连接一直开着，有事件
    就写回。这是 HTTP 长轮询的全部秘密，也是它比 WebSocket 更适合这里的原因——
    它就是一个普通 GET，代理、网关、防火墙都认。
    """
    _guard(x_relay_token)
    from app import revrelay
    wait = min(max(float(wait or 0), 0.0), revrelay.RELAY_MAX_WAIT)
    limit = max(1, min(int(limit or 128), 512))
    deadline = time.monotonic() + wait
    t0 = time.monotonic()
    while True:
        with get_conn() as conn:                      # 每次试探新连接、只读、立刻结束
            rows = revrelay.fetch(conn, since, limit)
            head = revrelay.head(conn)
        if rows:
            return {"events": [r["event"] for r in rows], "cursor": rows[-1]["seq"],
                    "head": head, "waited_ms": round((time.monotonic() - t0) * 1000, 1)}
        if time.monotonic() >= deadline:
            return {"events": [], "cursor": int(since), "head": head, "timeout": True,
                    "waited_ms": round((time.monotonic() - t0) * 1000, 1)}
        # 先等同进程通知（publish 会立刻叫醒我们），超时再自己探一次：
        # 这样单进程部署是毫秒级唤醒，多 worker 部署也不会漏（退化成 150 ms 粒度）。
        await asyncio.to_thread(revrelay.wait_change, min(0.15, deadline - time.monotonic()))


@router.get("/stats")
def get_stats(x_relay_token: str | None = Header(default=None)):
    _guard(x_relay_token)
    from app import revrelay
    with get_conn() as conn:
        out = revrelay.stats(conn)
        out["cursor"] = revrelay.cursor_get(conn)
        # 这台机器自己是中继、还是中继的客户端？（部署时最容易搞混的一件事）
        out["relay_url"] = revrelay.relay_callback() or ""
        # 这台机器自己是中继、还是中继的客户端？（部署时最容易搞混的一件事）
        has_events, is_client = out["events"] > 0, bool(out["relay_url"])
        out["role"] = ("relay+client" if has_events and is_client else
                       "client" if is_client else "relay" if has_events else "off")
        return out
