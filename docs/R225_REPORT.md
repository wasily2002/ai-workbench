# R225 报告 · 邮件做成「门牌号」+ 区块链存证 + 3D 链视图（合规口径）

**用户原话**：「邮件部分要实现，这个相当于门牌号，这个要用区块链实现，区块连部分要用 3d 方式观看，同时完善区块链的功能，这个功能要符合国家政策」。

**一句话结论**：邮件不再是「配一个外部邮箱账号」，而是**世界里的门牌号**——`名字@wb` 是身份锚点，登记与撤销都上链；每封站内信只把**主题/正文摘要**锚进链，正文和附件留在本机；链本身是**六种登记类交易的联盟链**（无余额、无转账、无代币、无挖矿），因此「符合国家政策」不是一句口号，而是 `/api/chain/compliance` 里 9 项逐条由**代码事实**推出来的（回填备案号前是 8/9，回填后 9/9）。链用 `hud/chain3d.html` 的三维视图看：一边一块、点块长 Merkle 树。

自检：`scripts/r225_chain.py` **22/22 PASS**；单测 `tests/test_chain_core.py` **6 passed**；整链校验 10 项（含块签名、交易签名、Merkle 根、状态重放）全通过。

---

## 1. 为什么是「联盟链」而不是「发币链」

用户要的「门牌号」是**身份锚点**，不是资产。所以链上的东西只有三类：谁的号（登记/撤销）、某封邮件在某个时刻存在过（摘要锚定）、某份业务证据存在过（证据锚定）。于是：

- 交易种类白名单只有 6 种：`addr_register / addr_revoke / mail_anchor / evidence_anchor / node_join / compliance_filing`。
- `ASSET_LIKE = ("token","transfer","mint","burn","balance","swap","stake")`，`_payload_ok()` 直接拒；`stats.kinds` 只有上面 6 个键，**没有余额概念**，自然也没有手续费、激励、共识挖矿。
- 合规面板的「不涉代币与挖矿」一项，取的就是这两个代码事实（`KINDS ∩ ASSET_LIKE == ∅`、无 balance 表），而不是写死 `ok: true`。

代价也要说清楚：单节点出块 + 显式 `export/import` 追块，**不是**公链那种抗审查网络；这恰好是境内监管要求的样子（备案、实名、可查、可导出），但也意味着「多节点真实组网」还没做，见 §7。

## 2. 门牌号（世界地址）

- 形态：`name@wb`。`WB_CHAIN_DOMAIN` 默认 `wb`；`ADDR_RE` 限小写字母/数字/`._-`，1–32 位，全局唯一。
- 每个门牌号**独立一对 Ed25519 密钥**，私钥落 `workspace/.chain/addrs/<addr>.key`；节点自身密钥在 `workspace/.chain/node.key`。发信由门牌号私钥签名，验链时逐笔验签——所以「这封信是不是这个号发的」可以离线复核。
- 登记即入块（`register_address()` 内部立刻 `seal()`），返回 `height`；重复登记返回 `addr_taken`；**撤销是终态**，撤销后再往该号发信被拒（自检 ⑨）。

## 3. 邮件：正文不上链，只锚摘要

- 正文/附件原文只写本地表 `mail_addr_msgs`（`UNIQUE(msgid, owner_id, folder)`），链上 payload 只有 `from / to / subject_digest / body_digest / att_count / sent_at`。
- 摘要算法默认 **SM3**（`hashlib` 实测本机支持，`WB_CHAIN_HASH=sm3`，可切 sha256）。
- 收件人可自己重算：自检 ⑤ 用 Python 独立算 `SM3(正文)`，与链上 `body_digest` 逐字节相等。

这套做法的因果很直白：链的价值是「不可改的时间戳」，正文进链既违法（超范围收集）又贵（链上存储），所以只存摘要；需要看原文时，从本地表取原文、重算摘要、与链上比对——一致即证明「这封正文没被改过、且在那一刻存在」。

## 4. 内容预审（入链前）

`moderate()` 两道闸：

- **涉密/禁止传播词**（默认 `国家秘密/绝密/机密/涉密`，可用 `WB_CHAIN_BLOCK_WORDS` 覆盖）→ `block`，发送接口直接拒绝落库、不产生交易（自检 ⑧）。
- **个人敏感信息**（身份证/银行卡/手机号正则）→ `review`：**不拦发**，只提示并记审计（自检 ⑦）。理由：站内信是业务沟通，一刀切拦截会把正常单号、账号沟通也堵死；能拦的是违法传播，需提示的是「你正在把敏感信息放进来」。
- 已做重叠抑制：同段数字只报一次，身份证不会被同时报成银行卡。

## 5. 3D 观看（`hud/chain3d.html` + `hud/js/chain3d.js`）

- 只用本地 `/static/vendor/three.min.js`，不引 CDN、不引字体文件（标签是 canvas 贴图）。
- 块沿 +X 排开 + Z 方向正弦摆动：既是「先后顺序」的一条链，又不会在俯视下退化成一条竖线。块高随交易数放大，按交易种类上色（邮件锚定/门牌号登记/证据锚定/备案节点/待打包）。
- 点方块 → 用后端返回的 `merkle_levels` 在**方块正上方**长出 Merkle 树（层高 1.5，叶子沿 +X 排开），树顶标 `MERKLE <根前12位>`。
- 右侧五页签：链 / 区块 / 门牌号 / 邮件 / 合规；拖动旋转、滚轮缩放、悬停摘要、Esc 取消。
- 空链就是空画面：方块数 == `/api/chain/blocks` 的块数（自检 ⑯），不存在「装饰动画假装有数据」。

**这一轮修的两个视觉错误**（都是截图暴露的）：

1. Merkle 树原本沿「径向」外移 9 单位 → 从视角看被甩到方块右后方、跑到画面外；树顶精灵 `scale=30` 直接糊屏。改为**向上长**（Merkle 本来就是向上两两合并的结构），标签 `scale=1.15`。
2. 相机只在首帧拟合一次距离。链一直在长（26→31→36 块），跑几轮后最近的几个块被甩出左下角。改为**用户没接管机位前，每次刷新按新链长重算距离**（`halfW/0.50 + 16`，pitch 0.42→0.34），一旦 `pointerdown/wheel` 就置 `V.touched` 不再抢镜头。

## 6. 合规 9 项（逐项都有法律依据，逐项由代码事实推出）

| 项 | 依据 | 由什么事实推出 |
|---|---|---|
| 备案号 | 《区块链信息服务管理规定》4、11 条 | `chain_filing.filing_no` 是否为空 |
| 使用者实名 | 同上 8 条 / 《网络安全法》24 条 | 写接口必须 `_need_uid()`，匿名只读 |
| 内容安全审核 | 同上 9、10 条 / 《网络安全法》47 条 | `moderate()` 存在且审计表有行 |
| 日志留存 ≥ 6 个月 | 《网络安全法》21 条 | `retention_days ≥ MIN_RETENTION_DAYS=180`，prune 不许调低 |
| 数据境内 | 《数据安全法》21 条 / 《个人信息保护法》40 条 | 全落本地 SQLite，无对外广播 |
| 不涉代币与挖矿 | 94 号文 | `KINDS ∩ ASSET_LIKE == ∅`，无余额表 |
| 最小必要 | 《个人信息保护法》6 条 | 链上只有摘要 + 登记元数据 |
| 密码算法 | 《密码法》12、27 条 | SM3 摘要；签名 Ed25519 |
| 监管查询与导出 | 同上 16 条 | `GET /api/chain/export` / `verify` |

实测：初始 **8/9**（缺备案号，如实标红）→ 回填「（演示）京网信备 1101080000000000 号」后 **9/9**，且回填本身写链留痕（自检 ⑬⑭）。

**如实标注不假装合规的两处**：签名用 Ed25519 而非 SM2——商用密码场景应换 SM2，`alg` 随块/交易记录，换算法不影响旧块验签；备案号是演示值，不是真备案。

## 7. 实测数字（2027-01-01 13:36，库 `D:\wbshots\r225ws\index\metadata.db`）

```
链高 36 · 已入块交易 50 · 待打包 0 · 门牌号 7（含已撤销 7）· 站内邮件 14 · 节点 1
种类分布 addr_register 14 / addr_revoke 7 / evidence_anchor 21 / mail_anchor 7 / compliance_filing 1
链头 95e1e99530775220c4a622cfdf4b453fa565f777144afb0c9184a1d877b64c7d
hash sm3 · addr_domain wb · verify /api/chain/verify → ok: true · 合规 9/9 · 审计 95 行
```

代码体量：`app/chain_core.py` 44.5 KB、`app/chain_api.py` 12.5 KB（21 路由）、`hud/js/chain3d.js` 37.3 KB、`hud/chain3d.html` 8.3 KB、`app/migrations/113_chain_mailbox.sql` 3.9 KB、`scripts/r225_chain.py` 14.3 KB、`tests/test_chain_core.py` 5.2 KB。

## 8. 还没做（不回避）

- **联盟多节点真实组网 / NAT 穿透**：现在只有 `node_join` 登记 + 手工 `export/import` 追块，`nodes=1`。
- 门牌号目前固定后缀 `@wb`；自有域名后缀、密钥导出迁移都没做（用户未提）。
- 备案号是演示值；真备案下来要改 `chain_filing`。
- 邮件目前是站内直投，与原有外部 IMAP/SMTP 账号体系（`app/mail_api.py`）尚未打通「同一封信本地留档 + 链上锚定」的自动流程。

## 9. 复跑

```powershell
cd D:\wasily-work\ai-workbench
$env:PYTHONPATH='D:\wasily-work\ai-workbench'; $env:PYTHONIOENCODING='utf-8'
$env:WB_BASE='http://127.0.0.1:8035'; $env:WB_SHOT_DIR='D:\wbshots'; $env:WORKBENCH_WORKSPACE='D:\wbshots\r225ws'
.\.venv\Scripts\python.exe scripts\r225_chain.py     # 22/22，截图落 D:\wbshots\r225-*.png
.\.venv\Scripts\python.exe -m pytest tests\test_chain_core.py -q   # 6 passed
```

## 10. 截图

| 文件 | 内容 |
|---|---|
| `docs/screenshots/r225-a-chain3d.png` | 链页：36 块斜向排列、块标签 `#高度·笔数`、右栏链高度/交易/门牌号真实数 |
| `docs/screenshots/r225-b-merkle.png` | 选中块上方长出 Merkle 树 + `MERKLE 0bd0a8ab6f07` 标签；右栏块哈希/上一块/Merkle 根/Ed25519 验签通过/块内三笔交易 |
| `docs/screenshots/r225-c-addresses.png` | 门牌号页：登记表单 + 列表（有效 / 已撤销） |
| `docs/screenshots/r225-d-mail.png` | 邮件页：写信（只提示「正文留本机，摘要入链」）+ 收件/已发出，条目带「已入链 #9」 |
| `docs/screenshots/r225-e-compliance.png` | 合规页：9/9 徽标 + 九项法律依据 + 备案号回填表单 |
| `docs/screenshots/r225-selftest.txt` | 22 项自检逐条结果 |
