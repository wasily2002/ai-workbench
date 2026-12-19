# 许可决策（已定：方案 B）

**结论**：核心 Apache-2.0 + 商业模块专有。2026-12-19 由仓库所有者确认「按 B」。

## 生效范围

| 范围 | 许可 | 文件 |
|---|---|---|
| 核心：`app/`（除下表）、`hud/`、`cli/`、`tests/`、`docs/`、`workbench-plugin-template/`、`workbench-registry/`、`scripts/` | Apache License 2.0 | 仓库根 `LICENSE` |
| 商业模块：支付、发票、订单、退款、结算、配额、跨境 | 专有（All rights reserved） | `LICENSE-PROPRIETARY.md` |

商业模块清单：

```
app/payments.py
app/payments_api.py
app/invoices_api.py
app/orders_api.py
app/refund.py
app/settlement.py
app/quota.py
app/cross_border.py
```

每个商业模块文件首行已加标注：`# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).`

## 边界说明

- 插件（`workbench-plugin-template/` 派生的第三方插件）作者自选许可，模板默认 `Apache-2.0`；插件无需继承本仓库商业模块许可。
- 通过 HTTP API 调用商业模块不构成源码再分发。
- 混合部署（核心 Apache + 商业模块二进制）在 Apache-2.0 下允许，商业模块仍需授权。
- 商标、品牌名不在许可范围内。

## 后续动作

- 贡献者 PR 默认按 Apache-2.0 授权；商业模块目录不接受外部 PR。
- 发布发行版时，`LICENSE` 与 `LICENSE-PROPRIETARY.md` 必须同时随包分发。
