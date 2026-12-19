"""内置插件包（v5.0 命名空间）。

- sim.clock：世界时钟（服务端 tick 写 world_events）
- view.fps：第一人称视角（声明式 view 插件）
"""
from app.builtin_plugins import sim_clock, view_fps

BUILTINS = [sim_clock, view_fps]

# sim 插件由 app/plugin_sandbox.py 以子进程执行（P2），不再在此注册进程内 handler。
