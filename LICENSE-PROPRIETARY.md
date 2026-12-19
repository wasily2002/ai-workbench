# 商业模块专有许可（Proprietary License）

Copyright (c) 2026 wasily2002. All rights reserved.

本文件适用于下列**商业模块**，与仓库根 `LICENSE`（Apache License 2.0）并存；两者冲突时，以本文件对这些路径的约定为准。

## 适用路径（商业模块，专有）

| 路径 | 说明 |
|---|---|
| `app/payments.py`、`app/payments_api.py` | 支付通道与回调 |
| `app/invoices_api.py` | 发票 |
| `app/orders_api.py` | 订单 |
| `app/refund.py` | 退款 |
| `app/settlement.py` | 分账/结算 |
| `app/quota.py` | 配额与计费限额 |
| `app/cross_border.py` | 跨境支付/合规 |

## 权利限制

未经著作权人书面许可，不得：

- 复制、修改、分发、再许可上述文件或其衍生作品；
- 将上述文件用于商业产品、SaaS 服务或对外交付；
- 移除本文件与版权声明。

## 允许

- 在线阅读与评审；
- 在经书面许可的环境中部署试用；
- 通过公开接口（HTTP API）调用，不视为对源码的再分发。

## 免责

商业模块按「现状」提供，不提供任何明示或默示担保。技术存证（哈希、签名、时间戳）不替代法律凭证；涉及交易、发票、公证的业务须由持牌机构与律师复核。

## 商用授权

如需商用授权、定制开发或私有化部署，请联系仓库所有者。

---

除上表列出的商业模块外，其余内容（`app/` 其他文件、`hud/`、`cli/`、`tests/`、`docs/`、`workbench-plugin-template/`、`workbench-registry/` 等）均按根 `LICENSE` 的 Apache License 2.0 授权，可自由使用、修改、分发与商用，需保留版权与许可声明。
