# R204：未成年人支付前置拦截 —— P1 收口

> 对应 `docs/REMAINING_v2.md` P1「未成年人支付拦截接入真实支付前置校验」。
> 结论先行：`app/minor.py` 早在 P1-6 就有 `can_trade()`，但**没有任何支付路径调用它**；
> 本轮把这层判定真正焊进 `pay.create_topup`，位置在**生成支付串之前**，
> 并在工作台「设置」页给出可操作的守护台（生日、监护人同意、成员绑定、拦截留痕）。

## 1. 为什么必须放在 `create_topup` 里

一旦接口返回了 `pay_url` / `qr_text`，用户已经在第三方收银台上。
这时候再拦，等于先收钱再退款——不是门禁，是纠纷。

所以：

```
POST /api/pay/topup
  ├─ 群/成员存在性
  ├─ minor_pay.precheck(member, cents, conn)   ← 同一个事务
  │    ├─ 拒 → 抛 PayError(reason) → 403，**不插订单**
  │    └─ 过 → 继续
  ├─ INSERT pay_orders（带 minor_tier / minor_check 快照）
  └─ 返回单号 + 支付串 + minor 结论
```

被拒时同一事务里写一条 `minor_pay_attempts`（结果 `blocked`），
所以「拒了但没留痕」「留痕了但其实放过」两种情况都不可能发生。

## 2. 三条必须定死的口径

| 口径 | 决定 | 依据 |
|---|---|---|
| 档位限额 | `<8` 禁付；`8–16` 单笔 50 / 月 200；`16–18` 单笔 100 / 月 400（元） | 取自**游戏防沉迷的付费限额**。电商/工具类没有统一强制标准，故只作保守默认值，可用 `WB_MINOR_LIMITS="单笔,月,单笔,月"`（分）覆盖 |
| 月度累计按谁算 | 按**账号**（`users.id`）汇总，不按群成员 | 同一个人在两个群各充一遍，额度是一个人的；成员必须先绑账号（`chat_members.user_id`） |
| 月份基线 | UTC | 与 `pay._now()` 同基线；用本地时区会让东八区 1 号凌晨对到上个月 |
| 退款 | **不回冲额度** | 否则「充 200 → 退 200 → 再充 200」可无限刷额度 |
| 未绑定账号的成员 | 默认放行 + 记 `skipped` 审计；`WB_MINOR_STRICT=1` 则拒 | 群里有 AI 成员和游客成员，没有账号；是否严拒是部署方的合规选择，不替用户决定 |

拦截顺序（未成年时）：`监护人同意 → <8 禁付 → 单笔 → 月累计`，
每步给出最具体的那一个理由，前端直接显示这个理由。

## 3. 接口（`app/minor_api.py`）

| 方法与路径 | 作用 | 权限 |
|---|---|---|
| `GET /api/minor/limits` | 三档限额（反映 env 覆盖）+ 月份 + 是否严格模式 | 公开 |
| `GET /api/minor/status?user_id=` | 年龄/档位/限额/本月已用/剩余/同意状态/已绑成员/最近拦截 | 本人；他人需 admin |
| `POST /api/minor/bind` | 把群成员绑到登录账号 | 本人；他人需 admin |
| `POST /api/minor/birthdate` | 生日（校验格式、未来、>120 岁），立即重算档位 | 本人 |
| `POST /api/minor/guardian-consent` | 监护人同意（身份证**只存 sha256**，不回显） | 本人 |
| `POST /api/minor/consent/revoke` | 撤回同意 → 立即恢复拦截 | 本人 |
| `POST /api/minor/precheck` | 干跑预检（给收银台前一步提示；被拒仍留审计） | 公开 |
| `GET /api/minor/attempts` | 拦截/未校验留痕 | 本人；他人需 admin |
| `GET /api/minor/members` | 已绑定成员 + 待绑定真人成员（点选绑定用） | 本人 |

迁移 `109_minor_pay.sql`：`chat_members.user_id`、`pay_orders.minor_tier/minor_check/guardian_consent_id`、
`minor_pay_attempts`（含 `tier/limit_cents/month_used_cents/detail_json` 快照）+ 索引。
**真实库已应用，`pending=[]`。**

## 4. 界面（设置页新增一块「未成年人守护」）

- 四张 KPI：年龄档（未成年/成年 + 档位 + 岁数）、本月已用、本月剩余、监护人同意。
- 口径签名行：单笔/月累计限额、按账号汇总、UTC、退款不回冲；严格模式时额外标出。
- 生日录入（保存即重算档位）、监护人表单（姓名/证件号/联系方式）+ 撤回同意。
- 已绑定成员徽标 + 待绑定成员按钮（一点即绑）。
- 最近拦截表：`# / 成员 / 金额 / 结论（已拦截·未校验放行）/ 原因（中文）/ 限额·已用 / 时间`。

## 5. 实测

后端 `scripts/r204_be.py`（临时库 `D:\wbshots\r204ws`）：**25/25 PASS**

| 段 | 断言 |
|---|---|
| A | 默认三档 0/50-200/100-400；`WB_MINOR_LIMITS` 覆盖后生效且 `source` 标注 |
| B | 未绑定成员默认放行且记 `skipped`；`WB_MINOR_STRICT=1` 时 403 `minor_unverified` |
| C | 未成年未同意 → 403 `guardian_consent_required`，且**订单数为 0** |
| D | 同意落库（证件只存 sha256）；60 元被拒 / 50 元放行，订单落 `minor_tier=8_16`、`minor_check=ok` |
| E | 连下 4 笔 50 顶满 200 → `monthly_limit`；已用 20000/剩余 0；**退款后已用仍 20000** |
| F | 不满 8 周岁即使有同意也拒（`minor_under_8`） |
| G | 16–18 档 120 元拒 / 100 元放行 |
| H | 成年账号 3000 元不受限（`tier=adult`） |
| I | 无凭据 401；读他人状态 403；未来生日 400 |
| J | 留痕含 `per_order_limit/monthly_limit`，且带 `limit_cents=5000` 与当月已用快照 |

界面 `scripts/r204_ui.py`（临时库服务 8014）：**14/14 PASS，RESULT PASS**

设置页出现守护卡 → 点选绑定成员（已绑定 1）→ 12 岁生日 → 档位「8–16 周岁·12 岁」
且限额 ¥50/¥200 → 提交监护人同意（KPI 变「已同意」）→ 链路外真下单 50 元通过并带档位 →
120 元在同一链路 403 `per_order_limit` → 刷新后拦截表出现「已拦截 / 超过单笔限额 / ¥120.00」，
KPI 变「¥50.00 已用 / ¥150.00 剩余」。

回归：`pytest -k "pay or settlement or minor or group or wallet"` → **52 passed, 3 failed**。
三条失败全部与本轮无关（既有债，已单独记录）：
`test_r52_group_chat::test_at_ai_runs_real_tool`（群 AI 没真调 `time.now`）、
`test_r52_group_ui::test_nav_has_group_entry_and_narrow_folding`（`nav.js` 已重构成 HUD 导航，
测试还在断言旧写法 `CORE.slice(0,3)`）、
`test_r94_group_reply::test_at_all_with_open_question_speaks_once`（群内提问被识别成自我改动提案）。

## 6. 踩坑

1. **`strict` 的布尔解析**：写成 `os.getenv(...).lower() == "true"`，实测设 `WB_MINOR_STRICT=1`
   不生效（自检 B3 直接红）。运维习惯是 `1`，所以取值集合扩成 `1/true/yes/on`。
2. **限额算式自己先算错**：第一版自检用「50 + 150 = 200」验证月累计，但 150 单笔就已经超过
   单笔 50 的上限——测的是 `per_order_limit` 不是 `monthly_limit`。改成 4 笔 50 顶满。
3. **年龄边界**：`years_ago(16, +30 天)` 算出的是 15 岁（生日已过 30 天 → 还没满 16），
   要 `-30 天` 才是刚满 16。边界测试必须朝目标档位内侧偏。
4. **`go()` 双渲染打断 async 视图**：`go(view)` 既写 `location.hash` 又直接调 `renderView`，
   `hashchange` 会再渲染一次。同步视图看不出来，`paintMinor()` 在 `await` 之后
   `document.getElementById('mn-bd-save')` 就拿到 null（Playwright 报
   `Cannot set properties of null (setting 'onclick')`）。修法：写完后先判 `box.isConnected`，
   子元素一律在 `box` 内 `querySelector`——这样旧那次渲染直接作废，不再作用于已被替换的 DOM。
5. **临时库重建顺序**：先停 8014 再删目录（Windows 下句柄锁住目录删不掉，且
   `-ErrorAction SilentlyContinue` 会把失败吞掉，服务指着半个库跑）。

## 7. 还没做（边界）

- **没有实名/公安身份核验**：年龄来自用户自填生日，接公安实名要真实供应商与资质（外部依赖）。
- **监护人同意没有短信/邮件回执**：现在是监护人自填 + 存哈希，真正的「双人确认」
  要短信或邮件通道，同 P1 第一条待凭据。
- **真实支付通道未接**：门禁在 `create_topup` 这一层，接微信/支付宝只换 provider 与密钥，
  但「通道侧拒绝未成年人支付」的二次校验要网关支持。
- **家长端报告页没做**：现在只有本账号视角的拦截清单，没有「监护人独立登录查看孩子消费」的入口。

## 8. 文件清单

新增

- `app/minor_pay.py`（门禁：档位/累计/审计）
- `app/minor_api.py`（`/api/minor/*` 九个端点）
- `app/migrations/109_minor_pay.sql`
- `scripts/r204_be.py`、`scripts/r204_ui.py`
- `docs/R204_REPORT.md`
- `docs/screenshots/r204-a-minor-tier.png`（未成年档位 + 未同意）
- `docs/screenshots/r204-b-guardian-consent.png`（同意后）
- `docs/screenshots/r204-c-blocked-trail.png`（拦截留痕 + 已用/剩余）

修改

- `app/pay.py`（`create_topup` 前置门禁 + 订单快照）
- `app/pay_api.py`（六个 minor 类错误码映射 403/404）
- `web/app.html`（设置页「未成年人守护」卡片 + `paintMinor`）
- `docs/REMAINING_v2.md`、`docs/ROADMAP_P0_P7.md`
