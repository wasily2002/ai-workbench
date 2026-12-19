# 上线清单

## 技术

- [ ] `apply_migrations()` → `applied=47 failed=0`
- [ ] `/api/health` → `ok:true` 且 `schema_versions=47`
- [ ] `pytest -q` 全绿
- [ ] `scripts/acceptance_matrix.py` 全 PASS
- [ ] `WORKBENCH_API_TOKEN` 已设为强随机值，`ALLOW_X_USER_ID=false`
- [ ] HTTPS 由 Caddy 终结，`/api` 反代、`/static` 直出
- [ ] 备份任务已挂（本地 + `OFFSITE_BUCKET` 异地）
- [ ] Prometheus 抓取 `/metrics`，三条告警已生效
- [ ] 日志目录轮转（`logs/`），不落明文证件号

## 合规

- [ ] TERMS / PRIVACY / PLATFORM_RULES 经律师审阅并公示 7 天后生效
- [ ] 隐私政策列明采集项、目的、法律依据、留存期限（证件号 5 年 / 手机邮箱 3 年）
- [ ] PIA 完成，跨境默认关闭，白名单经审批
- [ ] 重要数据评估结论落库（`data_assessments`）
- [ ] 未成年人保护条款与监护人同意流程可用
- [ ] AI 生成内容标识在所有出口可见
- [ ] 举报 48 小时、争议 7/30 天 SLA 有值班人

## 资金与票据

- [ ] 支付商户资质、回调验签在真实密钥下回归
- [ ] 分账比例与结算周期写入合同
- [ ] 发票开具与红冲流程跑通一笔真实单
- [ ] 退款与许可撤销联动验证

## 运营

- [ ] 工单入口、值班表、应急预案
- [ ] 数据导出与账号注销可用
- [ ] 版本变更记录与回滚脚本
