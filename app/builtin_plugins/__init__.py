"""内置插件包（v5.0 命名空间）。

- sim.clock：世界时钟（服务端 tick 写 world_events）
- view.fps：第一人称视角（声明式 view 插件）
"""
from app.builtin_plugins import sim_clock, view_fps

BUILTINS = [sim_clock, view_fps]

# sim 插件：plugin_id -> on_tick(world_id, now, config)
SIM_HANDLERS = {
    sim_clock.MANIFEST["plugin_id"]: sim_clock.on_tick,
}
