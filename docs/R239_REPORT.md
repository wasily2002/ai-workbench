# R239：出块探测不再被「只连不答」的对端拖死，观察者能一键提复权

一句话：把出块时的对端探测从「串行 4 s/台」改成「并发 1.2 s + 1.5 s 短缓存」，把「被降成观察者的
节点怎么回来」补成一条能走通的路 —— 节点页给观察者一行「提议升回验证者」，点一下替用户提提案。
实测：对端进程卡死（端口在听、一个字节不回）的情况下，出块接口 1.24–1.28 s 返回并照常出块，
自我接管 3 次；把 B 降成观察者再升回验证者，全流程 `applied_height` 落地、B 恢复出块。

## 规则/行为对照

| 场景 | 改前 | 改后 |
| --- | --- | --- |
| 对端「端口在听、装死不回包」 | 每次探测等满 4 s；`_peer_heights` 串行、接管探测再串行一遍 → 一块 ≥ 8 s | 单次探测 1.2 s（`PROBE_TIMEOUT`），所有对端并发探；同一请求里问同一台只探一次（1.5 s 短缓存） |
| 轮到「装死」那台出块 | 干等到超时才算它缺席 | 1.2 s 判缺席 → 本机接管出块，`override.reason=peer_unreachable` |
| 被降为 observe 的节点想回来 | 只有「降」，没有「升」；点「升为验证者」被 409 挡住只丢一句提示 | 节点页「观察者」段每行一个「提议升回验证者」；本机角色的「升为验证者」被挡时自动替用户提复权提案 |
| 复权提案门槛 | — | 按「当前全部验证者」算 quorum，所以观察者自己那一票不算数（自己不能把自己拉回来）；A 单验证者时一票即过半 |

## 实现要点

- `app/chain_api.py`
  - `PROBE_TIMEOUT = 1.2`；`_probe_many(items, fn)` 用 `ThreadPoolExecutor(max_workers=min(8, len))` 并发。
  - `_peer_heights()` 并发探；`seal` 里 `order = [exp] + 其余候选`，一轮并发探完再按接替顺序挑。
  - `_http_json_soft()` 加 1.5 s 短缓存（`_PROBE_CACHE`）：一次出块里 `_peer_heights` 与接管探测
    问的是同一个 URL，旧写法等于白等两遍。缓存只放失败/成功结果 1.5 s，对端刚复活也不会记错太久。
  - 新端点 `POST /api/chain/gov/promote {node_id}`：未知节点 404 `unknown_node`、已是验证者
    400 `not_an_observer`，否则 `gov_propose(..., "validator", basis="all")`。
  - `GET /api/chain/liveness` 多返 `observers`。
- `app/chain_core.py`：新增 `observer_list(conn)`（本机 observer + 对端 role==observer）。
- `hud/js/chain3d.js`：活跃度段后加「观察者（只同步、不出块）」段，每行「提议升回验证者」
  （`data-gov-promote`）；`btnSelfRole` 的 409 分支在 `want === 'validator'` 时直接调 promote。

## 取证（`scripts/r239_probe_promote.py`，24 判据 ALL PASS）

隔离：临时工作区 `D:\wbshots\r239A|r239B`，A=8041、B=8042，脚本自己起停；不碰真实库。

| # | 判据 | 实测 |
| --- | --- | --- |
| 1 | A、B 都是验证者 | `self-f78e4…` / `self-6fd25…` |
| 2 | 黑洞对端「在听但一个字节不回」 | 客户端只能等到超时（8 s 预算打满） |
| 3 | 有 hung 对端时出块耗时 | 6 次 `POST /api/chain/seal`：**1.24 / 1.27 / 1.26 / 1.26 / 1.28 / 1.27 s**，最坏 1.28 s（阈值 2.5 s） |
| 4 | 该场景下链照常前进 | 高度 **1→6**，一块不断 |
| 5 | 轮到 B 的块由 A 接管 | 3 次 `override{expected=self-6fd25…, reason=peer_unreachable}` |
| 6 | 提案要等块 | 提案 `queued:true` 后先落块，两台 gov 表都能看到这份提案 |
| 7 | 治理降级 | 两台各投 yes（2/2，threshold 2），`apply_height=11 / applied_height=11`，B 变 `observer` |
| 8 | 观察者出块被拒 | B `POST /api/chain/seal` → 403（`self_role: observer`） |
| 9 | liveness 带出观察者 | `observers = [self-6fd25…]` |
| 10 | 节点页出复权入口 | 面板含「观察者（只同步、不出块）」段 + `[data-gov-promote]` 按钮（截图 a） |
| 11 | promote 前置校验 | 未知节点 404 `unknown_node`；对验证者提 → 400 `not_an_observer` |
| 12 | 复权门槛 | 提案 `quorum = [self-f78e4…]`（B 不在名单里） |
| 13 | 复权落地 | `applied_height=15`，B `role=validator`，验证者名单恢复两台，B 出块 200 |
| 14 | 落地后页面 | 「观察者」段与复权按钮消失（截图 b） |
| 15 | JS | 两次取页面 `pageerror` 均为空 |

截图：`docs/screenshots/r239-a-observer-promote.png`（B 在观察者段里、行下是「提议升回验证者」）、
`docs/screenshots/r239-b-promoted.png`（复权落地后两台都是验证者、观察者段消失）。

回归：`pytest tests -q -k "chain or mail or addr or site or hud or nav"` → **78 passed**，
822 deselected（与 R238 同口径）。

## 踩坑与说明

- **出块必须有交易**：`seal` 在内存池为空时返回 `nothing_to_seal`（200 但无 `height`）。
  第一次写取证脚本没塞交易，结论全塌成「链不前进」。改成每轮先塞一笔备案交易再出块。
- **治理提案本身是一笔交易**：`POST /api/chain/gov/propose` 返回 `queued:true, height:null`，
  必须等它落进某块、`chain_gov_proposals` 才有行；在那之前 `gov/vote` 一律 404
  `proposal_not_found`。取证里因此加了 `wait_local(pid, node)` 先等提案落块再投票。
- **`compliance_filing` 必填 `service_name`**（只给 `note` 会 `missing:service_name`），
  且它 `skip_moderation=True`，适合当「打点用的无害交易」。
- **对端落后时出块返回 409 `out_of_sync`**：换节点必须 `sync` 之后再 seal，否则当作没出块。
- **观察者的缺席计数不清零**：黑洞期间 B 确实一块没出，复权落地后活跃度里仍显示
  「缺席 3 次」，节点页立刻给出「提议降为观察者（缺席 3 次）」。这是链上事实（`recent_override`
  里也能看到那 3 次接管），不是回归；但观感上刚复权就被建议再降级，见下面未决。

## 未决

1. **复权后是否清零 miss 计数**：当前按「最近 24 块窗口」统计，历史缺席不会因为复权而消失。
   要不要按「角色变更高度」截窗口（只统计本段任期）需要拍板 —— 会影响惩罚门槛的语义。
2. **1.2 s 探测跨公网够不够**：本机 loopback 实测足够；跨城/跨洋 RTT 高的对端可能出现误判缺席
   （判成缺席 → 本机接管 → 对端回来发现分叉）。真跨机部署前应按 RTT 自适应（如
   `max(1.2, p95_rtt*3)`），现在没依据，先不猜。
3. **复权仍要人点**：没有任何自动复权策略（被降级节点自己发起提案也不行，因为 quorum 不含它）。
   是否允许「观察者自荐 + 验证者一键批」需要单独定。
4. 上一轮遗留仍在：`hud/site.html` / `hud/pay.html` 要不要加左侧栏、`/static/app.html` 是否退出
   「业务与系统」菜单，都还等用户拍板。
