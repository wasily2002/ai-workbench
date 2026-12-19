"""示例 sim 插件：每 tick 返回一条事件，由平台写入 world_events。

沙箱规则（wb-plugin validate 会检查）：
- 不 import sqlite3 / app.db / subprocess；
- 不 eval / exec；
- 只返回事件，不直接写库。
"""

MANIFEST_PLUGIN_ID = "sim.demo"


def on_tick(world_id, now, config=None, ctx=None):
    cfg = config or {}
    tick_no = int((ctx or {}).get("tick_no") or 1)
    period = int(cfg.get("tick_seconds") or 60)
    return {
        "tick": tick_no,
        "events": [{
            "event_type": "demo_tick",
            "payload": {"world_id": world_id, "tick": tick_no, "ts": now,
                        "tick_seconds": period},
        }],
    }


def on_event(event, ctx=None):
    """事件钩子（P3 接 on_event 广播时使用）。"""
    return {"handled": (event or {}).get("event_type", "")}
