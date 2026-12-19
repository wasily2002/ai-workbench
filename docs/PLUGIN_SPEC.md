# AI Workbench 插件规范 v1.0（PLUGIN_SPEC）

> 适用范围：L3 插件系统（P1）。本规范先于插件市场存在——任何插件在进入市场（P4）前，
> 必须先符合本文件，并能通过 `wb-plugin validate`（P2）。

## 1. 插件类型（必须四选一）

| type | 作用 | 是否改世界状态 | 运行位置 |
|---|---|---|---|
| `sim` | 世界行为/规则（时间、天气、经济、任务生成） | **是**（写 `world_events`） | 服务端（tick） |
| `view` | 相机/输入/UI 表现（FPS、第三人称、俯视、VR） | 否 | 浏览器 |
| `asset` | 程序化资源包（贴图/音频/几何参数） | 否 | 浏览器 |
| `tool` | AI/MCP 工具（给 ask 提供新工具） | 视实现 | 服务端 |

**权威原则**：服务端是世界状态唯一权威。`sim` 插件只在服务端 tick 并写 `world_events`，
客户端订阅事件做表现；`view` 插件不允许改世界状态。

## 2. Manifest 字段

```json
{
  "plugin_id": "sim_clock",
  "version": "1.0.0",
  "type": "sim",
  "name": "世界时钟",
  "description": "按固定间隔推进世界时间",
  "author": "ai-workbench",
  "license": "Apache-2.0",
  "min_wb_version": "0.2",
  "entry": "app/builtin_plugins/sim_clock.py",
  "permissions": ["read:files"],
  "api": { "tick": "tick(conn, ctx) -> list[event]" },
  "config_schema": {
    "interval_sec": { "type": "integer", "default": 30, "min": 5, "max": 3600 }
  }
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `plugin_id` | 是 | `^[a-z0-9][a-z0-9_.-]{1,63}$`，全局唯一 |
| `version` | 是 | 语义化版本 `x.y.z` |
| `type` | 是 | `sim` / `view` / `asset` / `tool` |
| `name` | 是 | 展示名 |
| `permissions` | 否 | 见 §3，未知权限直接判非法 |
| `min_wb_version` | 否 | 默认 `0.2`；主版本不兼容则拒绝安装 |
| `api` | sim 必填 | 必须含 `tick` 描述 |
| `content_hash` | 系统生成 | `sha256(canonical_json(manifest 去 content_hash))` |

## 3. 权限（默认最小）

| 权限 | 默认 | 说明 |
|---|---|---|
| `read:files` | **安装即授予** | 读文件元数据/切片 |
| `world:events` | 需确认 | 写世界事件（sim 需要） |
| `write:files` | 需确认 | 修改文件/导入 |
| `net:outbound` | 需确认 | 访问外网 |
| `pc:control` | 需确认 | 控制宿主 PC（复用 `pc_control` 门禁） |

- 需确认的权限：`POST /api/plugins/{id}/enable` 不带 `grant` 时返回 `403 permission_required` 与 `missing` 列表；
  用户确认后带 `grant: ["net:outbound"]` 重新调用，或调用 `POST /api/plugins/permissions/{id}`。
- 每次授予/撤销/启用/停用/安装/卸载/tick 都写 `plugin_events`（审计）。

## 4. 生命周期

```
register(manifest) → install(tenant) → grant(权限) → enable(world_id, config)
      → [sim: tick 循环写 world_events] → disable → uninstall
```

- `install` 只登记，不启用；`enable` 才生效。
- `sim` 的 tick 间隔由 `config.interval_sec` 决定，服务端最小 5s。
- 停用立即停止 tick；已写入的 `world_events` 不回滚（世界历史不可改）。

## 5. API 面（P1）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/plugins?world_id=` | 当前租户已安装插件及权限/启用状态 |
| GET | `/api/plugins/catalog` | 已注册插件目录（内置） |
| POST | `/api/plugins/install` | `{plugin_id, version?, source?, manifest?}` |
| POST | `/api/plugins/{id}/enable` | `{world_id?, config?, grant?}` |
| POST | `/api/plugins/{id}/disable` | 停用 |
| DELETE | `/api/plugins/{id}` | 卸载（不删审计） |
| GET | `/api/plugins/permissions/{id}` | required / granted / missing |
| POST | `/api/plugins/permissions/{id}` | `{permission, grant}` 授予/撤销 |
| GET | `/api/plugins/events?plugin_id=&limit=` | 审计事件 |
| GET | `/api/plugins/clock?world_id=` | 世界时钟读数 |

## 6. 沙箱与禁止项

- 禁止 `eval` / `new Function` 用户代码。
- `view`/`asset` 插件在浏览器 **Web Worker** 内运行，只暴露白名单 API。
- `sim`/`tool` 插件在服务端 **子进程或 WASM** 内运行（P2），通过 stdin/stdout JSON 帧通信。
- 插件不得直接访问 `metadata.db`、`~/.ai-workbench`、宿主环境变量。

## 7. 版本兼容

- `min_wb_version` 主版本必须等于宿主主版本（`0.x` 阶段按次版本比较）。
- 同一 `plugin_id` 可并存多版本；`plugin_installs` 记录具体版本。
- 破坏性变更必须升主版本，并在 `docs/VERIFIED_PLUGINS.md` 标注迁移方式（P4）。
