"""内置插件包：sim / view 两类最小实现。

每个模块导出：
- MANIFEST: dict（符合 docs/PLUGIN_SPEC.md）
- tick(conn, ctx) -> list[dict] | None   （仅 sim 类；返回要写入 world_events 的事件）
"""
from app.builtin_plugins import sim_clock, view_fps

BUILTINS = [sim_clock, view_fps]

SIM_HANDLERS = {
    sim_clock.MANIFEST["plugin_id"]: sim_clock.tick,
}
