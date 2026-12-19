# P5 验收回执：开源社区

> 依据《AI Workbench v5.0 实施单》P5。日期：2026-12-19

## 1. 交付物

| # | 文件 | 状态 |
|---|---|---|
| 1 | `CONTRIBUTING.md` | ✅ 插件提交流程、硬性约束、代码风格、提交信息规范 |
| 2 | `.github/PULL_REQUEST_TEMPLATE.md` | ✅ 插件 PR 必填字段表 + 自检清单 + 验收步骤 |
| 3 | `docs/PLUGIN_SPEC.md` | ✅ 已含 manifest 字段、4 类型、9 权限、生命周期、沙箱、版本兼容（§1–§9） |
| 4 | `docs/VERIFIED_PLUGINS.md` | ✅ 已验证清单与收录标准 |
| 5 | `workbench-plugin-template/` | ✅ 脚手架 + README + `validate.yml` |
| 6 | CI | ✅ `compileall` → `check_migrations` → `wb-plugin validate` → `pytest` → 路由冒烟 |
| 7 | `LICENSE`（Apache-2.0）+ `LICENSE-PROPRIETARY.md`（商业模块） | ✅ 方案 B 已落地，见 `docs/LICENSE_DECISION.md` |
| 8 | 版本兼容策略 | ✅ 见 `PLUGIN_SPEC.md` §9 与本文 §3 |

## 2. 社区闭环

```
作者：模板 → validate → pack → sign → PR（模板必填 sha256/signature/public_key）
CI：  compileall / migrations / wb-plugin validate / pytest / 路由冒烟
维护：合入 → 更新 docs/VERIFIED_PLUGINS.md + registry.json
用户：/hud/market.html → 加载 registry → 安装 → 授权 → 启用
```

## 3. 版本兼容策略

- `min_wb_version`：低于当前版本（`0.5.0`）拒绝启用；
- manifest `plugin_id` 命名空间固定 `type.name`；旧 id 保留 alias（`sim_clock` → `sim.clock`）；
- 权限只增不改语义；新增权限必须仍属 9 项枚举之一；
- 事件类型新增不改变已有 payload 字段；破坏性变更需 `version` 主版本 +1；
- 迁移只增不改：已应用 SQL 不修改，修表走新迁移。

## 4. 许可（已确认方案 B）

- 核心：Apache License 2.0（根 `LICENSE`）；
- 商业模块：`app/payments*.py`、`invoices_api.py`、`orders_api.py`、`refund.py`、`settlement.py`、`quota.py`、`cross_border.py` 保留专有（`LICENSE-PROPRIETARY.md`），文件首行已加标注；
- 插件作者自选许可，模板默认 Apache-2.0；
- 贡献默认 Apache-2.0 授权，商业模块目录不接受外部 PR。
