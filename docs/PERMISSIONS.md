# 权限点

| 权限点 | 用途 | 默认角色 |
|---|---|---|
| `*` | 全部 | admin |
| `dataset:create` | 创建数据集 | creator |
| `dataset:register` | 提交登记 | creator |
| `dataset:license` | 发放许可 | creator |
| `dataset:compute` | 计算数据集 | buyer |
| `effect:install` | 安装效果包 | creator |
| `effect:order` | 效果包订单 | buyer |
| `order:create` | 创建订单 | creator / buyer |
| `finance:refund` | 退款 | admin |
| `finance:settle` | 分账 | admin |
| `admin:report` | 处理举报 | admin |
| `admin:ticket` | 处理工单 | admin |

## 使用方式

```python
from app.rbac import require

@router.post("/api/finance/refund")
@require("finance:refund")
def refund(user_id: int, body: dict):
    ...
```

`require` 会解析 `Authorization: Bearer` 或 `X-User-Id`（仅 `ALLOW_X_USER_ID=true` 时），
缺权限返回 `403 forbidden:<perm>`。

## 高风险操作审批

`dataset_license` / `settlement` / `refund` 三类操作在未获审批时返回
`202 approval_required:<type>:<ref>`，需管理员在 `/api/admin/approvals/{id}/decide` 通过后重试。
