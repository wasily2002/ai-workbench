# AI 文件整理（P7-2）：先给建议，勾选后才动你的资料

## 设计原则

整理会改用户的文件（改标题、打标签、软删重复件），所以三条硬约束：

1. **建议与执行分离**：`analyze` 只读，不改任何数据；`apply` 只执行用户勾选的那几条。
2. **每条建议必须能解释**：都带 `reason`（为什么）与 `confidence`（0–1 置信度），
   前端逐条展示，用户能判断 AI 说得对不对。
3. **动作可逆**：软删走 `deleted_at`（回收站可恢复）、标签可移除、标题/MIME 可改回。
   重复件被删时打 `dup_of:<id>` 标签，随时能查出"它和谁是同一份"。

判定不依赖外部大模型，是可解释的规则引擎 —— 结果稳定、可复现、不把用户资料上传到任何地方。

## 六类问题

| 类型 | 触发条件 | 动作 | 置信度 |
|---|---|---|---|
| `duplicate_content` | 多个活跃文件共享同一 `blob_sha256` | 保留 id 最大（最新）的，其余软删 + 打 `dup_of:<id>` | 0.99 |
| `orphan` | 文件不属于任何世界 | 归档进租户默认图书馆（`world_file_refs` + 账本事件） | 0.90 |
| `untidy_title` | 标题含「副本 / 最终 / 新建 / 未命名 / (1) / 多余空格」 | 规范化标题 | 0.80 |
| `missing_mime` | `mime` 为空或 `application/octet-stream` | 按扩展名补 IANA 类型 | 0.85 |
| `untagged` | 无标签，且标题/首块正文能推断类别 | 打 1–2 个标签 | 0.70 |
| `stale_draft` | 创建超过 90 天且不在任何世界 | 打「待归档」 | 0.60 |

标签推断关键词（中文业务语境，宁少勿滥）：合规 / 报价 / 会议纪要 / 技术文档 / 合同 / 台账 / 设计。

> Windows 上 `mimetypes` 会把 `.csv` 猜成 `application/vnd.ms-excel`（注册表来源），
> 所以 `_MIME_BY_EXT` 对 csv/tsv/md/json/yaml/txt/log 钉死成 IANA 类型，
> 保证同一份文件在不同机器上拿到同一个 MIME，查看器协商结果也一致。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/ai/organize/analyze` | `{limit}` → `{scanned, issues[], counts}`，每个 issue 带 `id/kind/severity/file_ids/titles/reason/confidence/action` |
| POST | `/api/ai/organize/apply` | `{decisions:[{action}], dry_run}` → `{requested, applied, results[]}` |
| GET | `/api/ai/organize/runs` | 历史（含 `mode=viewer_install` 自动装查看器的记录），按租户隔离 |

`action.type` 五种：`dedupe` / `add_to_world` / `rename` / `fix_mime` / `tag`。
未知类型返回 `{ok:false, error:"unknown_action"}`，不会静默跳过。

## 执行留痕

每次 `apply` 写一条 `ai_organize_runs(tenant_id, mode='apply', dry_run, issues, applied, summary_json)`；
`add_to_world` 同时往世界账本写 `ai_organize` 事件（`actor="ai"`），与人工动作在同一条链上可审计。

## 前端

文件页右上「AI 整理」→ 面板列出建议（类型徽标 + 置信度 + 原因 + 涉及文件），
默认全选，可逐条取消 → 「执行选中」→ 二次确认 → 重渲染文件表 + toast 汇总。

## 对话入口（R200）

副驾里也能干这两件事：

- 「帮我整理一下文件」→ `org.scan`：`analyze` 只读出建议，**正文直接列出前 4 条**
  （类型 · 文件 · 置信度 —— 原因），不被折叠卡片挡住；
- 「执行整理」→ `org.apply`：`side_effect=True`，先弹「要写库：org.apply / 确认执行」，
  只执行置信度 ≥0.6 的建议，回执说清「动了 N 处、哪几类」，并照旧写 `ai_organize_runs`。

技能内固定 `default` 租户（单机单人前提）；多租户节点要另行注入租户上下文。

## 验收命令

```powershell
# 只出建议
curl.exe -s -X POST "http://127.0.0.1:8010/api/ai/organize/analyze" -H "Content-Type: application/json" -H "X-Tenant-Id: t_d2336071" -d "{\"limit\":400}"
# 预演（不改库）
curl.exe -s -X POST "http://127.0.0.1:8010/api/ai/organize/apply" -H "Content-Type: application/json" -H "X-Tenant-Id: t_d2336071" -d "{\"decisions\":[],\"dry_run\":true}"
```

实测（demo 租户，11 个文件）：报出 `duplicate_content` 1（3 份同 sha `5db9fddc…`，保留 #14）、
`untidy_title` 1（「登录页面截图 副本.png」→「登录页面截图.png」）、`untagged` 6。
执行后核对库：两份重复件 `deleted_at` 非空且带 `dup_of:14`，`file_tags` 多出
合规/台账/技术文档/会议纪要/报价，`ai_organize_runs` 记 `apply / applied=8`。

## 测试

`tests/test_organize.py`：建议必须带 reason/confidence、dry_run 不改库、
执行后重复件软删且标题规范化、`runs` 有记录、mime 修复后 `view-plan` 落到 `view.sheet`、跨租户看不到彼此。
