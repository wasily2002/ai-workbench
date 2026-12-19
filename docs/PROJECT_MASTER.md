# 项目总纲（PROJECT_MASTER）

## 1. 定位

本地优先的个人 AI 工作台（采集/索引/检索/带引用问答）+ 开放世界引擎（Three.js + 轻量 ECS + Rapier）
+ 数据与效果资产授权交易基础设施（订单/支付/许可/分账/发票/证据包/合规）。

## 2. 非目标

- 不替代 Windows 内核，不接管 NTFS
- 不碰交易本金，不做资金池
- 不把链当运行时（链只做锚定）
- 默认不采集全部浏览历史
- 不让 AI 生成任意 JS（脚本只能来自签名效果包）
- 不从头训练模型

## 3. 数据模型主线

`files → file_versions → blobs` 为内容层；`chunks (+ chunks_fts) → embeddings` 为检索层；
`orders → payments → effect_licenses / dataset_licenses → invoices → compliance_snapshots / compliance_packs`
为交易与合规层；`worlds / world_sessions / universe_worlds` 为世界层；`sync_queue / sync_conflicts` 为多端同步层。

## 4. 关键不变量

1. 同一订单只有一条有效许可（唯一索引保证）
2. 支付回调幂等：同 (order_id, provider_trade_no) 不重复记账
3. 合规快照一次订单只生成一次，哈希 + Ed25519 签名可验
4. 数据集未登记（`registration_status != registered`）不得发放许可、不得对外提供算力
5. 未成年人未获监护人同意不得下单与收款
6. 跨境 endpoint 默认拦截，白名单或显式开关才放行
7. AI 回答必须带 `ai_label` 与 sources，无来源时明确说明"本地知识库没有"

## 5. 分层

- 接入层：FastAPI 路由（`*_api.py` 自动装载）
- 领域层：payments / licenses / snapshots / settlement / refund / registration / assessment …
- 基础设施层：db / crypto / outbox / backup / anchor / cross_border

## 6. 运行形态

单机进程（uvicorn）+ SQLite WAL + 后台 asyncio 任务；可加 LAN token 供手机/PWA 访问；
`ALLOW_OVERSEAS` 关闭时仅境内可部署对外服务。

## 7. 验收口径

`apply_migrations()` 输出 `applied=47 failed=0`；`/api/health` 返回 `ok:true` 且 `schema_versions=47`；
`pytest -q` 全绿；`scripts/acceptance_matrix.py` 全部 PASS。
