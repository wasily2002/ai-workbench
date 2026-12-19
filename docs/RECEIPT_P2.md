# P2 验收回执：沙箱 · 插件模板 · 校验 CLI · CI

> 依据《AI Workbench v5.0 实施单》P2，与 P1（`docs/RECEIPT_5_0.md`）连续。
> 日期：2026-12-19 ｜ 分支：main ｜ 前置提交：`71928c7`

## 1. 交付物

| # | 文件 | 说明 |
|---|---|---|
| 1 | `app/plugin_sandbox.py` | 静态校验 `validate_source()` + 独立进程 `run_on_tick()`（5s 超时杀进程、网络门禁、stdout JSON 帧） |
| 2 | `app/builtin_plugins/sim_clock.py` | 改为纯函数沙箱版：`on_tick` 只返回 `{tick, events}`，无 `app.db` 依赖 |
| 3 | `app/plugins.py` | `tick_world` 全量改走沙箱：`tick_no` 取 `world_tick_state+1`、逐事件 `_emit_event`、`tick_timeout`/`tick_error` 审计、fired 带 `elapsed_ms` |
| 4 | `hud/js/plugin-sandbox.js` | 浏览器 Web Worker 沙箱：`WBPluginSandbox`，白名单 `wb.api`、三 slot 挂载、violation 上报 |
| 5 | `hud/js/plugin-sandbox-selftest.js` | 沙箱自检脚本（越权/放行各一条） |
| 6 | `hud/plugins.html` | 新增「沙箱自检」按钮与结果行 |
| 7 | `workbench-plugin-template/` | `manifest.json` / `plugin.py` / `client.js` / `README.md` / `.github/workflows/validate.yml` |
| 8 | `cli/wb_plugin.py` + `cli/__init__.py` | `wb-plugin validate <dir>` / `wb-plugin hash <dir>` |
| 9 | `pyproject.toml` | 新增 `[project.scripts] wb-plugin = "cli.wb_plugin:main"` |
| 10 | `.github/workflows/ci.yml` | Pytest 前新增 `Validate plugins (manifest / entry AST / client)` |
| 11 | `tests/test_plugin_sandbox.py` | 6 条：禁 import sqlite3 / 禁 `from app.db` / 内置时钟正常 tick / 慢插件超时被杀 / `net:outbound` 门禁 / 禁用源码拦截 |
| 12 | `docs/PLUGIN_SPEC.md` §7.1–7.2 | 沙箱实现细节落到规范 |
| 13 | `docs/screenshots/hud-plugins.png` | 插件页（含沙箱自检入口） |

## 2. DoD 核对

| 项 | 结果 | 证据 |
|---|---|---|
| 浏览器沙箱只暴露白名单 API | ✅ | 无头 Edge dump-dom：`banned_ok:api_not_allowed:/api/plugins`、`events_ok:whitelist_pass` |
| UI 只能挂三 slot | ✅ | 同次自检 `violation:uievil-slot` |
| 服务端 sim 子进程隔离 | ✅ | tick 走 `python -I` 子进程，`elapsed_ms≈83–270` |
| 5s 超时被杀 + 审计 | ✅ | 慢插件墙钟 5130ms，`plugin_events(tick_timeout, {error:"timeout", elapsed_ms:5015})`，无 `clock` 之外事件写入 |
| 插件模板可用 | ✅ | `validate workbench-plugin-template` → `OK sim.demo v0.1.0` |
| CLI 校验 | ✅ | 缺失 `api.tick` 时先 FAIL（`sim_requires_tick`），补齐后 OK；内置 `view.fps` 亦 OK |
| CI 跑 validate | ⏳ | 工作流已改，待 push 后跑（本地同命令通过） |
| 不破坏既有 API/DB | ✅ | 无新迁移；`pytest -q` 105 passed（原 99 + P2 6） |

## 3. 复跑命令

```powershell
cd D:\wasily-work\ai-workbench
# 校验 CLI
.\.venv\Scripts\python.exe -m cli.wb_plugin validate workbench-plugin-template
# 测试
Remove-Item "$env:TEMP\ai-workbench-test" -Recurse -Force -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m pytest -q
# 起服务（8000 被占用时换 8010）
Start-Process .\.venv\Scripts\python.exe -ArgumentList '-m','uvicorn','app.main:app','--port','8010'
# 沙箱 tick 与超时审计
curl.exe -s -X POST "http://127.0.0.1:8010/api/worlds/w_lib_t_d2336071/tick" -H "X-Tenant-Id: t_d2336071"
python -c "import sqlite3,os;c=sqlite3.connect(os.path.expanduser('~/.ai-workbench/index/metadata.db'));print(c.execute(\"select plugin_id,event_type,payload_json from plugin_events order by id desc limit 3\").fetchall())"
```

浏览器：`/hud/plugins.html?token=…&tenant=t_d2336071` → 点「沙箱自检」应提示「沙箱自检通过」。

## 4. 偏离与遗留

- **D7 沙箱实现用 subprocess 而非 WASM**：v5.0 允许「子进程或 WASM」二选一；subprocess 跨平台稳定，WASM 留到 P4 插件市场做不可信第三方时启用。
- **D8 无 `on_event` 广播通道**：当前只实现 `on_tick`；世界事件推送到插件（server→sim）在 P3 与 ViewMode 一起做。
- **D9 冷启动成本**：每次 tick 启动 python ≈80–270ms；`tick_seconds` 建议 ≥5s。常驻 worker 池列入 P4。
- **D10 端口占用**：本机 `:8000` 被其他项目占用，验收改用 `:8010`，不影响代码。
- **待办**：`71928c7` 与本 P2 提交仍未推送到 GitHub（`github.com:443` 不通），CI 未跑。
