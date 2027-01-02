# R233 · 治理提案的生命周期：会过期、可撤回、改主意还能重提

**一句话**：R232 的提案一旦挂上去就永远挂着——quorum 里有人长期不投，名单就再也调不动。这一轮把它变成
有生命周期的东西：**到第 created+ttl 块还没过半自动作废**、**提案人可撤回**、**作废/撤回后同参数能重新提**。

---

## 1 规则

| 项 | 规则 | 为什么 |
|---|---|---|
| 有效期 | `ttl` 写进提案交易（默认 12 块，`WB_CHAIN_GOV_TTL` 只改默认值），`expires_height = created_height + ttl` | 过期高度必须能**只从链上算出来**；若用各节点本地配置，两端会给出不同的作废高度 |
| 过期 | `expires_height < 当前高度` 且仍 pending、未到生效高度 → `expired` | 过期是随高度推进的事实，不是谁的本地操作 |
| 定论优先 | 同一块里既有票、又正好该过期：**先算票再判过期** | 与 `_apply_effect` + `gov_apply_due` 的执行顺序一致，重放才不会打架 |
| 撤回 | 第三类治理交易 `gov_revoke`（payload：`proposal_id` / `revoker`），只有提案人、只在 pending 时有效 | 谁提的谁收；已经通过的不能撤（有定论就不能反悔） |
| 重新提案 | `proposal_id` 里加 `nonce = 提案将落入的块高` | 旧的过期/撤回后，高度已经往前走 → 同参数自然得到新 id；同一高度重复提交仍被去重 |
| 去重 | 「改谁成什么、名单没变」还挂着一份 pending 时，返回 `existed:true` 并指向那一份 | 防刷屏，但不挡「过期后重提」 |
| 投票闸 | 投已定论（通过/否决/过期/撤回）的提案 → 400 `proposal_closed` | 别让一张迟到的票改变已经落地的结论 |
| 空落地 | 目标本来就是这个角色 → `scope='noop'`，仍记 applied | 落不落地都要有记录，否则审计说不清 |

状态机：`pending →(过半) approved →(到 apply_height) applied`；`pending →(反对过半) rejected`；
`pending →(超期) expired`；`pending →(提案人撤回) revoked`。终态都不可再变。

---

## 2 改了什么

- `app/migrations/117_chain_gov_life.sql`（新）：`chain_gov_proposals` 加 `ttl` / `expires_height` /
  `revoked_height` 三列 + 过期扫描索引。
- `app/chain_core.py`：`GOV_TTL`；`KINDS` 加 `gov_revoke`；`_payload_ok` 补 `gov_proposal` 的 `ttl` 与
  `gov_revoke` 的必填；`_gov_close_due()`（按高度批量作废，幂等）、`_gov_open_like()`（同内容 pending 去重）；
  `gov_apply_due()` 开头先 `_gov_close_due()`、落地时区分 `noop`；`gov_propose()` 加 nonce 与 ttl；
  `gov_vote()` 加 `proposal_closed` 闸；新增 `gov_revoke()`；`_replay_gov()` 重写为「逐块推进」：
  支持 `gov_revoke`、在块边界判过期、只对 pending 计票。
- `app/chain_api.py`：新增 `POST /api/chain/gov/revoke`（404 proposal_not_found / 400 其他）。
- `hud/js/chain3d.js`：状态中文加「已过期 / 已撤回」；pending 提案多一行「还能投到 #h（剩 N 块）」；
  非 pending 显示「已定论，不再接受投票」；提案人本人看到「撤回」按钮；`WBCHAIN.state().gov` 多
  `ttl/expires/left/proposer/revoked`；提案成功提示写「N 块内不投票就作废」。

---

## 3 取证（`scripts/r233_gov_life.py`，19/19 ALL PASS，`WB_CHAIN_GOV_TTL=4`）

三实例 A 8041 / B 8042 / C 8043，C 以观察者入网，A↔B、A↔C、B↔C 全互联，干净库。

| # | 判据 | 实测 |
|---|---|---|
| 1 | 提案写下 ttl 与过期高度 | created=#2、ttl=4、expires=#6 |
| 2 | 三端算同一个过期高度 | C 也看到 #6 |
| 3 | 不投票 → 过期 | A/B/C 三端都是 `expired`，C 仍是 observer |
| 4 | 过期后投票 | 400 `proposal_closed`，status=expired |
| 5 | 同参数重提拿到新 id | `99fb1c6e3afd6620 → e5501ee06e0a2c60` |
| 6 | 非提案人撤回 | 400 `not_proposer` |
| 7 | 提案人撤回 | `revoked`，revoked=#10 |
| 8 | 撤回后投票 | 400 `proposal_closed` |
| 9 | 第三次提案两票过半 | apply=#16、applied=#16 |
| 10 | 落地效果 | C 变 validator，三端 n=3 一致 |
| 11 | 三端 verify | 通过，含 `gov_state`：「3 个提案与链上重放一致」（过期/撤回都重放得出来） |
| 12 | 页面 | 治理区同时出现「已过期 / 已撤回 / 已生效 · 生效 #16 · 已落地 #16」、「还能投到 #h（剩 N 块）」、「撤回」按钮 |
| 13 | 无 JS 报错 | `[]` |

截图：`docs/screenshots/r233-a-nodes-lifecycle.png`（4 份提案：已过期、已撤回各一份）。
明细：`docs/screenshots/r233-selftest.txt`。

回归：`scripts/r232_gov.py` 重跑仍 **20/20 ALL PASS**（治理门槛语义没被生命周期改动带偏）；
`pytest tests -q -k "chain or mail or addr"` → **38 passed**。

---

## 4 未决

- 提案仍**没有权重**：一人一票，验证者权重、坏节点惩罚都还没做。
- 过期默认 12 块是个经验值：多节点长期不同步时，可能出现「A 觉得过期了、B 还没到高度」的短暂差异，
  同步一次就一致（因为判据只依赖链高，不依赖墙钟）。
- 对端公钥仍 TOFU；跨机部署仍需 HTTPS + 已备案域名；门牌号自有域名后缀 / 密钥导出迁移（R225 遗留）未动。

---

## 5 本轮踩到的坑

1. **`nonce` 是必须的**：pid 原来只由 `kind/target/value/quorum` 决定，一旦撤回或过期，同参数永远 `existed`，
   等于「一份提案只能用一次」。把「将落入的块高」当 nonce，既保证可重提，又保留同高度去重。
2. **过期必须在块边界判、且排在计票之后**：一块里可能同时有「决定性的一票」和「刚好到期」。
   先判过期会把通过的一票吃掉，重放与实表立刻不一致。
3. **`INSERT OR IGNORE` 的提案行不带 ttl 的历史数据要兜住**：老库 `expires_height` 为 NULL 时不做任何过期判断
   （`_gov_close_due` 与 `_replay_gov` 都判 `is not None`），否则刚升级就会把旧提案全判过期。
