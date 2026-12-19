# 开发交接包（HANDOFF_TO_DOUBAO_FULL）

## 交付物

1. `app/`：FastAPI 后端（47 个迁移、路由、领域模块、provider 适配层）
2. `web/`：单页工作台 + PWA + Three.js 引擎骨架
3. `chrome-ext/`：采集插件（MV3）
4. `scripts/`：启动、迁移、体检、验收、备份、打包
5. `tests/`：端到端 + 合规链路 + 安全 + 同步
6. `docs/`：总纲、API 索引、权限、错误码、环境变量、上线清单
7. `deploy/`：Caddy + docker-compose + Prometheus 告警

## 接手顺序

1. 读 `docs/PROJECT_MASTER.md` 与 `docs/STATUS_REPORT.md`
2. `scripts/run_all_checks.ps1` 跑通本地
3. 按 `docs/REMAINING_v2.md` 的优先级继续开发
4. 上线前逐项勾 `docs/GO_LIVE_CHECKLIST.md`

## 需要外部输入的事项

- 支付：支付宝/微信商户号、应用私钥、平台公钥、APIV3 密钥
- 电子签、开票、实名、分账、登记、公证：各服务商账号与接口文档
- 律师审阅：TERMS / PRIVACY / PLATFORM_RULES / SETTLEMENT / MINOR_PROTECTION
