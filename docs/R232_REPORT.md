# R232 · 联盟链治理：改名单要过半同意

**一句话**：从这一轮起，「谁能出块」不再由某一台机器自己说了算——改验证者名单要走两笔链上交易
（提案 + 投票），过半数同意才生效，且生效高度由链自己算出来，三台机器算的是同一个数。

前情：R230 做出块权轮转（名单 = 本机 ∪ 角色为 validator 的对端，按 `node_id` 字典序轮转），
R231 做验证者/观察者分工。但 R231 的收尾留了个洞：**谁在自己机器上点一下，就把自己升成验证者了**，
旁边节点只能事后各自「确认一下」。这在单机上是方便，在多节点上等于没有治理。

---

## 1 规则怎么定，为什么这么定

| 决定 | 内容 | 为什么 |
|---|---|---|
| 载体 | 治理走链上交易（`gov_proposal` / `gov_vote`），不写本地配置表 | 名单变更必须是全网同一份事实；写本地表就等于各说各话 |
| 门槛 | `yes*2 > len(quorum)` 严格过半；反对过半记 `rejected` | 简单多数，避免「一半卡死」 |
| quorum 来源 | 提案 payload 里写死**提案时刻**按 `node_id` 排序的验证者名单 | 任何节点只用链就能算出同一个通过高度；若改用各自本地对端配置算 n，两端阈值不同 → 生效高度分叉 |
| 生效点 | `apply_height = 投出决定性一票那一块的高度 + 1` | 给全网留一块同步窗口；落地动作放到「到高度」那一刻，不放在投票那一刻 |
| 落地 | `gov_apply_due()`：target 是本机 → 改 `chain_nodes.role`；是本地对端 → 改 `chain_peers.role`；不认识 → 记 `scope='not_local'` | 角色只在治理落地这一处被改，别处一律 409 |
| 幂等 | `seal()` 封块后、`import_blocks()` 有新块后各调一次 `gov_apply_due` | 谁先到高度谁先落地，重复调用无副作用 |
| 护栏 | 多节点下 `peer/role`、以及把本机升 validator 的 `node/role` → 409 `use_governance` | 「能自己改的」和「要投票改的」必须分开；降为观察者是自降权限，仍自主 |

提案 id 用 `h(canonical({kind:"role", target, value, quorum}))[:16]`，同一份提案天然去重，
重复提交返回 `existed:true` 而不是造第二份。

---

## 2 改了什么

- `app/migrations/116_chain_gov.sql`（新）：`chain_gov_proposals`（proposal_id / target / value / proposer /
  quorum_json / created_height / created_at / apply_height / applied_height / status + 索引）、
  `chain_gov_votes`（proposal_id / voter / vote / height / ts，主键 `(proposal_id, voter)`）。
- `app/chain_core.py`：`KINDS` 加 `gov_proposal` / `gov_vote`（仍是登记类白名单，无资产、无转账）；
  `_payload_ok` 补两类的必填字段；`_gov_quorum` / `_gov_recount` / `gov_apply_due` / `gov_list` /
  `gov_propose` / `gov_vote` / `_replay_gov` / `_gov_status_norm`；`_apply_effect` 两个分支；
  `seal()` 与 `import_blocks()` 返回多 `gov_applied` 并调 `gov_apply_due`；verify 增 `gov_state`。
- `app/chain_api.py`：`GET /api/chain/gov`、`POST /api/chain/gov/propose`、`POST /api/chain/gov/vote`；
  两处 `use_governance` 409。
- `hud/js/chain3d.js`：`S.gov`、节点页「治理（改名单要过半同意）」段（提案行、状态中文、生效/落地高度、
  投票按钮、`#govTarget`/`#govValue`/`#btnGovProp` 提案表单）；`btnSelfRole` 与对端角色按钮在 409 时
  直接说人话（「多节点下升为验证者要先提案、过半同意」）而不是把错误吐给用户；`WBCHAIN.state()` 多 `gov`。

---

## 3 取证（`scripts/r232_gov.py`，20/20 ALL PASS）

三实例：A 8041 / B 8042 / C 8043，干净库，C 先以观察者入网，A↔B、A↔C、B↔C 全互联。

| # | 判据 | 实测 |
|---|---|---|
| 1 | 三端名单一致、C 不在名单里 | n=2（A/B），C 是观察者 |
| 2 | 直接改名单被拦 | `peer/role` 409、`node/role` 升 409，都是 `use_governance` |
| 3 | 提案带 quorum | `quorum = [A, B]`（提案时刻的名单） |
| 4 | 三端都能看到同一份提案 | A=1 条、C=1 条，pending / 0 票 / threshold=2 |
| 5 | 观察者没票权 | C 投票 → 400 `not_in_quorum` |
| 6 | 一票不过半 | yes=1/2，仍 pending，`apply_height=null`，A 记录里 C 仍是 observer |
| 7 | 过半即通过 | yes=2 → `approved`，`apply=#6`（通过那块 #5 +1） |
| 8 | 到高度自动落地 | `status=applied`、`applied=#6`；C 在 A/B 记录里变 validator，C 自己 `role=validator`（target==本机） |
| 9 | 名单扩到 3 人且三端一致 | `[A, B, C]` 三端相同 |
| 10 | 反向提案（A→observer）只有 1 票 | 仍 pending，A 角色没变（validator） |
| 11 | 三端 verify 通过 | 含 `gov_state`：「2 个提案与链上重放一致」 |
| 12 | 页面 | 节点页治理区列出「3 个提案 / 2/2 赞成 / 已生效 · 生效 #6 · 已落地 #6 / 投赞成·投反对」；C 页面「3 个验证者 · 从 #15 起按 node_id 轮转」「下一块 #15 该谁出：轮到本机」 |
| 13 | 无 JS 报错 | 两个页面均 `[]` |

截图：`docs/screenshots/r232-a-nodes-gov.png`（A 节点页治理区、三个提案、已生效与待投票）、
`docs/screenshots/r232-b-nodes-c-validator.png`（C 升格后：本机验证者、3 人轮转、轮到本机出 #15）。
明细：`docs/screenshots/r232-selftest.txt`。

单测：`pytest tests -q -k "chain or mail or addr"` → **38 passed**（与本轮改动无冲突）。

---

## 4 顺带说明：R231 的老流程被取代

R231 里「C 自报升验证者 + A/B 各自点确认」的流程，在多节点下现在是 409 `use_governance`。
这是有意的：自报升权等于谁都能给自己升权。重跑 `scripts/r231_roles.py` 会在那一步拿到 409 —— 属预期，
历史脚本不改（它的其余 22 项判据仍然有效）。

---

## 5 未决

- 提案没有**过期 / 撤销**：一份 pending 提案会一直在列表里；quorum 里的人没投满就一直挂着。
- 验证者**没有权重**（等权一人一票），**没有坏节点惩罚**（出块掉线只体现为「落后 N 块」提示）。
- 对端公钥仍只有 TOFU，无证书链；跨机部署仍需 HTTPS + 已备案域名。
- 门牌号自有域名后缀 / 密钥导出迁移（R225 遗留）依旧未动。

---

## 6 本轮踩到的坑（下一轮直接用）

1. **`KINDS` 是硬白名单**：新交易种类不加进去，`submit_tx` 直接回 `unknown_kind`；`_payload_ok` 里还有一张
   `need` 字典，漏了会 `KeyError: 'gov_proposal'` 变成 500。加新交易种类要同时改这两处。
2. **`applied` 与重放的 `approved` 不是同一个词**：重放只能算出 approved/rejected/pending，
   表里落地后是 applied。比对前要归一（`_gov_status_norm`），否则 verify 永远报 gov_state 不一致。
3. **别用「无意义的重复登记」去催高度**：填块用的门牌号必须每次唯一（用递增计数器），
   否则第二次 409、块高度不动，循环空转还把待上链交易卡住（本轮第一次跑就是这么白跑了一轮的）。
4. **提案/投票都可能在别人轮次提交**：提交后交易只在内存池里排队，必须推着链往前走（轮到谁就让谁出块）才会落地；
   脚本里 `land()` 就是干这个的，别指望「提交了就等于生效了」。
