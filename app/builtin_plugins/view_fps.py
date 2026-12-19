"""view.fps：第一人称视角（声明式 view 插件）。

只换相机/输入/UI slot，不改世界状态。浏览器端另见同目录 client.js（P2 沙箱/市场分发用）。
"""
import json
import os

_BASE = os.path.dirname(__file__)

MANIFEST = {
    "plugin_id": "view.fps",
    "name": "FPS 视角",
    "version": "1.0.0",
    "type": "view",
    "description": "把星球页相机切到第一人称（眼高 3.4u），隐藏化身，鼠标自由看四周。",
    "author": "ai-workbench",
    "license": "Apache-2.0",
    "min_wb_version": "0.5.0",
    "entry": "app/builtin_plugins/view_fps.py",
    "client_entry": "app/builtin_plugins/view_fps/client.js",
    "permissions": ["ui:mount"],
    "world_types": ["library", "community", "fork"],
    "capabilities": ["view"],
    "api": {"bind": "player.setViewMode('fps')"},
    "config_schema": {
        "type": "object",
        "properties": {"eye_height": {"type": "number", "default": 3.4}},
    },
}

ALIASES = ["view_fps"]


def file_manifest():
    p = os.path.join(_BASE, "manifest.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return MANIFEST
