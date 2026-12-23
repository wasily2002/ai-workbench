# R83 报告 · 撤回级联 + 信任表 + 两个真进程的跨节点实测

> 面向：`D:\wasily-work\ai-workbench`
> 本轮主线：R82 让凭证"能验通"，R83 回答"验通了还该不该认"——链被撤了怎么办、信任锚从哪来、
> 以及**用两个真实进程**（独立工作区/数据库/节点密钥/端口）跑一遍跨节点链路。

---

## 1. 自检：R82 留下的四处

| # | 问题 | 性质 |
|---|---|---|
| 1 | `trust` 只能当函数参数传，没有落库、没有审计 | 功能缺口：真实节点无法长期记住对端 |
| 2 | **撤回不存在**：撤链后，已签发且未过期的凭证仍然"有效" | 安全缺口：凭证一旦发出就等于永久授权（比 R81 的"无时效"还隐蔽） |
| 3 | `link_id` 是**本节点命名空间**里的自增号，跨节点会撞号 | 逻辑陷阱：拿本机的 `#1` 去判别人 `#1` 的生死 |
| 4 | `public` 观察不依赖链，凭证没有 `link_id` | 逻辑陷阱：不能因为"查不到链"就把公开观察判死 |

第 2 条最要紧：R81 加了时效、R82 加了链，但**没有任何一条路径能撤回已经发出去的凭证**。

---

## 2. 做了什么

### 2.1 迁移 `099_node_trust.sql`

- `node_trust(did UNIQUE, jwk_json, label, added_by, created_at, updated_at)`：只存**公钥**与信任关系，谁加的、什么时候加的都可查；
- `ix_entity_links_revoked(status, revoked_at)`：撤回清单按时间查要能走索引。

### 2.2 撤回与「活着的凭证」

- `entity.is_live(conn, link_id, expect_did=None)`：查这条链是否 active。
  **`expect_did` 是防撞号的关键**：`link_id` 只在产生它的节点库里唯一，给了 `expect_did` 就核对归属，对不上报 `foreign_link_id`，绝不能因为本机碰巧有同号链被撤过就把别人的凭证判死。
- `entity.revocations(conn, from_did=None)`：**可公开的撤回清单**，每条带 `ledger_seq / event_hash / event_signature`，第三方可与账本对照，不是某个节点口头说说。
- `verify_receipt(..., revoked=Set[int])`：命中即 `{ok: false, reason: "revoked"}`——密码学没坏，但它所属的链已经死了。
- `verify_chain(..., revoked=...)`：撤回状态只判 **origin**（链头），因为**一条链上所有跳共享同一个 `link_id`**，级联天然覆盖中继副本，不需要逐跳遍历。

### 2.3 信任锚落库

- `entity.trust_add / trust_list / trust_map / trust_remove`；
- `verify_chain(trust={...})` 语义修正：`trust is not None` 才进严格模式，**空表不等于"不校验"**（原来 `if trust:` 让空表静默退回 self_declared）；
- 新增：`trust` 非空时自动并入**本节点自己的** DID→JWK——自己永远信自己，否则严格模式连自己的中继都验不过（本轮踩到，见 §4.1）。

### 2.4 API

| 端点 | 说明 |
|---|---|
| `POST /api/entity/verify-live` | 凭证 + 撤回状态一起判；不给 `revoked` 时查本机库（同节点场景），`public` 凭证返回 `no_link_public` 而不是判死 |
| `POST /api/entity/verify-chain` | 新增 `strict`（用本机信任表当锚）与 `revoked`（跨节点由对方撤回清单提供） |
| `GET /api/entity/{did}/revocations` | 公开撤回清单，**无需登录** |
| `GET/POST /api/entity/trust`、`DELETE /api/entity/trust/{did}` | 信任表的增删查（只存公钥） |

### 2.5 界面

`hud/entity.html`：每个意识体加「撤回清单」按钮，列表项显示 `#link_id / 去向 / 已撤 / 账本序号 / 撤回时间`；撤链后的提示补了一句"这条链派生出的所有凭证——包括被其它节点中继过的副本——从这一刻起都该判死"。

### 2.6 两个真进程的跨节点实测 `scripts/r83_two_nodes.py`

起第二个 uvicorn（`WORKBENCH_WORKSPACE=D:\tmp-wb\nodeB`，端口 8011），**独立 SQLite、独立节点密钥、独立节点身份**；B 侧注册两个用户（拥有者 / 观察者 → 观察必须由"别人"发起，否则走 owner 分支拿不到 `link_id`，这点第一次跑就假绿了）。

---

## 3. 实测

`python scripts/r83_two_nodes.py` → `eval/results/r83-two-nodes.json`

```
A did: did:wb:FviI2gJK1MMqJQ64M9P-VY
B did: did:wb:mt3bncSSTd-FJCbIsDNo6X
```

| 检查 | 结果 |
|---|---|
| A 用 B 的公钥验 B 的单张凭证 | `ok / key_source = self_declared` |
| A 中继后两节点链 | `ok / hops 2 / **distinct_signers 2** / path = [B, A]` |
| 严格模式（信任表为空） | `origin:untrusted_signer` |
| 登记 B 公钥后严格模式 | `valid` |
| 撤回前 | `verify-live ok` |
| B 撤链 → A 拉 B 的撤回清单 → 同一份链 | **`origin:revoked`** |

时延（跨进程 HTTP，仍是回环，`n=20`）：

| 路径 | P50 | P95 |
|---|---|---|
| observe@B（准入 + 几何门 + 签名 + 落账） | 32.5 ms | 47.3 ms |
| witness@A（中继签一层） | 12.8 ms | 31.6 ms |
| chain2@A（2 跳验链） | 5.2 ms | 14.1 ms |

> `distinct_signers = 2` 这一条是 R82 做不到的：R82 的三把钥匙是同一个进程里 `derive_private_key` 造出来的，
> 现在是**两个操作系统进程、两把真实落盘的 PEM、两个数据库**，走真实 HTTP。

### 守卫测试

`tests/test_r83_revocation_trust.py`（9 条）：撤链后 `verify-live → revoked`（但 `verify-receipt` 仍 `ok`，证明是两条独立判据）、中继副本一起死、撤回清单公开可查且带账本序号、`is_live` 四种形态、信任表增删查、垃圾输入 400、严格模式用外部两把钥匙逐级放行、`public` 凭证不因无链被判死、跨节点同号 `link_id` 不被误判。
`test_r83 + test_r82 + test_r81 + test_r65` → **50 passed**。

---

## 4. 本轮踩的坑

1. **严格模式连自己的中继都验不过**：信任表里只登记了对端，中继签名者是本机 → `hop1:untrusted_signer`。修法是"自己永远信自己"，把本节点 DID→JWK 自动并入。教训：**信任模型要先想清楚"谁是我的起点"**。
2. **空信任表 ≠ 不校验**：`if trust:` 让 `{}` 静默退回"凭证自带公钥"，严格模式形同虚设。改成 `is not None`。
3. **`link_id` 跨节点撞号**：A 的 `#1` 和 B 的 `#1` 毫无关系。第一次跑 `verify-live` 就把 B 的凭证判成 `revoked`，因为 A 本地恰好有一条被撤的 `#1`。修法是 `expect_did` 核对 `from_did`，对不上报 `foreign_link_id`——**跨节点的"编号"永远要带命名空间**。
4. **`public` 凭证没有 `link_id`**：不能因为"查不到链"就判死；单独给 `no_link_public`。
5. **自己观察自己走 owner 分支**：拥有者观察自己的实体不产生 `link_id`，撤回级联永远测不到。测试与脚本都必须用"别人"来观察。

---

## 5. 回归

`test_r83 + test_r82_chain + test_r81_presence + test_r65_entity` → 50 passed；
`test_r82_visibility_parity`、`node --test tests/js` 仍绿；
服务 `/api/health` 200，A/B 两个进程同时在线互验。

---

## 6. 论文

升 **v1.8（32 页）**：新增 §6.8「撤回与信任锚：凭证的第二条命」四小节（撤回为什么必须存在 / 级联靠共享 link_id / 命名空间与 foreign_link_id / 信任锚落库与"自己信自己"），原 §6.8 顺延 §6.9；E6 状态补上撤回与信任锚；§9 路线图 R83 标为已完成，R84 四条。

---

## 7. 下一轮（R84）建议

1. **真实异地双机**：本轮两个进程都在本机回环。下一步把 B 部到云主机（`106.52.75.58`），测真实跨城 RTT 下的 200 ms 判据，并让 `node_trust` 参与节点发现（现在还要手工登记）。
2. **换检索专用编码器**（bge/gte 小模型量级）：语义层已连关四轮，索引与模型绑定，换模型重编一次即可。
3. **撤回的下游失效**：现在"撤回"要被验证方主动拉清单。要做的是**推送**——撤回事件进账本后由节点广播，订阅方本地标记失效（这就是"级联"的工程版）。
4. **渲染层真正闭环**：视锥外不请求描述，而不是先拉后判；顺带把每帧剔除从"统计"升级成"决定"。

---

## 8. 本轮未做（如实）

- 异地（跨机器/跨城）实测没做，仍是同机两进程。
- 撤回靠"拉"而不是"推"，没有订阅机制。
- 语义层、3D 渲染侧未改动。
