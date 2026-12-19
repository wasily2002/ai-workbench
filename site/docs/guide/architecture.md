# 架构

## 分层

| 层 | 目录 / 文件 | 职责 |
| --- | --- | --- |
| 接入 | `web/`、`extension/`、`cli/`、`hud/` | 页面、PWA、浏览器扩展、CLI、可视化面板 |
| 接口 | `app/*_api.py`、`app/ws_*.py`、`app/mcp_server.py` | REST / WebSocket / MCP |
| 领域 | `app/ingest.py`、`search.py`、`ask.py`、`inbox*`、`tickets*`、`compliance*`、`contracts*` | 业务动作 |
| 联邦 | `app/worlds_api.py`、`ws_world.py`、`relay.py`、`dht_p2p.py`、`hlc_sync.py`、`sync_lww.py` | 世界、事件、DHT、同步 |
| 租户 | `app/tenant.py`、`quota.py`、`tenant_api.py` | 租户解析、配额计量、套餐 |
| 存储 | `app/db.py`、`app/migrations/*.sql` | 连接、迁移、幂等执行 |

## 关键调用链

### 抓取 → 入库 → 可检索

1. 扩展 / CLI / MCP 调 `POST /api/inbox/capture`，携带 `client_capture_id`（幂等键）。
2. 收件箱写入 `captures`，标记来源（extension / cli / mcp）。
3. 归类到文件后进入 `files / chunks`，由 jieba + FTS5 建索引。
4. `GET /api/search?q=` 返回命中分片，`POST /api/ask` 走 RAG 组织答案。

### 世界事件

1. `POST /api/worlds`（upsert）写 `worlds`，同时尽最大努力写 `world_catalog`。
2. 任何成员动作调用 `_emit_event`：`hash = sha256(prev_hash + body)` 链式落 `world_events`。
3. `fanout_loop()` 每秒扫描新增事件，向 `/ws/worlds/{id}` 订阅者广播，并尝试 `relay.forward_world_event`。
4. 客户端断开重连时回填最近 20 条并把游标推进到最大 id，避免重复。

### 同步

`hlc_sync` 提供 HLC 时间戳与 `lww_state` 的 get / put / merge / export / sync_from_remote；
`sync_lww` 保留原有 lamport 版 `merge()`，并以 `hlc_` 前缀 re-export，二者互不覆盖。

## 路由挂载约定

- `_autoload_routers()` 只自动挂 `*_api.py`；`ws_world`、`daemon`、`hud`、`site` 需显式 `include_router` / `mount`。
- 鉴权中间件在最外层，`_autoload_routers` 之后安装；`/` 前缀不是全放行，白名单逐条列出。
- 查真实路由表用 `app.openapi()["paths"]`（`app.routes` 里的 `_IncludedRouter` 没有 `.path`）。
