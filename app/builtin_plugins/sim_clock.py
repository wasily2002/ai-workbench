"""内置 sim 插件：世界时间流逝。

服务端是世界状态权威：每次 tick 由 `app.plugins.tick_loop` 调到，写 world_events，
前端只做表现（不计算世界时间）。

config:
    interval_sec  写事件间隔（服务端最小 5s）
    speed         世界时间倍率（1 = 真实时间）
    epoch         世界纪元（ISO 字符串），缺省取首次启用时间
"""
import json
from datetime import datetime, timezone

MANIFEST = {
    "plugin_id": "sim_clock",
    "version": "1.0.0",
    "type": "sim",
    "name": "世界时钟",
    "description": "按固定间隔推进世界时间，写 world_events(type=clock_tick)，供 HUD/星图订阅。",
    "author": "ai-workbench",
    "license": "Apache-2.0",
    "min_wb_version": "0.2",
    "entry": "app/builtin_plugins/sim_clock.py",
    "permissions": ["read:files"],
    "api": {"tick": "tick(conn, ctx) -> list[event]"},
    "config_schema": {
        "interval_sec": {"type": "integer", "default": 30, "min": 5, "max": 3600},
        "speed": {"type": "number", "default": 60, "min": 1, "max": 86400},
        "epoch": {"type": "string", "default": ""},
    },
}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def tick(conn, ctx):
    """ctx: {world_id, tenant_id, config, last_ts, now}"""
    cfg = ctx.get("config") or {}
    speed = float(cfg.get("speed") or 60)
    epoch = cfg.get("epoch") or ""
    try:
        base = datetime.fromisoformat(epoch) if epoch else datetime.now(timezone.utc)
    except ValueError:
        base = datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    elapsed = max(0.0, (datetime.now(timezone.utc) - base).total_seconds())
    world_seconds = int(elapsed * speed)
    day = world_seconds // 86400 + 1
    hour = (world_seconds % 86400) // 3600
    minute = (world_seconds % 3600) // 60
    payload = {
        "world_time": f"D{day:03d} {hour:02d}:{minute:02d}",
        "world_seconds": world_seconds,
        "speed": speed,
        "interval_sec": int(cfg.get("interval_sec") or 30),
        "ts": _now_iso(),
    }
    return [{"event_type": "clock_tick", "payload": payload}]


def summary(conn, world_id):
    """给前端/HUD 取最近一次世界时间（不写事件）。"""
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
