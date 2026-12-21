# 算力外包：任务单 / 签名 / 抽样重算 / 贡献积分（R22）

一句话：**任何一台工作台都可以把「一块地」算给我，但它必须证明自己算对了；证明不了就没有分。**

代码：
- `app/migrations/068_compute_outsource.sql` —— 任务单字段、积分账本、节点信誉
- `app/compute_verify.py` —— 规范化 / 摘要 / ed25519 签名 / 抽样率 / 真重算
- `app/compute_credit.py` —— 积分账本（append-only）+ 信誉 + 排行 + 统计
- `app/compute_outsource_api.py` —— `/api/compute/outsource/*`（任务板 / 领单 / 提交 / 积分）
- `scripts/compute_node.py` —— 志愿节点（本机即可跑）
- `tests/test_compute_outsource.py` —— 7 个用例，重点在「作弊能不能被发现」

## 1. 为什么不能只靠「节点说自己算完了」

工作台互借算力时会遇到三种作弊，而且**它们的成本极低**：

| 作弊方式 | 只信摘要会怎样 | 本实现怎么拦住 |
| --- | --- | --- |
| 随便报一个 digest，不真算 | 通过 | 平台按抽样率**真重算**，比对 SHA-256 |
| 真算了但结果错（版本不一致 / 故意改） | 通过 | 同上；首单 100% 抽查，稳定后降到 5% |
| 冒名替别人提交、刷别人/自己的分 | 通过 | 节点对 `spec_digest + result_digest` 做 ed25519 签名，平台验签 |

也就是说：**签名回答「谁交的」，重算回答「对不对」**，两者缺一不可。

## 2. 任务单：可复现是唯一前提

```json
{"kind":"heightfield","span":20000.0,"res":129,"cx":0.0,"cz":0.0,"relief":900.0,"seed":756564796}
```

- 规范化（键排序 + 紧凑分隔符）后取 SHA-256 = `spec_digest`。**这块地的身份就是这 64 位**：
  换一个 seed、挪一米，摘要就完全不同，不会被张冠李戴。
- 目前可外包的类型只有 `heightfield`（`KINDS`）：它由 `heightfield_api.build_grid()` 决定，
  同一份 spec 在任何机器上都必须产出同一份 `129×129×2` 字节，重算才有意义。
- 结果字节数也写进协议（`res*res*2`），长度不对直接判 `payload_invalid`，不用等重算。

## 3. 抽样：确定性、可重放

```
sample_rate = 没交过 → 1.0；否则 max(0.05, 0.5 ** min(passed, 6))
should_sample(rate, task_id, spec_digest) = sha256(f"{spec_digest}:{task_id}")[:8] / 2^32 < rate
```

抽样用**任务自身派生**的随机数，不用全局随机：同一个任务复核多少次结论都一样，
不会出现「这次抽中、下次不抽中」的自相矛盾。一次不过，信誉直接回到 100% 抽查。

## 4. 积分（不发币）

| 事件 | 分数 |
| --- | --- |
| 任务通过（未被抽查） | `+units`（129² 瓦片 = 1 分，按 `res²` 折算难度） |
| 抽中重算且一致 | 额外 `+1` |
| 重算不一致 | `-units`，且余额不为负 |
| 驳回（未领单 / 冒名 / 载荷非法） | `-units` |

积分只在本工作台内兑换（优先级 / 后续的算力额度），`compute_credits` 是 append-only 账本，
余额冗余在 `compute_nodes.credit` 供排行直接读。**不引入任何代币语义**：不可转移、可撤销、不做负余额。

## 5. 接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/api/compute/outsource/publish` | 发布任务单（`base` + `tiles[]`，一次可发多块） |
| GET | `/api/compute/outsource/board` | 公开任务板（未领的 spec + 难度 + 期望字节数） |
| POST | `/api/compute/outsource/tasks/{id}/claim` | 领单（幂等；被别人领走 409） |
| POST | `/api/compute/outsource/tasks/{id}/submit` | 提交（`payload_b64` + `digest` + `sig`） |
| POST | `/api/compute/outsource/tasks/{id}/node-solve` | 便捷：本机重算 + 签名 + 提交一条龙（私钥只在请求体里） |
| GET | `/api/compute/outsource/credits/{node}` | 某节点余额与流水 |
| GET | `/api/compute/outsource/leaderboard` | 排行 + 全局统计 |
| GET | `/api/compute/outsource/stats` | HUD 角标用 |

和老的 `/api/compute/*`（provider 报价 / executor 投递 / 计费 / 争议）是两套互补机制：
老的适合「有合同的服务商」，这套适合「自愿借出闲置算力的其它工作台」。
两套共用 `compute_tasks`，用 `spec_json` 是否为空区分。

## 6. 实测（本机 8010，真实跑通，不是 mock）

发布 3 块 `129² / span 20 km / seed 756564796` 的瓦片，然后让本机当志愿节点：

```
workbench-hz-01  task 3  sampled=true  recompute_ok=true  +2  → balance 2   (抽查 100%)
workbench-hz-01  task 4  sampled=true  recompute_ok=true  +2  → balance 4   (抽查 50%)
workbench-hz-01  task 5  sampled=false                +1  → balance 5   (抽查 25%)
```

单块 `129²` 本机算 0.9 s 左右。再用一个「作弊节点」发一块地、只改其中一个采样点（`raw[100] += 33`）：

```
state=sampled_bad  signature_ok=true  digest_ok=true  recompute_ok=false
credit: delta=-1 balance=0 failed_total=1 sample_rate=1.0
```

**它的摘要与它声明的完全一致**（所以只比摘要抓不到），是重算把它揪出来的。

HUD：轨道视角按 `N` 打开「算力 · 贡献与外包」，显示 任务/通过/驳回、志愿节点数、积分池、
任务板剩余、排行榜（含每个节点的抽查率），截图 `docs/screenshots/universe3d-compute-panel.png`。

## 7. 还没做的（明确留着）

- **带宽**外包：目前只外包计算，不外包资源分发（CDN 那一半要等资源寻址 / 分片校验）。
- **跨机调度**：现在由发布者指定 tiles；「哪个节点算哪块」还是先到先得，没有按信誉/负载派单。
- **积分消费**：只有入账，没有兑换入口（等「算力额度」概念落地）。
- **可外包任务类型**：只有 `heightfield`。要把「地块街区生成」也外包，得先把前端
  `buildCityPatch` 的随机数源收敛成 `spec` 可复现的形式。
