# API 约定

## 鉴权

- Cookie 会话：`/login.html` 登录后浏览器自动携带。
- Bearer：`Authorization: Bearer <WORKBENCH_API_TOKEN>`。
- 开发调试：`ALLOW_X_USER_ID=true` 时可用 `X-User-Id`。
- 缺失凭据统一返回 `401 {"detail":"missing_credentials"}`。

## 租户

`X-Tenant-Id: t_xxxxxxxx`，缺省用当前用户的默认租户；跨租户访问返回 `403`。

## 幂等

写接口尽量带幂等键：

| 接口 | 幂等键 |
| --- | --- |
| `POST /api/inbox/capture` | `client_capture_id` |
| `POST /api/worlds` | `world_id`（同 id 走 upsert，不报 409） |
| `POST /api/pc/run` | 无（每次都记审计） |

## 主要资源

| 资源 | 路径 |
| --- | --- |
| 健康 | `GET /api/health` |
| 指标 | `GET /metrics` |
| 搜索 | `GET /api/search?q=&k=` |
| 问答 | `POST /api/ask` |
| 抓取 | `POST /api/inbox/capture`、`GET /api/inbox/list` |
| 上传 | `POST /api/files/upload`（multipart，字段 `files`，单文件 ≤ 50MB） |
| 文件 | `GET /api/files/list`、`POST /api/files/import`、`DELETE /api/files/{id}`、`POST /api/files/{id}/restore`、`GET /api/trash` |
| 世界 | `GET/POST /api/worlds`、`/api/worlds/{id}`、`join/leave/fork/publish/star`、`/subscriptions` |
| 目录 | `GET /api/worlds/catalog` |
| DHT | `POST /api/dht/announce`、`GET /api/dht/nodes`、`GET /api/dht/nearest` |
| 中继 | `POST /api/relay/world_event`、`GET /api/relay/failures` |
| 租户 | `GET /api/tenants`、`POST /api/tenants/switch/{tid}` |
| 计费 | `GET /api/usage`、`GET /api/plans`、`POST /api/subscription/upgrade` |
| PC 控制 | `POST /api/pc/ls`、`/api/pc/read`、`/api/pc/write`、`/api/pc/run`、`GET /api/pc/audit` |

完整清单见 `docs/API_INDEX.md`，或运行时 `GET /openapi.json`。

## 错误码

| 码 | 含义 |
| --- | --- |
| 401 | 未认证 / `step_up_required`（需 TOTP） |
| 402 | `payment_method_required`（升级套餐前先绑卡） |
| 403 | 租户非成员 / PC 控制越权 / 命令被拦 |
| 404 | 资源不存在 |
| 409 | 极少数显式冲突（世界同 id 走 upsert 不触发） |
| 422 | 参数校验失败 |
