# 仓库清单

```
ai-workbench/
├── app/                 FastAPI 后端（47 个迁移 + 路由 + 领域模块 + providers）
├── web/                 单页工作台、登录/重置/后台/发票/收集箱/状态页、PWA、Three.js 引擎
├── chrome-ext/          MV3 采集插件（manifest/background/popup）
├── scripts/             启动、迁移、体检、验收、备份、打包、provider 切换
├── tests/               e2e、合规链路、分账、退款红冲、登记、隐私、认证、审批、同步、AI 标识
├── docs/                总纲、交接、未完成项、API、权限、错误码、环境变量、迁移顺序、上线清单
│   └── legal/           条款/隐私/规则/许可/结算/未成年人等草案骨架
├── deploy/              Caddyfile、docker-compose、生产 env 模板、Prometheus 告警
├── eval/                评测门禁（thresholds.json）
├── .github/workflows/   CI（迁移检查 + 应用 + 表结构 + pytest）
├── requirements*.txt
├── .env.example
└── README.md
```

## 文件职责速查

| 路径 | 职责 |
|---|---|
| `app/db.py` | SQLite 连接、迁移执行与状态 |
| `app/main.py` | 应用装配、`*_api` 自动装载、静态托管 |
| `app/indexer.py` | 分块、FTS 索引与检索 |
| `app/importer.py` / `parsers.py` | 入库与多格式解析 |
| `app/payments.py` | 支付回调总闸（幂等 + 校验 + 许可 + 快照） |
| `app/licenses.py` | 效果包/数据集许可签发 |
| `app/refund.py` | 退款、许可撤销、发票红冲、重试 |
| `app/settlement.py` | 分账提交与对账 |
| `app/snapshots.py` / `snapshot_api.py` | 快照签名与证据包 |
| `app/registration.py` / `assessment.py` | 数据集登记与重要数据评估 |
| `app/cross_border.py` | 跨境 endpoint 管控 |
| `app/sync_lww.py` / `crdt_sync.py` | 多端同步与冲突 |
| `app/compute_*.py` | 算力调度、执行、计费、争议 |
| `web/app.html` | 工作台壳层（KPI / 搜索 / AI / 授权 / 合规 / 任务 / 设置） |
