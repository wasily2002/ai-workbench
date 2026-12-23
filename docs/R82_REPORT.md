# R82 报告 · 几何门进渲染循环 + 跨节点凭证链

> 面向：`D:\wasily-work\ai-workbench`（区块链本地工作台 / 米制真实世界复刻 / 「见到就存在」）
> 本轮主线：把 R81 只在后端成立的几何可见性搬进 3D 渲染循环；把观察凭证从「本机自签自验」补成
> **A→B→C 可验的链**，并用真实 HTTP 往返测「拿到签名后 200 ms 内可交互」。

---

## 1. 自检：R81 留下的两个真问题

| # | 问题 | 证据 | 性质 |
|---|---|---|---|
| 1 | 几何门只在后端 + 实体页，**渲染循环里没接** | R81 报告自己写的"未接进 `universe3d.html` 的每帧剔除" | 功能缺口 |
| 2 | `verify_receipt()` 固定用**本机公钥**验任意凭证 | 代码 `node_identity.verify_event(node_identity.public_jwk(), ...)`；测试里用第二把钥匙签的凭证一律 `bad_signature` | **真 bug**：意味着"跨节点凭证天生不可验"，E6 的 A→B→C 永远做不成 |
| 3 | `witness()` 不存在，凭证一旦转发就没人能证明"转发者没改过" | 无 `witness`/`verify-chain` 端点 | 功能缺口 |

第 2 条是这轮最有价值的发现：R81 把凭证做成了"看起来能跨节点"，实际上验签域锁死在单机密钥上。
只做 UI 演示永远看不出来，只有真的拿第二把钥匙签一次才会暴露。

---

## 2. 做了什么

### 2.1 前端镜像：`hud/visibility.js`（新，约 200 行）

渲染循环 60 Hz，不能每帧回后端问"这一帧我看得见谁"，所以前端必须有同一套判据。
允许存在两份实现，但**不允许两份悄悄走形**：

- `eval/fixtures/visibility_golden.json`：10 条金标准向量（`in_view / out_of_frustum / too_far / occluded / no_pose` 全齐），由 Python 侧生成；
- `scripts/r82_visibility_golden.py`：可重算、可只打印不落盘；
- `tests/js/visibility.test.mjs`（node --test）：JS 逐条比对金标准；
- `tests/test_r82_visibility_parity.py`：Python 侧比对"向量 == 当前后端输出"。
  任何一边改了数学，两处测试同时红。

### 2.2 接进 3D 渲染循环：`hud/universe3d.html`

- HUD 增加一行 `视野`：`1 / 19 目标 · 剔除 0.30 ms`；
- `presencePass()` 用真实相机（位置 + `getWorldDirection` + **竖直 FOV 按 aspect 换算成水平 FOV**）批量剔除场景内全部目标；
- 每 10 帧盘一次（人眼无感，成本≈0），结果挂 `window.__uni3d.presence` 供自动化验收；
- 只做统计与留痕，**不改 `mesh.visible`**——three.js 自己的视锥剔除已负责渲染裁剪，这层的作用是"把后端契约搬到前端可见"。

### 2.3 跨节点凭证链（后端）

- `entity._sign_body()` 起把签名者公钥放进 `proof.jwk`；
- `entity.verify_receipt(body, jwk=None, trust=None)`：密钥来源三档并**如实标注** `key_source = explicit | self_declared | local`；
  `self_declared` 只证明"持有这把钥匙的人签了它"，不证明"这是谁"——身份绑定要靠 `trust` 固定表，`trust` 模式下自带公钥不被采信；
- `entity.witness(receipt, ttl=60)`：中继签**上一跳整份信封的摘要**，且 `expires_at = min(now+ttl, 上游 expires_at)`，不能续命；
  签名的域（world_id / link_seq）沿 parent 找回**链头**——否则第二跳起签名域就漂了（本轮踩过，见 §4.2）；
- `entity.verify_chain(chain, now=None, trust=None)`：逐跳验 `parent` 摘要自洽 → `parent` 与数组上一跳一致 → 用该跳公钥验签 → 未过期 → 时间单调；最多 4 跳；
- API：`POST /api/entity/witness`、`POST /api/entity/verify-chain`（无需登录）。

### 2.4 端到端时延实测：`scripts/r82_latency.py`

打真实 127.0.0.1:8010，每条路径 30 次。结果写 `eval/results/r82-latency.json`。

| 路径 | p50 | p95 | max | 200 ms 判据 |
|---|---|---|---|---|
| observe（数据准入 + 几何门 + 签名 + 落账） | 31.0 ms | 41.9 ms | 42.6 ms | ✓ |
| verify（单凭证离线验签） | 15.7 ms | 26.6 ms | 36.5 ms | ✓ |
| witness（中继签一层） | 19.3 ms | 30.9 ms | 31.3 ms | ✓ |
| chain2（2 跳验链） | 15.4 ms | 27.3 ms | 28.6 ms | ✓ |
| chain3（3 跳验链） | 15.3 ms | 24.3 ms | 27.1 ms | ✓ |

> 口径说明：这是**单机回环**的实测，不含真实广域网的 RTT。200 ms 判据在这台机器上剩约 5 倍余量，
> 但跨城 RTT（30–80 ms）会吃掉一部分；真实多机数据本轮没有，不做外推。

---

## 3. 实测与守卫

### 3.1 前端镜像

`node --test tests/js/visibility.test.mjs` → **4 passed**：10 条金标准逐条一致（visible / reason / distance 容差 0.01 m）、底面中心口径、朝向向量替代 yaw、批量剔除与逐条判定同结论。

### 3.2 3D 渲染循环（CDP 真渲染）

打开 `universe3d.html?view=orbit`，等 WebGL 真跑起来：

```
1 / 19 目标 · 剔除 0.30 ms   {inView:1, total:19, reasons:{out_of_frustum:18, in_view:1}, t:3}
```

首帧 2.10 ms（模块/几何首次编译），稳态 **0.30 ms**；截图 `docs/screenshots/r82-presence-3d.png`。

### 3.3 凭证链（14 条）

`tests/test_r82_chain.py` → **14 passed**。关键几条：

- **三把独立密钥 A→B→C**：`ok / hops 3 / distinct_signers 3`（这是唯一能证明"跨节点"的测法，单机自签自验会假绿）；
- 只给最外层 hop 也能沿 `parent` 向内展开；
- 改上游 `state` → `origin:digest_mismatch`；
- 用 B 的签名冒充 C → `hop2:bad_signature`；
- 把 C 的公钥换成 A 的 → `hop2:bad_signature`；
- 已过期一跳 → `hop1:expired`；
- 签的是另一份合法凭证 → `hop1:digest_discontinuous`；
- 下一跳时间早于上一跳 → `hop2:time_travel`；
- `trust` 固定表模式下陌生签名者 → `origin:untrusted_signer`；
- 本机中继两跳 → `ok`，且 `distinct_signers == 1`（**如实报出来，不假装多节点**）；
- `ttl=600` 不会把 10 s 的凭证续成 10 分钟。

### 3.4 回归

`test_r82_chain + test_r82_visibility_parity + test_r81_presence + test_r65_entity + test_r76_cognition + test_r77_external_memory + test_r80_sem_index` → **76 passed**。
服务 `/api/health` 200；`observe` 带相机仍返回 `geo.reason=in_view` 且带签名凭证。

---

## 4. 本轮踩的坑（写进注释了）

1. **金标准容差**：距离用 `1e-6` 比 float 会抖，JS 侧按 0.01 m 比（米制下 1 cm 足够）；Python 侧仍用 1e-6 自比。
2. **中继签名域漂移**：`witness()` 初版按"输入凭证自己的 `world_id`"签，第二跳验签必挂（`hop2:bad_signature`）。
   根因是中继信封本身没有 `world_id`，签的是空域；改为沿 `parent` 找回链头再签。
3. **`prev_digest` 自造 bug**：初版用"凭证 core 的摘要"去比"信封摘要"，永远不等；正确做法是 `parent` 必须**正好等于**数组里的上一份信封。
4. **CORS/信任别混谈**：`self_declared` 密钥能让链验通，但不等于知道对方是谁；所以结果里必须有 `key_source`，`trust` 表是唯一能升格为身份绑定的路径。

---

## 5. 论文

`docs/R75_PAPER_silicon-carbon-cognition.{md,docx,pdf}` 升 **v1.7**：

- 新增 §6.7「跨节点凭证链与交互预算（R82 实测）」：4 小节（为什么"本机自签自验"是假跨节点 / 中继签什么 / 密钥来源三档与身份绑定 / 200 ms 预算实测）；
- E6 状态从"最小闭环已实现，未做跨节点转发与 200 ms 测量"改为"**闭环含跨节点转发与 200 ms 实测；仍缺真实多机 RTT**"；
- §9 路线图：R82 标为已完成，新增 R83 四条。

---

## 6. 下一轮（R83）建议

1. **真实多机 A→B→C**：不是再造钥匙模拟，而是两台机器（本机 + 云主机 `106.52.75.58`）互验，测真实 RTT 下的 200 ms 判据；顺带把 `trust` 表落到 `nodes` 表。
2. **换检索专用编码器**：语义层现在默认关（R80 结论），`app/sem_index.py` 已与模型绑定，换 bge/gte 小模型重编一次即可替换——这是唯一有机会翻案"净收益为零"的变量。
3. **来源信誉分层与撤回级联**：现在能验真伪 + 时效 + 跳数，下一步要回答"源头是谁、被撤回过吗、撤了以后下游缓存怎么失效"。
4. **渲染侧把几何门从"统计"变成"决定"**：目标确实在视锥外时，3D 端主动停止请求它的描述（而不是先拉后判），这才是"见到就存在"在渲染层的真闭环。

---

## 7. 本轮未做（如实）

- 中继/验链目前只有 API 与脚本，`hud/entity.html` 没加按钮（单机上点"中继"只是自己签自己，做成界面反而像演示）。
- 真实多机链路、跨城 RTT 未测。
- 语义层仍默认关，本轮没动检索。
