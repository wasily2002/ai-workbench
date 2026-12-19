# Workbench Plugin Spec v1.0（v5.0 对齐版）

> 先规范、后运行时、再市场。插件进入市场（P4）前必须符合本文件，并通过 `wb-plugin validate`（P2）。

## 1. 类型

| type | 作用 | 改世界状态 | 运行位置 |
|---|---|---|---|
| `sim` | 世界仿真：tick 写 `world_events` | **是** | 服务端（子进程/WASM，P2） |
| `view` | 视角/渲染模式：只换相机/输入/UI slot | 否 | 浏览器（Web Worker，P2） |
| `asset` | 模型/贴图/音频/字体，只读 | 否 | 浏览器 |
| `tool` | 给 MCP/AI 调用的工具 | 视实现 | 服务端 |

服务端是世界状态唯一权威：sim 在服务端 tick，客户端只做表现。

## 2. manifest.json

```json
{
  "plugin_id": "sim.clock",
  "name": "世界时钟",
  "version": "1.0.0",
  "type": "sim",
  "description": "",
  "author": "",
  "license": "Apache-2.0",
  "min_wb_version": "0.5.0",
  "entry": "plugin.py",
  "client_entry": "client.js",
  "permissions": ["read:world", "emit:events"],
  "world_types": ["library", "community", "fork"],
  "capabilities": ["tick"],
  "config_schema": {
    "type": "object",
    "properties": { "tick_seconds": { "type": "integer", "default": 60 } }
  }
}
```

必填：`plugin_id`（`^[a-z0-9][a-z0-9_.-]{1,63}$`，建议 `域.名`）、`name`、`version`、`type`、`entry`；
`view`/`asset` 另需 `client_entry`；`sim` 需 `api.tick`。
`content_hash = sha256(canonical_json(manifest − content_hash))`。

## 3. 权限枚举

`read:files / write:files / read:world / write:world / emit:events / net:outbound / pc:control / ui:mount / storage`

| 权限 | 默认 | 说明 |
|---|---|---|
| `read:world` | **安装即授予** | 读世界元数据/概览 |
| `emit:events` | **安装即授予** | 写 `world_events`（sim 必需） |
| `read:files` | 需确认 | 只允许读当前 world 的 `world_file_refs` 关联文件 |
| `ui:mount` | 需确认 | 只能挂 `hud-left / hud-right / bottom` slot |
| `storage` | 需确认 | 插件私有键值 |
| `write:files` / `write:world` | 需确认 + 审计 | 只能走 `world.add_file/remove_file` 白名单 |
| `net:outbound` | 需确认 + 审计 | 走 `cross_border.guard_endpoint` + 域名白名单 |
| `pc:control` | 二次确认（step-up） | `PC_CONTROL_ROOTS` 限制 + 审计 |

危险权限（`write:files / write:world / net:outbound / pc:control`）未授权时 `enable` 返回 `403 permission_required`。

## 4. 生命周期

```
install → validate manifest → plugins 表 → grant(危险权限) → enable(world_id, config)
        → [sim: world tick → world_events] → disable → uninstall
```

世界 tick 状态存 `world_tick_state(world_id, tick_seconds, last_tick_at, tick_count)`；
节流由服务端判定，`POST /api/worlds/{id}/tick` 可强制跑一次。

## 5. 服务端 API（sim/tool）

`world.get_files / world.get_overview / world.emit / world.on`、`storage.get/set`、`world.tick(seconds)`；
入口只允许导出 `on_tick(world_id, now, config)` / `on_event(event, ctx)`，禁止 `import app.db` 直写。

## 6. 客户端 API（view/asset）

`wb.registerViewMode({id, enter, update, exit, onInput})`、`wb.onWorldEvent(cb)`、
`wb.ui.mount(slot, el)`、`wb.api.get/post`（仅白名单：`/api/worlds/*/library/*`、`/api/worlds/*/events`）。

## 7. 禁止项与沙箱

- 禁止 `eval` / `new Function` 用户代码。
- view/asset：浏览器 Web Worker，postMessage 通信。
- sim/tool：子进程或 WASM，5s 超时杀进程并写 `plugin_events`。
- UI 不得全屏覆盖，只能挂三个 slot。

## 8. 版本兼容

`min_wb_version` 主版本必须与宿主一致（0.x 阶段比较次版本）；同 `plugin_id` 可并存多版本；
破坏性变更升主版本，并在 `docs/VERIFIED_PLUGINS.md` 登记迁移说明（P4）。

## 9. 本期 API 面（P1 已实现）

| 方法 | 路径 |
|---|---|
| GET | `/api/plugins?world_id=`（返回 `items`，兼容 `plugins`） |
| GET | `/api/plugins/catalog` |
| POST | `/api/plugins/install` |
| POST | `/api/plugins/{id}/enable` |
| POST | `/api/plugins/{id}/disable` |
| DELETE | `/api/plugins/{id}` |
| GET/POST | `/api/plugins/permissions/{id}` |
| POST | `/api/plugins/permissions/grant`（批量授权，v5.0） |
| GET | `/api/plugins/events` |
| GET | `/api/plugins/clock` |
| POST | `/api/worlds/{id}/tick` |
