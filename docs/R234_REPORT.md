# R234 · 轮次者缺席怎么办：接管出块 + 缺席进链 + 按活跃名单过半惩戒

**一句话**：R230 把出块权做成轮转以后有个硬伤——**轮到的那台掉线，整条链就停了**，谁都不能出块。
这一轮补上：轮次者确实不在时，由名单里紧随其后的那台接管；接管是**链上留痕**的（`expected_proposer` ≠ `proposer`），
缺席次数从链上算得出来，累计到阈值后可以一键提惩戒提案，把长期掉线的节点降为观察者——**仍然要投票过半，不绕过治理**。

---

## 1 规则

### 1.1 接管（让链别停）

- 接管者 = 验证者名单里 **紧随轮次者的下一个**（`vs[(i+1) % n]`）。谁算都是同一个人，所以同一个高度不会有两台机器同时接管（那才会分叉）。
- 是否真的接管，要有「轮次者确实缺席」的证据，两种之一：
  - **连不上**（HTTP 探测失败）→ `peer_unreachable`
  - **报回来的高度落后两块以上** → `peer_behind`（落后一块可能正在封块，不能抢）
- 接管块：`proposer` = 本机，`expected_proposer` = 本该出块的那台，`override_reason` = 证据。
  这两列**不进块头哈希**（`_block_header` 没改），老块为 NULL 视为无缺席，向后兼容。
- 只做**一步**接管：接替者也掉线时链仍会停。宁停不劈——多跳接管需要「谁是活的」这种各端不一致的本地判断，正是分叉来源。

### 1.2 缺席统计（链上证据，不看心跳）

`GET /api/chain/liveness?window=24`：最近 window 块里每人的「应出 / 实出 / 缺席」。
缺席 = 块上 `expected_proposer` 不是 `proposer`。窗口与阈值可用 `WB_CHAIN_MISS_WINDOW` / `WB_CHAIN_MISS_LIMIT` 调。

### 1.3 惩戒（走治理，但门槛换成活跃名单）

`POST /api/chain/gov/penalty {node_id}` → 提「把它降为 observer」的提案。

- 门槛的 quorum 用 **近期真出过块的验证者**（`basis="active"`），不是全部验证者。
  理由很实在：2 人 quorum 需 2 票过半，掉线那台自己也有一票，如果还算它，**它一票就否决了「把它请出去」**，永远过不了。
  活跃名单仍写进提案 payload，所以各节点算出的门槛与生效高度依旧一致。
- 提案里带证据：`basis / reason / evidence{window, from, to, missed, limit}`，投票的人看得到「凭什么」。
- 缺席没到阈值时接口直接拒（`not_enough_misses`），防止拿它当打压工具。

状态机与 R232/R233 完全一致：提案 → 投票过半 → 到 `apply_height` 自动落地（`applied`），落地时改 `chain_nodes.role` 或 `chain_peers.role`。

---

## 2 改了什么

- `app/migrations/118_chain_liveness.sql`（新）：`chain_blocks` 加 `expected_proposer` / `override_reason`。
- `app/chain_core.py`：`MISS_WINDOW` / `MISS_LIMIT`；`seal(..., override=)` 支持接管并写两列、返回 `override`；
  `takeover_info()`（纯本地算谁是接管者）；`liveness()`（含 `recent_override`）；
  `_gov_active_quorum()`；`gov_propose(..., basis="all"|"active")`（payload 写 `basis/reason/evidence`）；
  `import_blocks()` 接收并落库两列（对端块缺省则按 `proposer` 记，老节点不制造假缺席）。
- `app/chain_api.py`：`/api/chain/seal` 先探测轮次者再决定是否接管；新增 `GET /api/chain/liveness`、
  `POST /api/chain/gov/penalty`；**新增 `_http_json_soft`**，并把 `_peer_heights` 与接管探测改用它。
- `hud/js/chain3d.js`：节点页加「出块活跃度（最近 N 块 · 缺席 k 次建议降级）」逐人应出/实出/缺席 +
  「提议降为观察者」按钮 + 「最近的接管出块：#h 本该 X 出（连不上）」；`state()` 多 `liveness` / `takeover`。

---

## 3 取证（`scripts/r234_liveness.py`，20/20 ALL PASS，window=6、limit=2）

三实例 A/B/C（C 观察者）。**真把 B 的进程杀掉**再看链走不走。

| # | 判据 | 实测 |
|---|---|---|
| 1 | 三端名单一致 | n=2（A、B） |
| 2 | 正常阶段 expected == proposer | #1–#4 逐块相等，缺席 0 |
| 3 | B 停机可探测 | 直连 8042 失败 |
| 4 | 轮到 B 的块由 A 接管 | #6/#8/#10 都是 `proposer=A, expected=B, reason=peer_unreachable` |
| 5 | 接管不越权 | C 算出 `can_takeover=false`（接管者固定是轮次者的下一位） |
| 6 | 缺席进链可算 | B missed=3 ≥ limit=2，`suggest` 里有 B |
| 7 | 接管块可查 | `recent_override` 列出 #10/#8/#6 与原因 |
| 8 | 不能乱惩戒 | 对没缺席的 A 提案 → 400 `not_enough_misses` |
| 9 | 门槛用活跃名单 | quorum=[A]（B 的一票不会否决请它出局） |
| 10 | 只提案不投票 | `pending`、yes=0/1，B 仍是验证者 |
| 11 | 过半 → 到高度落地 | `apply=#13`、`applied=#13` |
| 12 | 落地结果 | A 名单只剩自己；C 的记录里 B 也是 observer（被动节点同样落地） |
| 13 | 校验 | A、C 整链通过（含 `gov_state`：「1 个提案与链上重放一致」）；B 已停机无法自校 |
| 14 | 同步 | C 追到 #13，接管块照样同步过去 |
| 15 | 页面 | 「出块活跃度（最近 6 块 · 缺席 2 次建议降级）」「应出 3 · 实出 6」「最近的接管出块：#12 本该 … 出（连不上）」「已生效 · 生效 #13」 |
| 16 | 无 JS 报错 | `[]` |

截图：`docs/screenshots/r234-a-nodes-liveness.png`；明细：`docs/screenshots/r234-selftest.txt`。

回归：`r232_gov.py` 20/20、`r233_gov_life.py` 19/19 均 ALL PASS；`pytest -k "chain or mail or addr"` 38 passed。

---

## 4 本轮踩到的坑

1. **`_http_json` 会把「对端死了」升级成整条接口 502**：`/api/chain/validators` 和节点页都要探对端高度，
   一台机器死掉就整页白屏（第一次跑就是在这里 502）。探活必须用 `_http_json_soft`：
   连不上只是「这台没吭声」，是证据，不是错误。
2. **提案可能先排队**：A 提交惩罚提案时若不是它的轮次，交易先落在内存池，`/api/chain/gov` 里根本看不到这份提案，
   紧接着的投票会 404。脚本里必须先「推块让提案上链」再投票（`land()`），别把排队当已生效。
3. **quorum 不能算上要惩戒的那个人**，否则 2 人链上永远惩戒不了——这不是 bug，是门槛设计的必然结果，
   所以门槛要按「活跃者」算，并且把这份名单写进 payload，才能保证各端算出的生效高度一致。
4. **接管只做一步**：多跳接替需要「谁是活的」这种各端不一致的本地判断，一多跳就等着分叉。
   宁可停链（人看得见），不要劈链（人对不上）。

---

## 5 未决

- 验证者**没有权重**（一人一票）；随机化把 `node_id` 字典序换成可验证随机数（VRF）也还没做。
- 接管只有一步：接替者与轮次者同时掉线，链仍会停。要做得做「带超时的接管轮」或跨节点心跳共识。
- 只探到「进程死」：`hung 但端口还在听`的节点会一直占着轮次（探测成功、进度不动）。
- 被降级的节点恢复后要重新提案升回来（R232 的规则），没有自动复权。
- 门牌号自有域名后缀 / 密钥导出迁移（R225 遗留）仍未动。
