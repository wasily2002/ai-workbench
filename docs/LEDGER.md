# 世界账本（P6-5）

`world_events` 从「写入时排过队」升级为**任何人可独立复算**的事件链。核心变化只有一句：
哈希的输入全部落库，因此每一行都能用库里的数据重新算出来，算不出来就是被改过。

## 1. 哈希口径

```
body_json = {"actor","event_type","payload","seq","ts","world_id"}
            json.dumps(sort_keys=True, ensure_ascii=False, separators=(",",":"))
hash      = sha256(prev_hash_hex + body_json_utf8)      # 创世 prev_hash = "0"*64
```

- `ts` 就是落库的 `created_at`（UTC，`YYYY-MM-DD HH:MM:SS`），不再"算进哈希却不存"。
- `seq` 由 `world_heads` 表维护，每世界从 1 单调递增；漏行 → `seq_gap`。
- `prev_hash` 指向上一行 → 插行/换行/删行 → `prev_hash_mismatch`。
- 只改了 `payload_json` 展示列而没改 `body_json` → `body_column_mismatch`（防止"显示一套、签名另一套"）。

## 2. 三层校验

| 函数 | 检查什么 | 断点返回 |
|---|---|---|
| `ledger.verify_chain` | 逐行重算 hash、seq 连续、prev 指针、body 与列一致、头指针 | `hash_mismatch` / `seq_gap` / `prev_hash_mismatch` / `body_column_mismatch` / `head_pointer_mismatch` |
| `ledger.detect_forks` | 同 `seq` 多版本、同 `prev_hash` 多后继 | `duplicate_seq` / `multiple_children` |
| `ledger.verify_remote` | 拿对端导出的 `body_json+hash` 在**本地**重算，不采信对端结论 | `seq_gap` / `prev_hash_mismatch` / `hash_mismatch` / `head_mismatch` |

## 2.5 事件签名（P6-6，谁写的）

链只证明"没被改过"，签名再补"是谁写的/背书的"。签名对象是 `(world_id, seq, hash)`：

```
message = "wb-event:<world_id>:<seq>:<hash>"
sig     = base64url(ES256 raw r||s)      # 节点身份私钥
did     = did:wb:<base64url(sha256(canonical_jwk))[:22]>   # 由公钥派生，无需注册
```

- 节点身份密钥：`<WORKBENCH_WORKSPACE>/node_key.pem`（默认 `~/.ai-workbench/node_key.pem`），首次自动生成、POSIX 0600；可用 `WORKBENCH_NODE_KEY_PATH` 指定。
- `GET /node/info` 新增 `did` 字段，对端据此知道"这个节点是谁"。
- 导出体新增 `signers:[{did, public_key}]`；校验方**只认导出体里列出的公钥**，且公钥必须能派生出同一个 DID——自带一把假公钥不给过。
- 签名不参与哈希，所以**可以给历史事件补背书**而不改链：`scripts/ledger_attest.py`。
- `verify_chain` / `verify_remote` 会统计 `signed` / `unsigned`；`strict=True` 时未签名行判失败（`unsigned_event`）。

## 3. 接口

租户侧（只读，成员或同租户或 public 世界可读）：

```
GET /api/worlds/{world_id}/ledger                 → {ok,count,head_hash,head,error,forks}
GET /api/worlds/{world_id}/ledger/events?since_seq=&limit=
```

节点侧（`node_guard` 把关，DID 签名优先）：

```
GET /node/world/{world_id}/events?since_seq=0&limit=200
GET /node/world/{world_id}/verify
```

导出格式：

```json
{"world_id":"w_x","head":{"seq":3,"hash":"…"},"chain_version":2,
 "events":[{"seq":1,"hash":"…","prev_hash":"000…0","body_json":"{…}","did":null,"signature":null}],
 "has_more":false}
```

## 4. 一次跨节点验证

```python
import httpx
from app.ledger import verify_remote

p = httpx.get("http://10.0.0.5:8010/node/world/w_lib_t_d2336071/events", params={"limit": 1000}).json()
print(verify_remote(p["events"], p["head"]["hash"]))
# {'ok': True, 'count': 3722, 'head_hash': '…', 'error': None}
```

对方说自己 `ok: true` 不算数——判决权在下载方，因为重算发生在本地。

## 5. 旧数据

v1 行的哈希输入含未落库的 `ts`，无法复算。迁移 `065_world_ledger.sql` 只加列，重建交给脚本：

```powershell
.\\.venv\\Scripts\\python.exe scripts\\ledger_backfill.py --dry-run   # 看会改多少
.\\.venv\\Scripts\\python.exe scripts\\ledger_backfill.py            # 真跑（幂等）
```

脚本按 `created_at` 重新分配 `seq`、重算 `hash/prev_hash`、写 `world_heads`，最后对每个世界跑
`verify_chain` + `detect_forks`，有异常退出码非 0。本机实测：5 个世界 / 3731 条，全部 `ok: true`、`forks: 0`。

补完链再用节点密钥给历史行背书（签名不在哈希里，因此幂等、不改链）：

```powershell
.\.venv\Scripts\python.exe scripts\ledger_attest.py --dry-run
.\.venv\Scripts\python.exe scripts\ledger_attest.py
```

本机实测：3910 条 + 新增 4 条补签，全部 `signed=all, unsigned=0`。

## 5.5 中继事件也进本地链

`POST /api/relay/world_event` 以前直接把对端的 `hash/prev_hash` 原样插入，`seq` 为空、也不参与本地链。
现在改为走 `ledger.append_event`：本地重新分配 `seq`、重算 `hash`、签名，把对端原始 `hash` 记进
payload 的 `remote_hash`（`relayed_from` 记来源节点）。语义变成"本节点对收到这条事件的背书"，
而不是"复读对方的哈希"。

## 6. 本期边界

- 未做：Merkle 化（当前 O(n) 全链重算 + 逐条验签，3900 条约 300ms，面板每 15s 跑一次可接受；世界规模再大要改默克尔树或增量校验）；链上锚定；密钥轮换（换 `node_key.pem` 后旧签名仍可验，因为公钥随导出体走，但需要保留旧公钥或让对端缓存）。
- 签名语义边界：`did` 是"谁背书"，不是"谁发起"——`actor` 仍是业务操作人；节点替用户背书不代表用户本人的不可否认性。
- 已知：`seq` 重复只在 `detect_forks` 里报，`verify_chain` 会先因 `seq_gap` 或 `prev_hash_mismatch` 失败——两者都算"不通过"，不影响判定。
- 多写者并发：`world_heads` 用读-改-写，未加事务级 CAS；单进程 uvicorn 下安全，多进程部署前需改成 `UPDATE world_heads SET seq=? WHERE head_hash=?` 的乐观锁。
