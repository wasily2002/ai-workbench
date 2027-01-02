# R235 · 递推接管轮：接管者不是「下一位」，而是「按环序跳过链上已证明缺席的人」

**一句话**：R234 的接管只做一步——`taker` 写死为 `vs[(i+1)%n]`。接替者本身也掉线时（三节点里掉两台），链照样停。
这一轮把接替顺序改成**从轮次者往后数、跳过「链上一段区间里一直被排到、一次没出」的节点，取第一个还活着的**。
缺席判据全部来自链（`expected_proposer` vs `proposer`），所以同一份链上各端算出的接替者是同一台——同一高度不会两台同时接管。

---

## 1 规则

### 1.1 谁算「一直没出块」（`_absent_by_chain`）

对每个验证者：

- 起点 `start = max(窗口起点, 它上次出块的高度)`；
- 统计 `(start, head]` 里 `expected_proposer == 它` 的块数 `e`，以及其中 `proposer != expected_proposer` 的块数 `m`；
- **缺席** ⟺ `e >= 2 且 m >= e`。

两个刻意的选择：

1. **从「它上次出块」起算，不是从窗口起点**。窗口里还留着它掉线前出的块，按窗口起点算会让一个已经消失很久的节点一直算「活跃」（实测：C 的 `expected=5 / missed=3 / produced=2`，典型判不出来）。
2. **`e >= 2` 才算缺席**。只缺席一次可能是刚好那一块在封的时候被杀——一次偶发就把人踢出接替序列，代价太大。
3. **不看心跳**。各端看到的心跳不一样，拿它当依据就是把分叉写进规则；链上的两列是全网同一份。

节点数 < 3 时直接返回空集（两节点退化成 R234 的单步行为，不改变已验证的语义）。

### 1.2 接替序列（`takeover_info`）

- 环序从轮次者往后数：不在缺席集合里的进 `candidates`（有序），在缺席集合里的进 `skipped`；
- `taker = candidates[0]`，没有候选则 `taker = None`、`can_takeover = False`（宁停链，不劈链）；
- 返回 `expected / expected_name / taker / taker_name / candidates / skipped / absent / i_am_expected / i_am_taker / can_takeover / single_node / next_height`。

### 1.3 接管触发：两套证据都要

`POST /api/chain/seal` 里：

1. 探`expected`（本该出块者）：探测不到 / 落后两块以上 / 不认识 → 确认缺席；
2. 沿 `candidates` **继续探**，跳过「掉线但还不够格进链上缺席集合」的候选，取第一个探得到的；
3. 只有这个落点恰好是**本机**才接管，`override = {expected, reason: peer_unreachable|peer_behind|peer_unknown, skipped[], taker}`。

为什么不能只看链：第二台刚刚被杀时它只被排到过 1 次，不够 `e >= 2`，于是 `taker` 还指着它；而它已经死了，**没有新块 → 缺席次数永远攒不出来 → 链就锁死在这里**。现场探测这一层正好补这个空档。

（代价：分区场景下两台都可能觉得自己该接。这是「没有分叉裁决」的既有局限，R234 也一样，只是从「停链」换成了「可能撞块」，块上留了 `expected_proposer / override_reason` 可事后查账。）

---

## 2 改了什么

| 文件 | 改动 |
|---|---|
| `app/chain_core.py` | 新增 `_absent_by_chain(conn)`；重写 `takeover_info(conn)`（`candidates / skipped / absent`，`taker` 可为 `None`） |
| `app/chain_api.py` | `/api/chain/seal`：取 `local_id`，按 `expected → candidates` 顺序探测，**本机候选直接视为在线**，落点是本机才组 `override`（带 `skipped`） |
| `hud/js/chain3d.js` | 节点页「出块活跃度」段加「下一块 #h 他不来时接替顺序 cand → cand」，有 `skipped` 时加一行「跳过 X、Y：最近窗口里它们一直没出块（链上证据）」；无候选时写「名单里没有别的验证者能接」 |

没有新迁移（复用 R234 的 `expected_proposer / override_reason` 两列，块头哈希未改）。

---

## 3 取证（`scripts/r235_carry.py`，19/19 ALL PASS）

三实例 A=8041 / B=8042 / C=8043，**三个都是验证者**（n=3），正常轮转 6 块后开始真杀进程。

| # | 判据 | 实测 |
|---|---|---|
| 1 | 三端都是验证者 | n=3（`0f2d5b3… / 1e8adc7… / a2d7fad…`） |
| 2 | 正常阶段 expected == proposer | #4/#5/#6 逐块相等，缺席 0 |
| 3 | liveness 缺席全 0 | 全 0 |
| 4 | 轮次者活着时抢块被拒 | 403，detail 带 `expected` 与 `taker` |
| 5 | 杀 C | 8043 探测失败 |
| 6 | 轮到 C 的块由下一位接管 | #7、#10 `proposer=B, expected=C, peer_unreachable` |
| 7 | C 进链上缺席集合 | `expected=4 missed=2` 判为缺席 |
| 8 | 页面写清接替顺序 | 「下一块 #11 他不来时接替顺序 …」 |
| 9 | 页面写清跳过了谁、为什么 | 「跳过 self-0f2d5…：最近窗口里它们一直没出块（链上证据）」 |
| 10 | hook 状态 | `taker=a2d7f…, skipped=[0f2d5…]` |
| 11 | 页面无 JS 报错 | `[]` |
| 12 | 再杀 B | 8042 探测失败，只剩 A |
| 13 | 轮到 B 的块由 A 接管（跳过 C 之后） | #11/#13/#14/#16 全部 `proposer=A`，`expected∈{B,C}` |
| 14 | 接管列表里看得见「跳过 C」 | 逐块采样 `skipped=[0f2d5…]`，轮到本机时 `taker` 可以是空（本机就是 expected） |
| 15 | 链没停 | #1–#16 高度连续无缺口，B 停后 6 块全 A 出，`expected` 仍是原名单 |
| 16 | 整链校验 | A `verify` 通过（含 `gov_state`）；B/C 已停机无法自校 |
| 17 | 两台都掉 | `absent=2`、本机是唯一能出块的那台 |
| 18 | 只剩本机时页面照实说 | 接替顺序与跳过理由都在 |
| 19 | 全程无 JS 报错 | `[]` |

截图：`docs/screenshots/r235-a-nodes-carry.png`（C 掉线、A/B 接手时）、`docs/screenshots/r235-b-nodes-alone.png`（两台都掉，本机 16 块、对端落后 5/13）。
明细：`docs/screenshots/r235-selftest.txt`。

回归：`pytest -k "chain or mail or addr"` **38 passed**；`r232_gov.py` 20/20、`r233_gov_life.py` 19/19 未受影响（两节点路径走的是原来的单步语义）。

---

## 4 本轮踩到的坑

1. **缺席判据一开始写成「窗口内 missed ≥ expected」**：窗口里留着掉线前的旧块，C 已经是 `expected=5 / missed=3`，判不出缺席，于是 `skipped` 一直空、接替者永远指着死人。改成「从它上次出块之后起算」才对。
2. **`takeover_info` 里别把 `absent` 减掉 `expected`**：轮次者本身缺席恰恰是要跳过它的理由。减掉以后 `absent={C}` 变空，`taker` 又指回死掉的 C。
3. **候选是本机时不能去「探测自己」**：`peers` 表里没有本机，探测结果会被判成 `unknown`（当成不在线），于是 `taker=None`、该接的也不接。必须先判 `cand == local_id`。
4. **只看链会死锁**：第二台刚死时不够 `e>=2`，没有新块就永远攒不出第二次机会。必须叠加现场探测，按候选顺序继续往下找活着的那台。

---

## 5 未决

- 验证者**没有权重**（一人一票）；出块顺序仍是 `node_id` 字典序轮转，没有 VRF 随机化。
- **分区下没有分叉裁决**：两台都活着但互相探测不到时，两边都认为自己该接。块上留了 `expected_proposer / override_reason` 可事后查，但没有「谁的链更长/更高票」的收敛规则。
- `hung 但端口在听`的节点会一直占轮次（探测成功、进度不动），要做得加「超时未出块」的软判据。
- 被降级节点恢复后要重新提案升回来，没有自动复权。
- 对端公钥仍是 TOFU，无证书链；跨机部署仍需 HTTPS + 已备案域名。
- 门牌号自有域名后缀、密钥导出/迁移（R225 遗留）仍未动。
