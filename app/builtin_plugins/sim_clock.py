"""sim.clock：世界时间流逝。每个 tick 写 world_events(clock_tick)。

v5.0 规范入口：on_tick(world_id, now, config) -> {tick}
兼容早期 tick(conn, ctx) 调度与 sim_clock 别名。
"""
import json

from app.db import get_conn

MANIFEST = {
    "plugin_id": "sim.clock",
    "name": "世界时钟",
    "version": "1.0.0",
    "type": "sim",
    "description": "按 tick 推进世界时间，写 world_events(type=clock_tick)。",
    "author": "ai-workbench",
    "license": "Apache-2.0",
    "min_wb_version": "0.5.0",
    "entry": "app/builtin_plugins/sim_clock.py",
    "permissions": ["read:world", "emit:events"],
    "world_types": ["library", "community", "fork"],
    "capabilities": ["tick"],
    "api": {"tick": "on_tick(world_id, now, config) -> dict"},
    "config_schema": {
        "type": "object",
        "properties": {"tick_seconds": {"type": "integer", "default": 60, "min": 5}},
    },
}

ALIASES = ["sim_clock"]


def on_tick(world_id, now, config=None):
    """写一条 clock_tick；tick_count 来自 world_tick_state。"""
    from app.worlds_api import _emit_event
    cfg = config or {}
    with get_conn() as conn:
        row = conn.execute("SELECT tick_count FROM world_tick_state WHERE world_id=?",
                           (world_id,)).fetchone()
        count = (row["tick_count"] if row else 0) + 1
        _emit_event(conn, world_id, "clock_tick",
                    {"tick": count, "ts": now,
                     "tick_seconds": int(cfg.get("tick_seconds") or 60)}, None)
        conn.commit()
    return {"tick": count}


def tick(conn, ctx):
    """兼容旧调度：只返回事件，由 run_due_sims 落库。"""
    return [{"event_type": "clock_tick",
             "payload": {"ts": ctx.get("now"),
                         "tick_seconds": int((ctx.get("config") or {}).get("tick_seconds") or 30)}}]


def summary(conn, world_id):
    row = conn.execute(
        "SELECT payload_json, created_at FROM world_events "
        "WHERE world_id=? AND event_type='clock_tick' ORDER BY id DESC LIMIT 1",
        (world_id,)).fetchone()
    if not row:
        return None
    try:
        p = json.loads(row["payload_json"] or "{}")
    except Exception:
        p = {}
    p["at"] = row["created_at"]
    return p
