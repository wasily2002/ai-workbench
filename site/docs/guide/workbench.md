# 工作台（Web UI）

入口：`/static/app.html`（需要登录会话，或用 `?token=<LAN token>` / `?bearer=<会话 token>` 打开）。

## 九个视图

| 视图 | 地址片段 | 能力 |
| --- | --- | --- |
| 首页 | `#home` | 文件/分块/世界/提问用量/迁移版本 KPI、最近文件、后台任务、快捷入口 |
| 文件 | `#files` | 拖拽多文件上传、按服务器路径导入、扫描目录（试运行）、标签、删除、回收站与恢复 |
| 搜索 / AI | `#search` | FTS 全文检索（命中分块 + 文件标题）、RAG 提问（显示耗时与参考来源） |
| 收件箱 | `#inbox` | 手动抓取（URL / 标题 / 正文）、列表、删除；浏览器扩展抓取也落这里 |
| 世界 | `#worlds` | 列表、创建、星标、发布、Fork、加入、详情（成员 + 事件链） |
| 工单 | `#tickets` | SLA 汇总（open / breached / warning / escalated / 按优先级）、新建、查看、回复、关闭 |
| 合规 | `#compliance` | 看板 KPI、按订单构建证据包、双哈希校验（失败累加 `wb_pack_failure_total`） |
| 用量 / 计费 | `#billing` | 四项配额进度条、套餐切换、绑卡（mock）、当前订阅 |
| 设置 | `#settings` | 账号与角色、Token / 租户保存、租户列表与切换、标签管理、相关入口 |

## 上传接口

```http
POST /api/files/upload
Content-Type: multipart/form-data
files=@报告.pdf  （字段名固定为 files，可多份；单文件 ≤ 50MB）
```

返回：

```json
{"uploaded": 1, "results": [{"ok": true, "file_id": 2, "chunks": 4,
  "sha": "…", "name": "报告.pdf", "size": 10240}]}
```

实现要点：写入临时子目录并以**原始文件名**落盘（保证入库标题正确），导入后立刻删除临时文件；单个文件失败不影响其余文件。

## 鉴权头

- 会话：`Authorization: Bearer <session token>`
- 局域网：`X-LAN-Token: <WORKBENCH_API_TOKEN>`（注意不是 `X-Workbench-Token`）
- 租户：`X-Tenant-Id: t_xxxxxxxx`

## 一键登录链接

`/static/app.html?bearer=<token>`：页面会把 token 写入 localStorage 并从地址栏抹掉，适合局域网发给同事。
