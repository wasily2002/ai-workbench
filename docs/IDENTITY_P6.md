# 身份与空间（P6）：DID 免密登录

目标：登录不再依赖「注册 + 管理员」，身份 = 本机密钥，空间 = 由身份派生。节点只校验签名，不知道也不保存私钥。

## 1. DID 格式

```
did:wb:<base64url(sha256(canonical_jwk))[:22]>
canonical_jwk = {"crv","kty","x","y"}   # P-256，固定字段与顺序，无空格
```

- 公钥相同 → DID 必然相同（内容寻址），不需要注册机构发放。
- 实现见 `app/did_auth.py:did_from_jwk`；浏览器端 `web/login.html` 用同一算法（WebCrypto + SHA-256）。

## 2. 登录流程（挑战-签名）

```
GET  /api/auth/did/challenge?did=...        → {did, nonce, alg:"ES256", expires_in:120, message}
POST /api/auth/did/login                     ← {did, public_key, nonce, signature, display_name?}
```

- `message = "wb-did-login:<did>:<nonce>"`，签名 = ECDSA P-256 / SHA-256，raw `r||s`（64 字节，WebCrypto 原生输出），也接受 DER。
- nonce 一次性、120 秒过期，验签成功即置 `used=1`，重放返回 `401 invalid_or_expired_challenge`。
- 服务端先由 `public_key` 反算 DID，与请求里的 `did` 不一致直接 `400 did_mismatch`（不做任何写操作）。
- 通过后：`ensure_user`（首次见到该 DID 时建用户，`password_hash` 为不可用占位符）→ `ensure_did_tenant` → 签发会话 token。
- 返回 `{token, user_id, username, did, tenant_id, is_new_identity}`。

## 3. 空间派生（P6-2）

```
tenant_id = "t_" + sha256(did)[:8]
```

- 同一身份在任何部署这套接口的节点上都会落到同一个 `tenant_id`，换节点不需要「迁移账号」。
- 首次登录自动建 `tenants` 行 + `tenant_members(owner)` + 免费订阅 + 默认世界（图书馆）。
- 映射记录在 `did_tenants`，可用 `GET /api/auth/did/tenants` 反查。

## 4. 数据表（`app/migrations/063_did_identity.sql`）

| 表 | 作用 |
|---|---|
| `did_identities` | DID → 公钥 / 关联 `users.id` / 最近登录时间 |
| `did_challenges` | 一次性 nonce，`used` 防重放 |
| `did_tenants` | DID → tenant_id（派生结果落库便于查询） |

不改动 `users` / `tenants` 既有列，密码登录继续可用（过渡期）。

## 5. 浏览器端

- 私钥由 `crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'}, false, ['sign','verify'])` 生成，`extractable=false`，存 IndexedDB（`wb_identity` / `keys` / `primary`），**不可导出、不上传**。
- 登录页主路径：有身份 → 「以本机身份进入」；无身份 → 「生成本机身份并进入」。密码表单保留作为过渡。
- 换机器 / 清浏览器数据 = 丢失身份，节点无法代找回；需要时可在旧身份下导出授权，或直接用密码账号。这是免密的代价，已在 UI 写明。

## 6. 已知边界

- 只支持 P-256（WebCrypto 通用）；Ed25519 待浏览器普遍支持后可加入 `ALLOWED_ALGS`。
- 未做密钥轮换 / 多设备授权（下一步：`did_identities` 支持一 DID 多设备公钥 + 授权签名）。
- 未接入链上锚定；`world_events` 已是 append-only，后续可加哈希链 + 节点签名做成可验证事件流。

## 6.1 P6-4 已落地：节点间用同一把身份签名

`/node/*` 不再依赖共享 token：节点用自己的 DID 私钥签每个请求，对端用公钥验签。

```
wb-node-req:<METHOD>:<path?query>:<sha256(body)>:<ts>:<nonce>
请求头：X-WB-DID / X-WB-TS / X-WB-NONCE / X-WB-SIG(base64url ES256 raw r||s)
```

- 实现：`app/node_auth.py`（`node_guard` 依赖 + `sign_request()` 客户端辅助）；`/node/` 从共享 token 白名单里移出，改由 `node_guard` 自己把关。
- 防重放：nonce 在 300s 内一次性；时钟偏移 > ±300s 直接 `clock_skew`。
- 公钥来源：`did_identities.public_key_jwk`，验签同时刷新 `last_seen_at`。
- 测试：`tests/test_node_auth.py` 6 条（正常/重放/偏移/未登记 DID/篡改目标/开启 token 后仍可用 DID）。

## 7. 验收

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_did_auth.py -q     # 7 passed
curl "http://127.0.0.1:8010/api/auth/did/challenge?did=did:wb:xxxx"
curl "http://127.0.0.1:8010/api/auth/did/tenants" -H "Authorization: Bearer <token>"
```
