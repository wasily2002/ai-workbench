# 节点契约（P6-3）· `wb-node/1`

AI Workbench 的组网不做中心注册：任何一个节点只要实现下面四个接口，别的节点就能把它当成邻居，按内容地址互相取文件、互相通告世界。协议版本写在响应体里，做加法式演进。

## 通用约定

- 传输：HTTP/1.1，JSON 请求/响应（`/node/fetch` 例外，返回二进制）。
- 身份：`node_id` 是节点自报的稳定标识（默认取 `WORKBENCH_NODE_ID`，未设置则为 `local`）。
- 鉴权（P6-4 起，DID 签名优先）：
  - **节点间**用 DID 私钥签每个请求（见下节「请求签名」），对端用公钥验签，不共享任何密钥；
  - 浏览器/脚本这类拿不到私钥的调用方，仍可用 `X-LAN-Token` 或 `Authorization: Bearer <token>`（需服务端配置了 `WORKBENCH_API_TOKEN`）；
  - 两者都没有且未配置 token（开发模式）时放行。
- 错误：HTTP 状态码 + `{"detail": "<snake_case_code>"}`，例如 `cid_not_found`、`endpoint_must_be_http`。
- 幂等：`/node/announce` 可重复调用（同 `node_id` 走 upsert 刷新 `last_seen`）。

## 请求签名（`X-WB-SIG`）

```
wb-node-req:<METHOD>:<path?query>:<sha256(body) hex>:<ts>:<nonce>
```

| 头 | 说明 |
|---|---|
| `X-WB-DID` | `did:wb:…`，对方已登记的公钥身份（P6-1 派生，无需注册中心） |
| `X-WB-TS` | Unix 秒，允许 ±300s 时钟偏移 |
| `X-WB-NONCE` | 随机串，服务端 TTL 300s 内拒绝重复（防重放） |
| `X-WB-SIG` | `base64url(ES256 raw r\|\|s 64B)`，DER 也接受 |

失败一律 `401`，`detail` 取值：`unknown_did`、`missing_signature`、`bad_signature`、`clock_skew`、`replayed_nonce`。

签名服务端实现：`app/node_auth.py`（`node_guard` 依赖 + `sign_request()` 客户端辅助，测试也用它）。
验签只认 P-256 / SHA-256，且 body 必须参与签名——改一个字节或换一个路径都会 `bad_signature`。

### 一次带签名的调用

```python
from cryptography.hazmat.primitives.asymmetric import ec
from app.did_auth import b64u_encode, did_from_jwk
from app.node_auth import sign_request
import httpx

key = ec.generate_private_key(ec.SECP256R1())
n = key.public_key().public_numbers()
jwk = {"crv": "P-256", "kty": "EC",
       "x": b64u_encode(n.x.to_bytes(32, "big")), "y": b64u_encode(n.y.to_bytes(32, "big"))}
did = did_from_jwk(jwk)          # 首次使用前在自己的库里 ensure_user 登记公钥

h = sign_request(key, did, "GET", "/node/info")
print(httpx.get("http://10.0.0.5:8010/node/info", headers=h).json()["auth_mode"])  # did
```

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
- 本期未做：分片传输、限速与配额、节点能力协商后的路由选择。计划在 P6-5。

## 测试

```
tests/test_node_api.py    # info / announce+peers / fetch 往返与错误码
.\.venv\Scripts\python.exe -m pytest tests\test_node_api.py -q
```
