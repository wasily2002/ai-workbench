# 节点契约（P6-3）· `wb-node/1`

AI Workbench 的组网不做中心注册：任何一个节点只要实现下面四个接口，别的节点就能把它当成邻居，按内容地址互相取文件、互相通告世界。协议版本写在响应体里，做加法式演进。

## 通用约定

- 传输：HTTP/1.1，JSON 请求/响应（`/node/fetch` 例外，返回二进制）。
- 身份：`node_id` 是节点自报的稳定标识（默认取 `WORKBENCH_NODE_ID`，未设置则为 `local`）。
- 鉴权：服务端设置了 `WORKBENCH_API_TOKEN` 时，节点间调用需带 `X-LAN-Token: <token>` 或 `Authorization: Bearer <token>`；未设置即开发模式全放行。
- 错误：HTTP 状态码 + `{"detail": "<snake_case_code>"}`，例如 `cid_not_found`、`endpoint_must_be_http`。
- 幂等：`/node/announce` 可重复调用（同 `node_id` 走 upsert 刷新 `last_seen`）。

## 1) `GET /node/info`

节点自述。用来判断对端协议版本、能力、存量规模，做健康检查与容量规划。

```json
{
  "protocol": "wb-node/1",
  "node_id": "local",
  "started_at": "2026-12-20T00:10:16+00:00",
  "endpoint": "http://127.0.0.1:8010",
  "capabilities": ["node/info","node/peers","node/fetch","node/announce","dht","hud/overview"],
  "counts": {"worlds": 8, "files": 10, "chunks": 8, "blobs": 11, "blob_bytes": 750},
  "schema": {"applied": 63, "max_version": "064", "pending": []},
  "limits": {"fetch_max_bytes": 536870912, "list_limit": 200}
}
```

实现要求：`protocol` 必填且形如 `wb-node/<major>`；不认识的字段忽略，不允许多余字段导致失败。

## 2) `GET /node/peers?limit=200`

邻居列表：`dht_nodes` 里登记过的节点，加上本进程 `NEIGHBOR_NODES` 配置里尚未登记过的端点（状态标 `configured`）。

```json
{
  "protocol": "wb-node/1",
  "self": "local",
  "peers": [
    {"node_id": "n_a", "endpoint": "http://127.0.0.1:8001", "status": "online",
     "last_seen": "2026-12-19 09:40:45", "capability_json": "{}"}
  ]
}
```

`status` 取值：`online`（有心跳）、`offline`（超时被标记）、`configured`（仅配置未登记）。

## 3) `GET /node/fetch?cid=<sha256 hex>`

按内容地址取原始字节。`cid` 必须是 64 位小写十六进制（`sha256(内容)`），响应即文件本体，取回后调用方应重算 sha256 自校验。

- `200`：`Content-Type` 取 blob 记录的 mime；`ETag` / `X-Content-SHA256` = cid；`Cache-Control: immutable`。
- `400 cid_must_be_sha256_hex`：格式不对。
- `404 cid_not_found`：索引里没有这个 cid。
- `410 blob_file_missing`：索引有、磁盘文件丢了（数据不一致，需修复）。
- `409 blob_size_mismatch`：磁盘文件长度与索引不符（同上）。

## 4) `POST /node/announce`

对方向我登记；带 `world_id` 时顺带把世界公告转发给已配置的邻居（`relay.forward_dht_announce`）。

```json
{"node_id": "n_b", "endpoint": "http://10.0.0.5:8010",
 "capability": {"fetch": true}, "world_id": "w_lib_default", "manifest_hash": "…"}
```

```json
{"protocol": "wb-node/1", "node_id": "n_b", "endpoint": "http://10.0.0.5:8010", "forwarded": {"sent": 1}}
```

`endpoint` 必须是 `http://` / `https://`，否则 `400 endpoint_must_be_http`。

## 节点间一次完整交互

```bash
# A 自我介绍
curl -s http://127.0.0.1:8010/node/info | jq .counts

# B 向 A 登记自己
curl -s -X POST http://127.0.0.1:8010/node/announce \
  -H 'Content-Type: application/json' \
  -d '{"node_id":"n_b","endpoint":"http://127.0.0.1:8020"}'

# A 看邻居
curl -s http://127.0.0.1:8010/node/peers | jq '.peers[].node_id'

# 从 A 取一个文件（cid 来自导入返回的 sha）
curl -s -OJ "http://127.0.0.1:8010/node/fetch?cid=$(printf '%s' hello | sha256sum | cut -d' ' -f1)"

# 自校验
sha256sum <下载到的文件>
```

## 与既有接口的关系

| 既有 | 契约位置 |
|---|---|
| `POST /api/dht/announce` | `/node/announce` 是其稳定别名（多一层 endpoint 校验） |
| `GET /api/dht/nodes` | `/node/peers` 额外合并 `NEIGHBOR_NODES` 配置项 |
| 导入返回 `sha` | 即 `/node/fetch` 的 `cid` |
| `GET /api/health` | 存活探针；`/node/info` 用于能力协商 |

## 兼容与演进

- 只加字段、不改语义；删字段视为 major 升级（`wb-node/2`）。
- 调用方必须容忍未知字段与未知 `capabilities`。
- 本期未做：节点签名（`did:wb` 验签）、分片传输、限速与配额。计划在 P6-4 与多设备密钥轮换一起做。

## 测试

```
tests/test_node_api.py    # info / announce+peers / fetch 往返与错误码
.\.venv\Scripts\python.exe -m pytest tests\test_node_api.py -q
```
