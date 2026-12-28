# R203：分账对账差异自动建单 + 人工处理台 —— P1 第一条

> 对应 `docs/REMAINING_v2.md` P1「分账对账差异自动建单与人工处理台」。
> 结论先行：**对账不平不再只是数据库里一行红字**——差额超出容差当场建一张工单
> （按幅度定优先级、走既有 SLA 计时与值班派单），工作台「财务」页给一个人工处理台，
> 四个处置动作任选其一，全程留痕并自动关闭工单。

## 1. 三条口径（先定死，后面都按这个走）

| 口径 | 定义 | 为什么 |
|---|---|---|
| 差额 | `diff = provider_total − internal_total` | 正数=通道给多了，负数=通道给少了；方向写进工单标题，读的人不用换算 |
| 平账 | `|diff| ≤ 0.01`（分币级容差） | 浮点与通道截断会留 0.001 级别的毛刺；再大就不是精度问题，是账不对 |
| 分档 | urgent ≥ 1000 / high ≥ 100 / 其余 normal（按绝对值） | 少给 1500 和多给 1500 一样严重；档位决定 SLA（1h/4h/8h 首响） |

**每次对账插一条记录**（保留历史），所以同一个批次会有多行——这不是脏数据，是账龄。
判断「这个批次有没有未处置的差异」看工单，不看记录数。

## 2. 流程

```
revenue_splits（已提交，settlement_batch_id 挂批次）
   │
   ├─ 录入通道总额：POST /api/finance/settlement/statement {batch_id, provider_total}
   │    └─ 真实通道回调走同一个口（同一个函数），人工录入只是 source='manual'
   ▼
settlement.reconcile_batch()
   ├─ provider_total 为空 → status=pending（等通道数据，不建单）
   ├─ |diff| <= 0.01     → status=matched
   └─ 否则                → status=diff
        ├─ 建工单：tickets(source='reconcile', ref_type='settlement_recon', ref_id=记录 id)
        │   ├─ tickets_sla.apply_policy() → 落 SLA 两条到期时间
        │   ├─ ticket_events: reconcile_diff（带 internal/provider/diff 三个数）
        │   └─ notify: settlement.diff（按 dedupe_key 去重，不刷站内信）
        └─ 复用规则：该**批次**已有未关闭差异单就直接挂上去，不新建
```

处置：

```
POST /api/finance/settlement/recons/{id}/resolve {resolution, note}
   ├─ accept_internal  以我方账为准（通道侧差异记账外）
   ├─ accept_provider  以通道账为准（我方分账金额按通道改）
   ├─ repost           打回重推：分账 settlement_* 清空回 pending，批次转 reposted
   └─ ignore           挂账不处理（只留痕，金额一律不动）
        ↓
   记录 status=resolved|ignored + operator_id + note + resolved_at
   关联工单 status=closed + closed_at + ticket_events: recon_resolved
   站内信 settlement.resolved（去重）
```

`repost` 是唯一会改写已提交分账的动作，所以接口层对它单独过 step-up
（开了 2FA 的账号必须给 `totp` 或 `backup_code`，未开的保持 MVP 不阻断，
与既有的改密/退款/分账二次验证口径一致）。

## 3. 接口

| 方法与路径 | 作用 | 权限 |
|---|---|---|
| `GET /api/finance/settlement/stats` | 待处置数 / 差异金额 / 已核销 / 未关闭差异工单 / 容差 | `finance:settle` |
| `GET /api/finance/settlement/recons?status=open\|diff\|matched\|resolved` | 对账记录 + 工单状态/SLA/订单号 | `finance:settle` |
| `POST /api/finance/settlement/statement` | 录入通道总额并立即对账（真实回调同口径） | `finance:settle` |
| `POST /api/finance/settlement/batches/{batch_id}/reconcile` | 重对一次（不录新总额则用最近一次通道总额） | `finance:settle` |
| `POST /api/finance/settlement/recons/{id}/resolve` | 四动作处置；`repost` 额外要 step-up | `finance:settle` |

迁移 `108_settlement_recon.sql`：`settlement_reconciliations` 补
`tolerance / ticket_id / operator_id / resolution / resolution_note / resolved_at / updated_at`；
`tickets` 补 `source / ref_type / ref_id`；加三个索引。
**真实库已应用（`pending=[]`，107→108）。**

## 4. 界面

左侧新增「财务」页（`#nav a[data-view="finance"]`，右侧计数 = 待处置数）：

- **对账概览**：待处置 / 差异记录 / 差异金额 / 已核销 四张 KPI + 口径签名行
  （容差 ±0.01、分档阈值、未关闭差异工单数、等通道数据的批次数）。
- **录入通道总额并对账**：批次号 + 通道总额 → 一次点击对账；提示分三种
  （已平 / 记 pending / 差异并建单，且区分「已建单」与「复用已有差异单」）。
- **对账记录表**：`# / 批次 / 订单 / 我方 / 通道 / 差异 / 状态 / 工单 / 处置`，
  差异带符号与红/橙着色，工单列直接显示 `#id + 状态`；顶部四个筛选（待处置/有差异/已平/已核销）。
- **行内处置面板**：点「处置」展开，填备注后点四个动作之一；
  `step_up_required` 会被翻译成「这个动作需要二次验证码」而不是抛原始错误码。

## 5. 实测

后端 `scripts/r203_be.py`（临时库 `D:\wbshots\r203ws`）：**25/25 PASS**

| 段 | 断言 | 实测 |
|---|---|---|
| A | 分账提交内部合计正确；无通道总额 → pending 且**不建单** | `total=100.0`、tickets 计数不变 |
| B | 通道=内部 → matched 无单；差 1.5 → diff + 建单 + 工单字段/SLA/事件齐 | `diff=-1.5`、`source=reconcile`、`reconcile_diff=1` |
| C | 同一批次重复对账**复用同一张工单**（不刷单） | `ticket=1`（第二次仍为 1） |
| D | 差 200 → high；差 1500（负数）→ urgent | `prio=high` / `prio=urgent` |
| E | 处置结案 + 操作人/备注/时间留痕 + 工单关闭 + 事件；重复处置 409；平账 409；非法动作 409 | 全中 |
| F | repost 打回 2 条分账为 pending、批次转 reposted；开 2FA 后无码 401、带码 200 | `reset=2`、`step_up_required` → `ok:true` |
| G | 差异列表带 `ticket_status/order_id`；stats 容差 0.01 且计数一致 | `n=1`、`diff_count=1` |
| H | 无凭据 401；无 `finance:settle` 403 | `forbidden:finance:settle` |

界面 `scripts/r203_ui.py`（临时库服务 8014）：**10/10 PASS，RESULT PASS**

概览 KPI → 容差写明 → 表格 2 行 → 有「未录」批 `mock-batch-3` → 界面录 800（内部 1000）
→ 提示「差异 -200.00 → 已建单 #2（high）」→ 处置面板展开 → 「以通道账为准」
→ 提示已处置 → 已核销列表出现结论。

回归：`pytest -k "settlement or refund or tickets or sla or oncall or notify"` → **26 passed**。

## 6. 踩坑

1. **`sqlite3.Row` 没有 `.get()`**：`batch.get("provider")` 直接把接口打成 500。
   财务口这种"读一行就用"的地方一律 `dict(row)` 再用。
2. **幂等键取错**：第一版按 `ref_id = 对账记录 id` 查旧工单，而每次对账都插**新**记录，
   于是「每次查不到 → 每次新建」，重复对账把工单刷成两张（自检 C1 直接红）。
   幂等必须按**批次**：`JOIN settlement_reconciliations r ON r.id=t.ref_id WHERE r.batch_id=?`。
3. **UI 里没有 pending 行**：seed 只给「有通道总额」的两批做了对账，第三批压根没对账记录，
   表里自然没有「未录」行，断言直接挂。修法是 seed 也对第三批调一次 `reconcile_batch(None)`——
   这也正好说明 pending 是"对账动作"产生的状态，不是"提交分账"产生的。
4. **临时库删不干净**：先 `Remove-Item` 再停服务，Windows 下目录被占用删不掉（`-ErrorAction SilentlyContinue`
   还把失败吞了），结果服务指着半个库跑，注册 409、表格 0 行。顺序必须是**先停服务 → 再删库 → 再起服务**。

## 7. 还没做（边界）

- **真实通道对账单没有对接**：`statement` 现在吃人工录入或"你自己转发的回调"，
  支付宝/微信的账单下载与验签要真实密钥（P0 里同一条外部依赖）。
- **只标记不调账**：`accept_provider` 記錄结论但不改 `revenue_splits.amount`；
  真要按通道改金额，属于资金账调整，应走审批流而不是处理台一键改。
- **对账维度只有批次**：没有按商户/日切/通道维度汇总对账，等接入真实通道账单再补。

## 8. 文件清单

新增

- `app/migrations/108_settlement_recon.sql`
- `app/settlement_api.py`
- `scripts/r203_be.py`、`scripts/r203_ui.py`
- `docs/R203_REPORT.md`
- `docs/screenshots/r203-a-recon-board.png`（财务页：概览 + 差异表）
- `docs/screenshots/r203-b-resolve-panel.png`（录入通道总额 → 建单 + 处置面板）
- `docs/screenshots/r203-c-resolved.png`（已核销列表）

修改

- `app/settlement.py`（对账/建单/处置/统计/列表，整体重写）
- `web/app.html`（新增「财务」页与侧栏入口，侧栏计数接 stats）
- `docs/REMAINING_v2.md`、`docs/ROADMAP_P0_P7.md`
