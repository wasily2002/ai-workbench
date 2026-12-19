"""sim.clock：世界时间流逝（沙箱版，纯函数）。

沙箱约束：不得 import app.db / sqlite3；只返回事件，由平台写 world_events。
入口：on_tick(world_id, now, config, ctx) -> {"events": [...], "tick": n}
"""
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
    "api": {"tick": "on_tick(world_id, now, config, ctx) -> {events:[...]}  "},
    "config_schema": {
        "type": "object",
        "properties": {"tick_seconds": {"type": "integer", "default": 60, "min": 5}},
    },
}

ALIASES = ["sim_clock"]


def on_tick(world_id, now, config=None, ctx=None):
    cfg = config or {}
    tick_no = int((ctx or {}).get("tick_no") or 1)
    payload = {
        "tick": tick_no,
        "ts": now,
        "tick_seconds": int(cfg.get("tick_seconds") or cfg.get("interval_sec") or 60),
    }
    return {"tick": tick_no,
            "events": [{"event_type": "clock_tick", "payload": payload}]}


def summary(conn, world_id):
    """读最近一次世界时间（平台侧调用，不在沙箱内）。"""
    import json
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
