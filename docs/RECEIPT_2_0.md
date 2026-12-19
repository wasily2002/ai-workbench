# AI Workbench 第二阶段实施单 v2.0 · 交付回执

- 实施单：《AI Workbench 第二阶段实施单 v2.0（宇宙三语义 + 多租户计费 + 多端 + 单机引擎 + 讲解网站）》
- 仓库：`D:\wasily-work\ai-workbench`（Python 3.12.10 / FastAPI / SQLite 单文件）
- 交付日期：2026-12-19
- 结论：**A–E 五阶段全部落地，可运行、可验收**；`pytest -q` 83 passed，验收矩阵 25/25 ALL PASS，`/api/health` 正常（degraded=false，8/8 后台任务 running），迁移已应用到 058。

## 一、提交记录

| 阶段 | commit | 内容 |
| --- | --- | --- |
| 基线 | `970ef28` | v1.1 任务 0–8 完成后的基线 |
| A | `ed37248` | 宇宙四文件（worlds / ws / relay / lww）+ 053 迁移 |
| B | `8d6a946` | 多租户 + 计费 + 支付桩 |
| C | `40328cb` | 联邦 + DHT + Fork 目录 |
| D | `bf9d62e` | 扩展 + PWA + CLI + MCP 写工具 + daemon + PC 控制 + HUD |
| E | 见 `git log` 最新 | 指标打点 + health degraded + CI + 讲解站挂载 + 本回执 |

## 二、关键决策（D1–D8）落地情况

| 编号 | 决策 | 落地 |
| --- | --- | --- |
| D1 | 四个"未补全文件" | **不盲替换**，改为「扩展 + 新模块」：`worlds_api` 扩写、`ws_world` 保留 `WorldHub` 并新增 `/ws/worlds/{id}`、`relay` 保留 DHT 三路由再加中继、`sync_lww` 保留 lamport `merge` 并追加 `hlc_` 前缀导出 |
| D2 | 事件链防篡改 | `hash = sha256(prev_hash + body)` 链式落 `world_events`，任意节点可重放校验 |
| D3 | 同步冲突 | HLC `{phys_ms}-{logical}-{node_id}` + `lww_state` LWW 合并，支持 export / sync_from_remote |
| D4 | MCP 写工具默认关 | `MCP_WRITE_TOOLS=true` 才暴露 3 个写工具；共 7 工具，全部写 `mcp_call_log` |
| D5 | PC 控制默认全拒 | `PC_CONTROL_ROOTS` 未配置即全拒；命令白名单 + 元字符禁入 + 审计 |
| D6 | HUD 三页 | 驾驶舱 / 星图 / PC 控制，蓝黑 + Noto Sans SC |
| D7 | 讲解站 | 零依赖 `site/index.html`（已验证渲染）+ VitePress 内容源与配置 |
| D8 | 045–058 迁移编号连续 | 053/054/055/056/057/058 均已应用（052 历史缺号，未新增） |

## 三、阶段验收（真实输出）

### 阶段 A — 宇宙三语义

```
phase A ok
create / list / fork / subscribe 全通
events>=2（member_joined + world_published）
WS backfill+joined 收到，lww put/get 往返一致
pytest -q → 83 passed
```

### 阶段 B — 多租户与计费

```
phase B ok
注册返回 tenant_id: t_7f786d4b（自动建租户，role=owner）
/api/usage → ask quota=100 / storage_gb / compute_units / tokens 四项
/api/plans → free / pro / team / enterprise
switch 非成员 → 403
无卡升级 → 402 payment_method_required
绑卡后升级成功 → subscription_id=2, plan_id=pro, period_end=2027-01-18
```

### 阶段 C — 联邦与 DHT

```
phase C ok
publish 成功；star 首次 true / 二次 false（幂等）
catalog 中 star_count=1，fork 后 forked_count=1
find_nearest("n_a",2)[0]["node_id"] == "n_a"
/api/dht/nodes → 2 条
```

### 阶段 D — 多端与入口

| 验收项 | 结果 |
| --- | --- |
| HUD 三页 + 静态资源 | `/hud/` `/hud/index.html` `/hud/universe.html` `/hud/control.html` `/hud/app.css` `/hud/app.js` 全部 200（截图 `docs/screenshots/hud-{index,universe,control}.png`） |
| 星图实时 | 4 世界 / 2 节点渲染正常；点击世界连 `/ws/worlds/{id}`，`joined` 与事件帧入列并闪烁 |
| PC 控制 | `ls` 200（越界路径返回 `path_outside_allowed_roots`→403）；`run echo hello` → `exit=0, stdout="hello"`；`rm -rf /` → 403 |
| CLI | `status` / `worlds` / `capture`（capture_id=1）实跑通过；`search/scan/import/usage` 命令齐备 |
| MCP | `try_run_mcp()` → FastMCP，`list_tools()` = **7**：search_knowledge / get_file / list_recent / timeline_query / create_file_via_mcp / create_capture_via_mcp / add_tag_via_mcp；实调 capture 写入成功（capture_id=2） |
| PWA | `/static/manifest.webmanifest` 与 `/static/icons/icon-192.png` 均 200，`sw.js` 为 wb-v2 策略（`/api/`、`/metrics` 不缓存，导航失败回落 offline.html） |
| 扩展 | `extension/manifest.json`（MV3）+ background/popup/options/content/README 齐备，图标 16/48/128 已生成 |
| 回归 | `pytest -q` → 83 passed |

### 阶段 E — 可观测性与交付

```
/api/health → {"ok":true,"files":1,"chunks":1,"schema_versions":57,
               "degraded":false,"degraded_reasons":[],"tasks_running":8,"quota_alerts_24h":0}

/metrics 新指标均已注册并实打点：
wb_ask_seconds_v2_count{result="ok",stage="total"} 1.0
wb_pack_failure_total{reason="pack_not_found"} 1.0
wb_order_success_total / wb_payment_callback_seconds 已埋点（升级成功、回调、订单转 paid 时触发）
```

降级判定口径：`quota_alerts` 近 24h 有告警，或已启动的调度器存活任务数 < 预期任务数（当前 8 项）即 `degraded=true`。

## 四、DoD 勾选

| # | 要求 | 状态 | 依据 |
| --- | --- | --- | --- |
| 1 | 五阶段全部实现 | ✅ | 本回执第三节 |
| 2 | `pytest -q` 全过 | ✅ | 83 passed（D、E 阶段各跑一次） |
| 3 | 验收矩阵全过 | ✅ | 25/25 ALL PASS |
| 4 | 迁移幂等可重放 | ✅ | `migrate.py` → applied=1 skipped=56 failed=0；重复执行为 skipped |
| 5 | 多租户隔离 | ✅ | 跨租户 403，注册自动建租户 |
| 6 | 配额可计量可告警 | ✅ | `/api/usage` 四项，`quota_alerts` 写入 24h 判定 |
| 7 | 世界可 Fork / 可联邦 | ✅ | fork_records、catalog forked_count、DHT announce、relay 入站 |
| 8 | 事件链可校验 | ✅ | sha256(prev+body) 链式，WS 回填不重复 |
| 9 | 五端可入口 | ✅ | Web/PWA、扩展、CLI、MCP、HUD 逐项验证 |
| 10 | PC 控制默认安全 | ✅ | 全拒 + 白名单 + 元字符拦 + 审计 + 2FA 步进校验 |
| 11 | 指标可观测 | ✅ | 四个新指标实打点 |
| 12 | CI 可跑 | ⚠️ | `.github/workflows/ci.yml` 已改（py3.12 + compileall + 迁移 + schema + pytest + 导入冒烟 + 静态产物检查），**未在 GitHub 实跑**（本机无远端） |
| 13 | 讲解站可看 | ✅（静态）/ ⚠️（VitePress） | `site/index.html` 已渲染验证并挂 `/site`；VitePress `docs:build` 未执行（无 npm） |
| 14 | 回执文档 | ✅ | 本文件 |

图例：✅ 已验证；⚠️ 已交付但受环境限制未做端到端验证。

## 五、偏差与限制（必读）

1. **未按实施单直接重写四文件**：盲替换会打断既有 83 个用例（`test_ws_world` 依赖 `/api/worlds` 匿名字段，`test_sync_lww` 依赖 lamport `merge`）。改为扩展 + 新增 `hlc_sync`、`/ws/worlds/{id}`，`sync_lww` 以 `hlc_` 前缀 re-export。
2. **`worlds` 表无 `id` 列**：实施单示例 SQL 的 `SELECT id FROM worlds` 会 500，全部改为 `world_id` / `rowid AS id`，排序 `created_at DESC, world_id DESC`。
3. **SQLite 不允许非常量默认值**：`ALTER TABLE ... ADD COLUMN updated_at TEXT DEFAULT (datetime('now'))` 报错，改为常量默认 + 事后 `UPDATE`。
4. **`quota_alerts` 唯一约束不能用表达式**：改为显式 `alert_date` 列 + `UNIQUE(tenant_id, metric, threshold_pct, alert_date)`。
5. **没有 `task_heartbeats` 表**：health 的降级判定改用同进程 `_tasks` 存活数 + `quota_alerts` 24h 计数；跨进程/多 worker 部署需补心跳表（见遗留项）。
6. **Windows 内建命令**：`echo/dir/type/date` 无独立 exe，`run_command` 对这四个走 `cmd /c`，并禁止 `& | > < ^ %` 与换行，等价单条命令；其余命令仍 `shell=False`。
7. **`mcp` 2.x 破坏兼容**：`FastMCP` 改名，`requirements.txt` 锁 `mcp>=1.2,<2`；未锁会导致 7 工具静默降级为 0（服务端返回 None）。
8. **CLI `search` 语义修正**：原实现打的是目录扫描接口，已改为全文检索（`/api/search?limit=`），目录扫描独立为 `wb scan`。
9. **`scripts/build.ps1`（PyInstaller）仍未验证**。
10. **本机无 npm**：VitePress 只交付结构与配置，构建与预览未验证。

## 六、遗留项（第 10 节 8 项）

| # | 遗留项 | 现状 | 建议下一步 |
| --- | --- | --- | --- |
| 1 | 真实验签（支付宝 RSA2 / 微信 APIv3） | 代码链路保留在 `providers/alipay.py`、`wechat.py`，默认走 mock | 配商户证书 + 沙箱回调压测 |
| 2 | PC 截图 / OCR | 未做 | 加 `pc_control.screenshot()`（Pillow + mss）+ 区域 OCR |
| 3 | 原生移动端 | 未做 | 先 PWA 安装验证，再考虑壳 |
| 4 | WebRTC 实时 | 未做，现用 WebSocket | 多人协同时再引入 |
| 5 | 完整 Kademlia | 现为 K 近邻 + 显式中继 | 补 k-bucket 与迭代查找 |
| 6 | 3D 渲染 | 星图为 2D canvas | 数据量 > 200 节点时上 WebGL |
| 7 | 网站 i18n | 仅中文 | 加 `en` 目录与语言切换 |
| 8 | 跨进程任务心跳 | 无 `task_heartbeats` 表 | 新增迁移 + 调度器写心跳，health 改查表 |

## 七、复现命令

```powershell
cd D:\wasily-work\ai-workbench
.\.venv\Scripts\python.exe scripts\migrate.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\acceptance_matrix.py
Start-Process .\.venv\Scripts\python.exe -ArgumentList '-m','app.main' -WindowStyle Hidden
# /api/health  /metrics  /hud/  /site/
```

## 八、补丁：工作台功能补齐（2026-12-19 追加）

首版 `web/app.html` 只是外壳（7 个只读视图、无上传、搜索点不开结果、6 个 449 字节空页）。本次补齐：

| 项 | 改动 | 验证 |
| --- | --- | --- |
| 上传 | 新增 `POST /api/files/upload`（multipart 多文件，≤50MB，保留原始文件名，临时文件即时清理） | `tests/test_upload.py` 2 例通过；实传 `上传用例.md` 后 FTS 命中「喙鲸」 |
| 工作台 | `web/app.html` 重写为 9 视图（首页/文件/搜索 AI/收件箱/世界/工单/合规/用量计费/设置），全部接真实接口 | 无头 Edge 截图 `app-{home,files,search,inbox,worlds,tickets,compliance,billing,settings}.png` |
| 鉴权头 | 修正前端把局域网 token 发成 `X-Workbench-Token`（服务端读 `X-LAN-Token`）导致除健康检查外全部 401 的 bug | 修正后 `/api/files/list`、`/api/worlds`、`/api/usage` 均 200 |
| 用量字段 | `/api/usage` 实际返回 `metrics`（原前端读 `items`，永远显示"—"） | 计费页四项进度条正常 |
| 一键登录 | `?bearer=<token>` 写入 localStorage 并从地址栏抹掉；`?tenant=` 直传租户 | 截图链路即用此方式登录 |
| 占位页 | 6 个 449 字节空页（dashboard/licensing/compliance/universe/world_runner/rules）统一跳转到对应视图 | 各页均落到 `app.html#…` |
| PWA | `sw.js` 缓存版本 `wb-v2 → wb-v3`，避免客户端继续用旧外壳 | 新装设备加载新版 |
| 回归 | `pytest -q` → **85 passed**（原 83 + 上传 2 例） | 实际输出 |

已知保留：`/api/usage` 在未绑定租户的账号（如直接 `X-User-Id: 1`）返回 400，前端已给出「没有绑定租户」的引导文案；`/api/admin/tickets` 目前对所有已认证用户可读，生产需按 `docs/PERMISSIONS.md` 收口。

## 九、交付物清单

| 类别 | 路径 |
| --- | --- |
| 宇宙 | `app/worlds_api.py`、`ws_world.py`、`relay.py`、`hlc_sync.py`、`sync_lww.py`、`worlds/…`（053） |
| 租户计费 | `app/tenant.py`、`quota.py`、`tenant_api.py`、`providers/pay_{alipay,wechat}.py`（054/055） |
| 联邦 DHT | `app/dht_p2p.py`、`dht_api.py`（056/057） |
| 多端 | `extension/`、`web/{manifest.webmanifest,sw.js,offline.html,icons/}`、`cli/wb.py`、`pyproject.toml`、`app/mcp_server.py`、`daemon/main.py` |
| PC 控制 | `app/pc_control.py`、`pc_control_api.py`、`migrations/058_pc_control.sql` |
| HUD | `hud/{index,universe,control}.html`、`app.css`、`app.js` |
| 讲解站 | `site/index.html`、`site/docs/**`、`site/.vitepress/config.ts`、`site/package.json`、`site/LICENSE` |
| 观测 / CI | `app/metrics.py`、`app/main.py`（health degraded + `/hud` `/site` 挂载）、`.github/workflows/ci.yml` |
| 截图 | `docs/screenshots/hud-{index,universe,control}.png`、`site-home.png` |

