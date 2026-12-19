# RECEIPT 5.0 — P1（插件规范 + 运行时 + 2 个内置插件 + 管理页）

日期：2026-12-19 · 仓库 `wasily2002/ai-workbench` · 分支 main
P1 提交：`a830be3`（初版）→ 本轮 v5.0 对齐提交（见 git log）
测试：`pytest -q` **99 passed** · `/api/health` `schema_versions=61` · CI：见 GitHub Actions

## 0. 现状盘点（只读）

```
effect_packages       rows: 1   cols: id,effect_id,version,name,sandbox,entry,pricing,license,permissions,content_hash,signature,license_template_hash,created_at
worlds                rows: 6   cols: world_id,name,manifest_json,public_key,manifest_hash,signature,entry,created_at,tenant_id,visibility,forked_from,parent_world_id,created_by,updated_at
world_members         rows: 5   cols: id,world_id,user_id,role,joined_at
world_events          rows: 440 cols: id,world_id,event_type,payload_json,actor,hash,prev_hash,origin_node,created_at
world_library_settings rows: 2  cols: world_id,tenant_id,kind,is_default_library,auto_include_new_files,root_path,manifest_hash,updated_at
world_file_refs       rows: 9   cols: id,world_id,file_id,added_by,added_at,pinned,note
task_heartbeats       ERROR: no such table: task_heartbeats
plugins               rows: 2   cols: id,plugin_id,version,type,name,manifest_json,content_hash,source,installed_by,installed_at,status
plugin_installs       rows: 1   cols: id,tenant_id,plugin_id,version,enabled,world_id,config_json,installed_by,installed_at,updated_at
plugin_permissions    rows: 4   cols: plugin_id,tenant_id,permission,granted_by,granted_at
plugin_events         rows: 429 cols: id,plugin_id,world_id,tenant_id,event_type,payload_json,ts
world_tick_state      rows: 1   cols: world_id,tick_seconds,last_tick_at,tick_count
```

判定：
- `world_events` 已有 `hash/prev_hash` → 复用为事件总线，sim 插件只写它，不另建事件表。
- `hud/` 已 vendored Three.js（`web/vendor/three.min.js`）→ P3 直接复用，无 CDN。
- `effect_packages` 是"效果内容包"（`effect_id/version/content_hash/pricing/license`），与"可执行插件"是不同实体 → 见 §5 偏离表 D1。

## 1. P1 交付物

| 交付物 | 路径 | 状态 |
|---|---|---|
| 插件规范 | `docs/PLUGIN_SPEC.md` | ✅ v5.0 对齐（4 类型 / 9 权限 / 生命周期 / 服务端与客户端 API / 沙箱禁令） |
| 迁移 | `app/migrations/061_plugins.sql`、`062_plugins_v5.sql` | ✅ 已应用（4 表 + `world_tick_state` + 旧 id 数据迁移） |
| 运行时 | `app/plugins.py` | ✅ manifest 校验、安装、启用、权限、审计、`tick_world`、`run_due_sims`、`tick_loop` |
| API | `app/plugins_api.py` | ✅ `/api/plugins*`、`/api/worlds/{id}/tick` |
| 内置 sim | `app/builtin_plugins/sim_clock.py`（`sim.clock`） | ✅ `on_tick` 写 `world_events(clock_tick)` |
| 内置 view | `app/builtin_plugins/view_fps.py` + `view_fps/{manifest.json,client.js}`（`view.fps`） | ✅ manifest + client 入口 |
| 后台 tick | `app/tasks_boot.py::world_tick_task` | ✅ 注册为 `world_tick`（10s 起，按 `world_tick_state` 节流） |
| 管理页 | `hud/plugins.html` | ✅ 安装/启用/停用/卸载/权限查看/审计流 |
| 星球页联动 | `hud/planet.html` + `hud/js/planet/{api,player}.js` | ✅ `view.fps` 启用 → FPS 相机；`?mode=fps|third` 覆盖 |
| 测试 | `tests/test_plugins.py` | ✅ 7 条（含 v5.0 全闭环、危险权限 403、跨租户世界拒绝、tick 节流） |

## 2. P1 DoD 核对

| DoD | 结果 | 证据 |
|---|---|---|
| `docs/PLUGIN_SPEC.md` 已写 | ✅ | 文件存在，v5.0 字段/权限/API 面 |
| 迁移已应用 | ✅ | `061_plugins.sql` + `062_plugins_v5.sql`，`schema_versions=61` |
| `/api/plugins/*` 可用 | ✅ | 见 §3 curl 输出 |
| 危险权限未授权 → 403 | ✅ | `test_dangerous_permission_requires_grant`：`403 {"detail":{"error":"permission_required","missing":["net:outbound"]}}` |
| `sim.clock` 启用后 tick 写 `world_events(clock_tick)` | ✅ | `POST /api/worlds/w_lib_t_d2336071/tick` → `fired:[{"plugin_id":"sim.clock","tick":1}]`；事件 `id=442 clock_tick {"tick":2,...}` |
| `view.fps` manifest 可安装 | ✅ | `install → {"plugin_id":"view.fps"}`，`ui:mount` 授权后 enable 成功 |
| `/hud/plugins.html` 可启停/授权/看审计 | ✅ | 截图 `docs/screenshots/hud-plugins.png` |
| `pytest -q` 全过 | ✅ | 99 passed |
| 输出贴入本回执 | ✅ | 本文件 |

## 3. 最小闭环实测（本机 :8000，demo 租户 `t_d2336071`，世界 `w_lib_t_d2336071`）

```powershell
$h = @{ Authorization = "Bearer $tok"; "X-Tenant-Id" = "t_d2336071" }
POST /api/plugins/install  {"plugin_id":"sim.clock"}
→ {"ok":true,"plugin_id":"sim.clock","version":"1.0.0","missing_permissions":[]}

POST /api/plugins/sim.clock/enable {"world_id":"w_lib_t_d2336071","config":{"tick_seconds":5}}
→ {"ok":true,"plugin_id":"sim.clock","enabled":true,"world_id":"w_lib_t_d2336071","config":{"tick_seconds":5}}

POST /api/worlds/w_lib_t_d2336071/tick
→ {"world_id":"w_lib_t_d2336071","ts":"...","fired":[{"plugin_id":"sim.clock","tick":1}],"skipped":[]}

GET /api/worlds/w_lib_t_d2336071/events?since_id=0&limit=500
→ id=442 clock_tick {"tick":2,"ts":"2026-12-19T13:24:19+00:00","tick_seconds":5}

GET /api/plugins/clock?world_id=w_lib_t_d2336071
→ {"clock":{"tick":2,"tick_seconds":5,"at":"2026-12-19 13:24:19"}}

GET /api/plugins
→ items: sim.clock / sim / enabled=true / w_lib_t_d2336071 / perms emit:events,read:world(,read:files 历史授权)

sqlite: select * from world_tick_state → w_lib_t_d2336071|2|2026-12-19T13:24:19+00:00
```

后台调度：`world_tick` 任务 + `plugins.tick_loop()` 两条路径都走 `tick_world(force=False)`，由 `world_tick_state.last_tick_at` 与 `tick_seconds` 节流，不会重复写事件。

## 4. 安全边界自查

| 风险 | 本期状态 |
|---|---|
| 插件写文件绕过图书馆 | 未开放 `write:files/write:world` 实现；仅权限登记，P2 接白名单 `world.add_file/remove_file` |
| 插件读全库 | 未提供任何文件读取 API 给插件；`read:files` 仅登记 |
| 插件连外网 | `net:outbound` 属危险权限，未授权 enable 直接 403；出站未实现（P2 接 `cross_border.guard_endpoint`） |
| 插件控 PC | `pc:control` 危险权限，同上；未接 `pc_control` |
| UI 覆盖全屏 | view 插件走 `ui:mount`，planet 页只切相机；插件页无 iframe 注入 |
| tick 卡死 | 当前为进程内 `on_tick`，无超时（**P2 必须改为子进程 + 5s 超时**，已登记遗留） |
| view 插件改世界状态 | view 插件无写事件路径，服务端只登记 manifest |
| 用户代码 eval | 无 eval / new Function；内置插件为仓库内 Python 模块 |

## 5. 偏离与遗留

| # | 项 | 现状 | 处理 |
|---|---|---|---|
| D1 | 复用 `effect_packages` | 未复用，新建 `plugins/plugin_installs/...` | `effect_packages` 是效果包（含 pricing/license/sandbox 字段），字段语义与可执行插件不同；强行合并会污染计费。P4 registry 时可把 `effect_packages` 作为 asset 类插件的内容分发通道 |
| D2 | 迁移编号 | 用 061/062，未用 060 | `060` 已被 `060_ship_state.sql` 占用；`db.apply_migrations` 以版本号唯一，不能复用 |
| D3 | `plugin_installs` 唯一键 | `(tenant_id, plugin_id)` | 规范为 `(tenant_id, plugin_id, world_id)`（同插件多世界）。当前每租户每插件只启一个世界；多世界并存在 P3（多星球）时升级 |
| D4 | `task_heartbeats` 表不存在 | `world_tick_task` 写心跳已 try/except 降级 | 心跳表属既有可观测性模块，未在本期新建；存在时自动写 |
| D5 | 插件热更新 | 不支持 | disable → 换版本 → enable（规范已登记） |
| D6 | 中心化审核 / 付费分成 / 3D 全息 HUD | 不做 | 按规范留到 P4/P5；全息留阶段三 |

## 6. 复跑命令

```powershell
cd D:\wasily-work\ai-workbench
.\.venv\Scripts\python.exe -c "from app.db import apply_migrations; apply_migrations(verbose=False)"
.\.venv\Scripts\python.exe -m pytest tests\test_plugins.py -q     # 7 passed
.\.venv\Scripts\python.exe -m pytest -q                           # 99 passed
# 服务
Start-Process .\.venv\Scripts\python.exe -ArgumentList "-m","uvicorn","app.main:app","--port","8000"
# 浏览器
http://127.0.0.1:8000/hud/plugins.html
http://127.0.0.1:8000/hud/planet.html?world_id=w_lib_t_d2336071
```
