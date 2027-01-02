# R252 — 「链数据读取失败：Not Found」根因与处置

## 用户看到的现象

打开「门牌号链 3D 页」，画面底部只写一行：**链数据读取失败：Not Found**。

## 根因（不是链坏了）

`Not Found` 是 FastAPI 对**路由根本不存在**的默认回复。实际是本机 8010 上跑的那个进程**启动失败**
——`app/` 下所有 `*_api` 路由模块（`chain_api`、`fm_api`、`mail_*_api`、`ui_prefs` 等）一个都没挂上，
只剩 `main.py` 自带的 `/api/health` 与静态页活着；数据库 schema 也停在 118，迁移 120/121/122 全是 pending。

也就是说：**页面是新的，后端是残的** —— 页面请求 `/api/chain/blocks`，服务端回「没这个路由」，于是前端把它当成「链读取失败」。

顺带确认：**8000 端口不属于本项目**（是 `d:\煮饭仔点餐\...\AI\api_server.py` 那个服务，回 `{"error":"not found"}`），没有动它。

## 处置

1. **先备份用户库**：`C:\Users\Administrator\.ai-workbench\index\backup-r252\metadata-20270102-214935.db`
   + 同戳 `-wal` / `-shm`（库 333 MB，含 180 封邮件、268 个文件索引）。
2. **杀旧进程**（PID 19736）→ 用当前代码 `uvicorn app.main:app --host 127.0.0.1 --port 8010` 重启。
   新进程健康检查：`degraded:false`、`schema_ok:true`、`schema_version:"122"`、`schema_pending:[]`。
3. `/api/chain/blocks`、`/api/chain/stats`、`/api/chain/validators`、`/api/fm/roots`、`/api/ui/prefs` 全部 **200**。
4. 浏览器实测 `http://127.0.0.1:8010/hud/chain3d.html`：`WBCHAIN.ready` 置位、底栏正常出数，
   画面显示「这条链还是空的」并给出三个下一步按钮，不再有 Not Found。

## 代码侧顺手补的两处（防止同类故障再次表现为莫名其妙的 Not Found）

- `app/main.py`：新增 `ROUTER_FAILURES`，`_autoload_routers()` 把 `import app` 失败与每个 `*_api`
  加载失败都记进列表；`/api/health` 返回 `routers_failed:[...]`，并计入 `degraded_reasons`
  （`routers_failed:xxx_api`）。以后页面一出错，先看健康检查就知道是「进程没挂路由」而不是「数据坏了」。
- `hud/js/chain3d.js`：`api()` 遇到 `/api/chain/*` 的 404，抛人话：
  「链接口没挂上（服务进程是旧版或启动时路由没加载成功）— 到 /api/health 看 routers_failed，把工作台进程重启一次即可」。

## 现状说明（要跟用户讲清的事实）

这条链在**这个数据目录里是空的**：`chain_blocks / chain_txs / chain_addresses / chain_peers` 都是 0 行，
而 `mail_msgs` 有 180 行。所以页面现在显示高度 0 是**真实数据**，不是渲染失败。
页面上的「铸第一块」会把待打包交易封成 #1 块；发门牌号邮件（出站后点「上链」）、登记 `@wb` 门牌号也会产生交易。

## 取证

- `scripts/` 无新增；沿用 `scripts/wb_shot.py` 的 `wb_session`（系统 Chrome）。
- 新测试 `tests/test_r252_chain_health.py`：健康检查必须有 `routers_failed`、链三条读接口必须 200、
  链页源码必须有 404 人话提示。`pytest tests\test_r252_chain_health.py tests\test_r251_shell.py -q` → **23 passed**。
- `node --check hud\js\chain3d.js` 通过。
- 截图：`docs/screenshots/r252-a-chain-page.png`。

## 遗留

- 临时实例 **8067**（`D:\wbshots\r251ws2`）本轮结束前停掉。
- 待用户拍板的三件老账不变：汇率源、四张死表 DROP、`hud/index.html`/`micro.html`/`entity.html` 是否删。
