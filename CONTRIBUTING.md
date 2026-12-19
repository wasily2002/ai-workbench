# 贡献指南（Contributing）

感谢参与 AI Workbench 插件生态。仓库位于 `github.com/wasily2002/ai-workbench`。

## 能贡献什么

| 类型 | 入口 | 说明 |
|---|---|---|
| 插件 | `workbench-plugin-template/` | sim（世界行为）/ view（视角）/ asset（资源）/ tool（AI·MCP 工具） |
| 运行时 | `app/plugin_sandbox.py`、`app/plugins.py` | 沙箱、权限、tick 调度 |
| 前端 | `hud/`、`hud/js/viewmodes/` | HUD、ViewMode、市场页 |
| 文档 | `docs/PLUGIN_SPEC.md` | 规范与兼容策略 |

## 插件提交流程

1. 从模板起项目：

   ```bash
   cp -r workbench-plugin-template my-plugin
   # 改 manifest.json 的 plugin_id / name / entry / permissions
   ```

2. 本地校验（必须通过）：

   ```bash
   python -m cli.wb_plugin validate my-plugin
   python -m pytest -q
   ```

3. 打包与签名：

   ```bash
   python -m cli.wb_plugin pack my-plugin -o dist/my-plugin-1.0.0.zip
   python -m cli.wb_plugin sign my-plugin --key /path/to/key.pem
   ```

4. 提 PR：使用 `.github/PULL_REQUEST_TEMPLATE.md`，附 `registry` 片段（id / version / sha256 / signature / public_key）与源码。
5. CI 会自动跑：`compileall` → `check_migrations` → `wb-plugin validate workbench-plugin-template` → `pytest` → 路由冒烟。

## 硬性约束（会被 CI / 沙箱拒绝）

- 服务端入口禁止 `import sqlite3 / subprocess / ctypes / socket / app.db`，禁止 `eval / exec / compile / __import__`；
- 客户端禁止 `eval(` / `new Function(` / `document.write(`；只能 `wb.api.get/post`（白名单）、`wb.ui.mount`（三个 slot）；
- 插件只返回事件，**不得直接写 `world_events`**；世界状态权威在服务端；
- 权限默认最小（`read:world` + `emit:events`）；`write:files / write:world / net:outbound / pc:control` 需用户授权并留 `plugin_events` 审计；
- `on_tick` 必须在 **5 秒**内返回，否则进程被杀并记 `tick_timeout`。

## 代码风格

- Python 3.11+，模块化，单文件不超过 ~800 行；新 API 走 `app/*_api.py` 自动挂载；
- 前端原生 ES module，不引 CDN（three 用 `web/vendor/` 本地副本），中文 UI + Noto Sans SC；
- 迁移只增不改：新增 `app/migrations/0NN_*.sql`，幂等。

## 提交信息

```
<scope>: <一句话>
例：plugins: 增加 sim.weather 子进程超时审计
```

## 许可

提交即表示同意以仓库根 `LICENSE`（Apache License 2.0）授权你的贡献；`LICENSE-PROPRIETARY.md` 列出的商业模块不接受外部贡献，除非另有书面约定。
