"""内置 view 插件：第一人称（FPS）视角。

纯声明式：view 插件只换相机/输入/UI，不改世界状态。
前端 /hud/planet.html 读到本插件 enabled 后调用 player.setViewMode('fps')。
"""
MANIFEST = {
    "plugin_id": "view_fps",
    "version": "1.0.0",
    "type": "view",
    "name": "第一人称视角",
    "description": "把星球页相机切到第一人称（眼高 3.4u），隐藏化身，鼠标直接看四周。",
    "author": "ai-workbench",
    "license": "Apache-2.0",
    "min_wb_version": "0.2",
    "entry": "hud/js/planet/player.js",
    "permissions": ["read:files"],
    "api": {"bind": "player.setViewMode('fps')"},
    "config_schema": {"eye_height": {"type": "number", "default": 3.4}},
}
