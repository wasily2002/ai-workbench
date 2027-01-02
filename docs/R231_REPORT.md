# R231 · 角色分工：验证者 / 观察者，与名单变更的生效点

> 一句话：R230 让「谁该出块」两端算得一致，但名单本身还是会员制——谁都能立刻成为验证者。
> R231 给节点分角色：**观察者只同步、不出块**（新节点先跟着跑一段确认一致，再升验证者），
> 并明确写出**名单变更从哪一块起生效**；角色不一致时页面照实报差异，不替用户偷偷跟随。

## 1. 为什么需要「观察者」

R230 之后，把一台机器拉进联盟就等于立刻改变出块排期，并且它马上要参与出块。真实运维不会这么干：
新节点第一次接进来，应该先**同步一段、确认同高同头**，再获得出块权。所以需要一个「只读」角色。

- `validator`：同步 + 参与轮转出块。
- `observer`：只同步、只校验，不出块；它的登记类交易排队，等自己升为验证者并轮到自己时随块上链。

角色是**治理决定**，记在两端各自的记录里（本机 `chain_nodes.role`、对端 `chain_peers.role`），
不因为对端自报就自动改——但两端不一致必须**看得见**。

## 2. 名单怎么算（关键：观察者不把自己算进去）

```
验证者名单 = （本机是 validator 时算上本机）∪ chain_peers 里 role='validator' 的对端，按 node_id 字典序
```

- 观察者节点算出来的名单**不含自己**，于是它算出的 n 与验证者一致（观测端与出块端对「谁该出块」答案相同）。
- 例外：观察者谁都没连（单机）时仍把自己算进名单，否则本机连一块都出不了，等于把单机用法锁死。
- 名单变一次，排期就从 **#head+1** 起整体平移；已经在链上的块 proposer 记在块自己身上，**历史不受影响**
  ——所以「生效点」是 `next_height`，页面直接写「从 #h 起按 node_id 轮转」。

观察者出块被明确拒绝：`seal()` 在 `self_role='observer'` 且有对端时返回 `not_a_validator`（API 403），
而不是让它算出一个绕口的 `not_your_turn`。

## 3. 角色怎么流转（实测的三段式）

1. C 自认观察者 → A、B 把 C 拉进联盟时**按 C 的 `node/info.role` 一并登记成观察者**（角色随自述过来，
   不需要手填）。三端名单一致：n=2，C 不在里面。
2. 观察者阶段：C 的 `/seal` 403 `not_a_validator`；C 登记门牌号 → `queued:true`、`height:null`，
   状态表不写、`verify_chain` 仍通过（延续 R230 的「没上链就别写状态表」）。
3. 升级：C 自己 `POST /api/chain/node/role {role:validator}`，A、B 各自 `POST /api/chain/peer/role`。
   在 A 还没改的那一小段，`GET /api/chain/peers` 的 C 条目报 `role_mismatch:true`
   （本机记 observer、对端自报 validator）——照实显示，不自动跟随。三端改完后名单一致 n=3，
   排期与生效点三端相同，随后 #2/#3/#4 各自出块，C 也真的出到了 #3。

## 4. 页面（都在工作台里）

- 节点页新增「本机角色」一行（验证者=绿 / 观察者=琥珀）+ 一颗「升为验证者 / 降为观察者」按钮。
- 出块权一行改成「**N 个验证者 · 从 #h 起按 node_id 轮转**」，生效点直接写出来。
- 对端列表每行加「它的角色」，不一致时追加「· 对端自报 X，不一致」，并给一颗「改设观察者 / 升为验证者」按钮。
- 链页：观察者多一行「本机角色 · 观察者 · 只同步不出块」，出块按钮禁用；点它（若被绕过）会提示
  「本机是观察者，只同步不出块（在节点页可升为验证者）」。

顺手修掉一个旧小 bug：门牌号详情页的交易列表用 `"addr": "x"`（带空格）去 LIKE 匹配 canonical JSON（紧凑无空格），
所以**任何门牌号的详情页都看不到自己的交易**。现在两种写法都匹配，排队交易上链后立刻能在详情里看到高度。

## 5. 取证（`scripts/r231_roles.py`，23 项 ALL PASS）

三实例 A `8041` / B `8042` / C `8043`，全互联（A↔B、A↔C、B↔C，否则名单不可能一致）。

| 判据 | 实测 |
|------|------|
| 角色随 `node/info` 一起过来 | A 的两位对端：`validator`、`observer` |
| 观察者不入名单 | 三端一致 `[self-12b9…, self-4586…]`（n=2） |
| 观察者不出块 | `403 not_a_validator`，`my_turn=false` |
| 观察者登记 → 排队 | `queued=true`、`height=null`，本机 verify 仍 `ok` |
| 角色不一致可见 | A 侧 C 条目 `role='observer'` / `peer_role='validator'` → `role_mismatch=true` |
| 升级后名单一致 | 三端 `[12b9, 4586, 48bb]`（n=3） |
| 生效点一致 | 三端 `next_height` 与 `expected_proposer` 相同（#2 → 4586） |
| 三节点轮转 | `#1→12b9 / #2→4586 / #3→48bb / #4→12b9`（C 出到 #3） |
| 排队交易随块上链 | C 的 `cq1@wb` 的 `txs` 出现 `addr_register @ height 3` |
| 三端校验/同高 | `{A:True, B:True, C:True}`，三端同高同头 |
| 页面 | 观察者链页「只同步不出块」+ 按钮禁用；节点页「3 个验证者 · 从 #5 起…」；无 JS 报错 |

截图：`r231-a-observer-chain.png`、`r231-b-nodes-roles.png`、`r231-c-nodes-three.png`；自检 `r231-selftest.txt`。

单测：`pytest -k "chain or mail or addr"` 38 passed（与 R230 一致，本轮未动这些路径的行为）。

## 6. 踩到的坑

1. **观察者不把自己算进名单**，否则观察者算 n=2+1、验证者算 n=2，两边对「谁该出块」立刻吵架。
2. **角色不能自动跟随自报**：一旦自动同步，等于对端可以自己给自己升权。改成「照实显示差异 + 两颗显式按钮」。
3. 升级必须**两端都改**才一致：C 先自报 validator、A 还记 observer 的那一段，是真实的过渡态，
   要有 `role_mismatch` 这种可见信号，而不是让它静默分叉。
4. Windows 上 `Write` 写出的脚本是 CRLF，`Edit` 的多行锚点会匹配不上——结构改动要么用单行唯一锚点，要么整段重写。
5. 清库重跑前必须**等 `/api/health` 三端都通**再跑脚本（这次因为过早跑，读到了上一轮的脏库，白跑一轮）。

## 7. 还没做 / 已知边界

- 角色仍是「本机决定 + 对端各自确认」，没有投票/门槛（>1/2 验证者同意才改名单）——真正的联盟治理没做。
- 没有验证者权重、没有惩罚/剔除坏节点（对端一直连不上只是记录，不会自动降权）。
- 对端公钥仍是 TOFU，无证书链；跨机部署需 HTTPS + 已备案域名；分叉只报不改（不重组）。
- 门牌号自有域名后缀、密钥导出/迁移（R225 遗留）仍未做。

## 8. 改动文件

- `app/chain_core.py`：`self_role()` / `set_self_role()`；`validators()` 按角色取舍本机；`peer_set_role()`；
  `seal()` 增加 `not_a_validator`；`turn_info()` 增加 `self_role` / `effective_from`；`node_info()` 增加 `role`。
- `app/chain_api.py`：`POST /api/chain/node/role`、`POST /api/chain/peer/role`；`peer_add` 按对端自报角色登记；
  `/api/chain/peers` 返回 `peer_role` / `role_mismatch`；`seal` 的 `not_a_validator` → 403；
  门牌号详情页交易 LIKE 兼容紧凑 JSON。
- `hud/js/chain3d.js`：节点页「本机角色」+ 角色按钮、对端角色与不一致标记、出块权「从 #h 起」；
  链页观察者提示与出块错误人话化。
- `scripts/r231_roles.py`、`docs/screenshots/r231-{a-observer-chain,b-nodes-roles,c-nodes-three}.png`、
  `docs/screenshots/r231-selftest.txt`。
