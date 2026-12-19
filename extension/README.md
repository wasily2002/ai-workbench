# AI Workbench Capture（浏览器插件）

把网页或选中文本 capture 到本地 AI Workbench 的 `/api/inbox/capture`。

## 安装（Chrome / Edge，加载已解压）

1. 打开 `chrome://extensions`（Edge 为 `edge://extensions`），开启右上角「开发者模式」。
2. 点「加载已解压的扩展程序」，选择本目录 `extension/`。
3. 点插件图标 →「设置」，填：
   - 工作台地址：`http://127.0.0.1:8000`（局域网用实际 IP）
   - Token：服务端 `WORKBENCH_API_TOKEN`，开发模式留空
   - Tenant ID：可留空（用账户默认租户），多租户时填 `t_xxxxxxxx`

## 用法

- 页面右键 →「Capture 到 AI Workbench」：抓整页正文（前 20000 字）。
- 选中文字后右键 →「Capture 选中文本到 AI Workbench」。
- 点图标 →「Capture 当前页」，下方列出最近 10 条 capture。

每次 capture 都带新的 `client_capture_id`（`crypto.randomUUID()`），
所以同一页重复 capture 是不同记录，不会被去重掉。

## 验证

```powershell
curl http://127.0.0.1:8000/api/inbox/list
```

应能看到刚抓的条目（`url` / `title` / `client_capture_id`）。

## 权限说明

| 权限 | 用途 |
|---|---|
| `contextMenus` | 右键菜单 |
| `storage` | 存 endpoint / token / tenant |
| `activeTab` + `scripting` | 读取当前页正文 |
| `host_permissions: <all_urls>` | 允许在你打开的任意页面使用右键 capture；插件只向你配置的地址发请求 |

`icons/` 由 `scripts/gen_icons.py` 生成（蓝底白字 W）。
