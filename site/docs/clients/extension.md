# 浏览器扩展（MV3）

## 安装

1. Edge / Chrome 打开 `edge://extensions`（或 `chrome://extensions`），开启「开发人员模式」。
2. 「加载解压缩的扩展」→ 选 `D:\wasily-work\ai-workbench\extension`。
3. 点扩展图标 → 「设置」填服务地址（如 `http://127.0.0.1:8000`）、token、租户（可空）。

## 能做什么

- 工具栏点一下：抓当前页正文 → `POST /api/inbox/capture`，带 `client_capture_id`（`crypto.randomUUID()`）幂等。
- 右键菜单：`抓取整页` / `抓取选中文本`。
- 徽标反馈：成功显示 `✓`，失败显示 `!`（悬停看原因）。
- 弹窗里可看最近 10 条抓取。

## 请求头

```text
X-LAN-Token: <token>
X-Tenant-Id: <tenant 或空>
Content-Type: application/json
```

## 权限

| 权限 | 用途 |
| --- | --- |
| `contextMenus` | 右键抓取 |
| `storage` | 保存 endpoint / token / tenant |
| `activeTab`、`scripting` | 读取当前页正文 |
| `host_permissions: <all_urls>` | 任意站点抓取 |

## 手工验证

```bash
curl -X POST http://127.0.0.1:8000/api/inbox/capture \
  -H "Content-Type: application/json" \
  -H "X-LAN-Token: <token>" \
  -d '{"url":"https://example.com","title":"t","content_md":"x","client_capture_id":"test-1"}'
```

重复执行同一 `client_capture_id` 不会产生第二条记录。
