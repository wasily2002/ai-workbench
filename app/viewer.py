"""文件查看能力协商（P7-1）：点开文件 → AI 判断该用哪个查看器插件 → 缺就装。

为什么要做成"插件"而不是前端硬编码 if / else
------------------------------------------
同一份文件在不同节点上可能有不同查看能力（有的节点装了 Office 渲染器，有的没）。
把"能看什么格式"表达成插件的能力声明，前端只负责按 `mode` 渲染，后端负责
"这个文件需要哪个插件、装了没、要不要装"。这样插件市场里新增一个查看器，
工作台点开文件就能用，不需要改前端。

判定规则（`pick_viewer`）
------------------------
1. MIME 精确匹配 > 通配（`image/*`）> 扩展名推断 > 兜底文本。
2. 同名扩展但 MIME 为空/`application/octet-stream` 时，以扩展名为准（Windows 导入常见）。
3. 完全未知 → 返回 `None`，前端提示"该格式暂无可用的查看插件"，不伪造一个能看的假象。
"""
from __future__ import annotations

import json
import os

# 查看器能力表：plugin_id → 能看什么、怎么渲染
VIEWER_SPECS = [
    {
        "plugin_id": "view.pdf", "name": "PDF 阅读器", "mode": "embed",
        "mimes": ["application/pdf"], "exts": [".pdf"],
        "description": "浏览器内嵌渲染 PDF，支持翻页、缩放、文本选择。",
    },
    {
        "plugin_id": "view.image", "name": "图片查看器", "mode": "image",
        "mimes": ["image/*"], "exts": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".avif"],
        "description": "按原始比例显示图片，支持滚轮缩放与拖拽平移。",
    },
    {
        "plugin_id": "view.text", "name": "文本 / 代码查看器", "mode": "text",
        "mimes": ["text/*", "application/json", "application/xml", "application/javascript",
                  "application/x-yaml", "application/sql"],
        "exts": [".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".log", ".ini", ".toml",
                 ".py", ".js", ".ts", ".sql", ".html", ".css", ".sh", ".ps1", ".bat", ".java",
                 ".go", ".rs", ".c", ".cpp", ".h", ".xml", ".csv", ".tsv"],
        "description": "等宽字体显示纯文本/代码，带行号，超长文件分段加载。",
    },
    {
        "plugin_id": "view.sheet", "name": "表格查看器", "mode": "sheet",
        "mimes": ["application/vnd.ms-excel", "text/csv", "text/tab-separated-values"],
        "exts": [".xls", ".xlsx", ".csv", ".tsv"],
        "description": "把 CSV / Excel 解析成表格，支持前 200 行预览与列宽自适应。",
    },
    {
        "plugin_id": "view.office", "name": "Office 文档查看器", "mode": "office",
        "mimes": ["application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                  "application/msword",
                  "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                  "application/vnd.ms-powerpoint"],
        "exts": [".docx", ".doc", ".pptx", ".ppt"],
        "description": "抽取正文/幻灯片文字做只读预览，保留标题层级（不保证版式还原）。",
    },
    {
        "plugin_id": "view.media", "name": "音视频播放器", "mode": "media",
        "mimes": ["audio/*", "video/*"], "exts": [".mp3", ".wav", ".m4a", ".mp4", ".webm", ".ogg", ".mov"],
        "description": "浏览器原生播放音视频，支持进度、倍速、音量。",
    },
]

_BY_ID = {v["plugin_id"]: v for v in VIEWER_SPECS}


def viewer_manifest(spec: dict) -> dict:
    return {
        "plugin_id": spec["plugin_id"],
        "name": spec["name"],
        "version": "1.0.0",
        "type": "view",
        "description": spec["description"],
        "author": "ai-workbench",
        "license": "Apache-2.0",
        "min_wb_version": "0.5.0",
        "entry": "app/viewer.py",
        "client_entry": "app/viewer_client.js",
        "permissions": ["ui:mount"],
        "world_types": ["library", "community", "fork"],
        "capabilities": ["view"],
        "api": {"render": f"mode={spec['mode']}, url=/api/files/{{id}}/raw"},
        "viewer": {"mode": spec["mode"], "mimes": spec["mimes"], "exts": spec["exts"]},
    }


def ensure_viewer_plugins(conn) -> int:
    """把查看器注册进插件目录（只注册清单，不安装到租户）。"""
    from app.plugins import register_manifest
    n = 0
    for spec in VIEWER_SPECS:
        try:
            register_manifest(conn, viewer_manifest(spec), source="builtin")
            n += 1
        except Exception:
            continue
    return n


def _mime_matches(pattern: str, mime: str) -> bool:
    if pattern.endswith("/*"):
        return mime.startswith(pattern[:-1])
    return pattern == mime


_catalog_ready = {"done": False}


def ensure_catalog_once(conn) -> None:
    if _catalog_ready["done"]:
        return
    ensure_viewer_plugins(conn)
    conn.commit()
    _catalog_ready["done"] = True


def pick_viewer(mime: str, title: str = "", size: int | None = None) -> dict | None:
    """AI 判断：这份文件该用哪个查看器。返回 {plugin_id, mode, confidence, reason}。"""
    mime = (mime or "").split(";")[0].strip().lower()
    ext = os.path.splitext(title or "")[1].lower()
    generic = mime in ("", "application/octet-stream", "binary/octet-stream")

    # 1) MIME 精确 / 通配
    if not generic and mime:
        for spec in VIEWER_SPECS:
            for p in spec["mimes"]:
                if not p.endswith("/*") and p == mime:
                    return {**_brief(spec), "confidence": 0.98,
                            "reason": f"MIME 精确匹配 {mime}"}
        for spec in VIEWER_SPECS:
            for p in spec["mimes"]:
                if p.endswith("/*") and _mime_matches(p, mime):
                    return {**_brief(spec), "confidence": 0.9,
                            "reason": f"MIME 族匹配 {p} ← {mime}"}

    # 2) 扩展名（MIME 缺失或太笼统时以扩展名为准）
    if ext:
        for spec in VIEWER_SPECS:
            if ext in spec["exts"]:
                conf = 0.85 if generic else 0.8
                why = (f"扩展名 {ext}（MIME 缺失/笼统：{mime or '空'}）" if generic
                       else f"扩展名 {ext} 命中，MIME {mime} 未直接匹配")
                return {**_brief(spec), "confidence": conf, "reason": why}

    # 3) 兜底：能当文本读的（无扩展名的小文件）
    if size is not None and size <= 512 * 1024 and not ext:
        return {"plugin_id": "view.text", "name": "文本 / 代码查看器", "mode": "text",
                "confidence": 0.45, "reason": "无扩展名且体积较小，按纯文本尝试"}
    return None


def _brief(spec: dict) -> dict:
    return {"plugin_id": spec["plugin_id"], "name": spec["name"], "mode": spec["mode"]}


def install_state(conn, tenant_id: str, plugin_id: str) -> dict:
    """查这个查看器在该租户下装没装、能不能用。"""
    row = conn.execute(
        "SELECT plugin_id, version, enabled, world_id FROM plugin_installs "
        "WHERE tenant_id=? AND plugin_id=? ORDER BY id DESC LIMIT 1",
        (tenant_id or "", plugin_id)).fetchone()
    if not row:
        return {"installed": False, "enabled": False, "version": None}
    return {"installed": True, "enabled": bool(row["enabled"]), "version": row["version"]}


def ensure_installed(conn, tenant_id: str, plugin_id: str, file_id: int | None = None,
                     reason: str = "") -> dict:
    """确保查看器可用：没装就装、装了没开就开，并记录是谁触发、为什么。"""
    from app.plugins import enable, grant_permission, install
    state = install_state(conn, tenant_id, plugin_id)
    actions = []
    if not state["installed"]:
        try:
            install(conn, tenant_id or "default", plugin_id, source="builtin")
            actions.append("installed")
        except Exception as exc:  # 已存在等
            actions.append(f"install_skipped:{exc}")
    # ui:mount 是查看器必需权限，按需授予（不额外要危险权限）
    try:
        grant_permission(conn, plugin_id, "ui:mount", tenant_id=tenant_id or "")
    except Exception:
        pass
    if not state["enabled"]:
        try:
            enable(conn, tenant_id or "default", plugin_id, grant=["ui:mount"])
            actions.append("enabled")
        except Exception as exc:
            actions.append(f"enable_skipped:{exc}")
    conn.execute(
        "INSERT OR IGNORE INTO viewer_installs(tenant_id, plugin_id, file_id, reason, auto) "
        "VALUES (?,?,?,?,1)", (tenant_id or "", plugin_id, file_id, reason[:200]))
    conn.execute(
        "INSERT INTO ai_organize_runs(tenant_id, mode, dry_run, issues, applied, summary_json) "
        "VALUES (?, 'viewer_install', 0, 1, 1, ?)",
        (tenant_id or "", json.dumps({"plugin_id": plugin_id, "file_id": file_id,
                                      "actions": actions, "reason": reason}, ensure_ascii=False)))
    conn.commit()
    return {"plugin_id": plugin_id, "actions": actions, **install_state(conn, tenant_id, plugin_id)}
