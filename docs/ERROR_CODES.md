# 错误码

| HTTP | detail | 触发 |
|---|---|---|
| 401 | `missing_credentials` | 无 Bearer 无 LAN token |
| 401 | `invalid_token` | Bearer 无效 |
| 401 | `invalid_credentials` | 用户名密码错 |
| 401 | `invalid_totp` | 两步验证码错 |
| 423 | `account_locked` | 5 次失败锁 15 分钟 |
| 403 | `forbidden:<perm>` | RBAC 缺权限 |
| 403 | `dataset_not_registered` | 数据集未登记 |
| 403 | `cross_border_blocked` | 境外 endpoint |
| 403 | `minor_guardian_consent_required` | 未成年人未获监护人同意 |
| 202 | `approval_required:<type>:<ref>` | 高风险操作需审批 |
| 400 | `fail:app_id_mismatch` | 支付宝 app_id 不符 |
| 400 | `fail:seller_id_mismatch` | seller_id 不符 |
| 400 | `fail:amount_mismatch` | 金额不符 |
| 400 | `fail:time_skew_exceeded` | 时间超窗 |
| 400 | `fail:order_not_found` | 订单不存在 |
| 404 | `chunk_not_found` | 引用 chunk 不存在 |
| 404 | `order_not_found` / `dataset_not_found` / `session_not_found` | 对象不存在 |
| 400 | `order_not_paid` | 未支付订单开票 |
| 409 | `username_exists` | 用户名占用 |
