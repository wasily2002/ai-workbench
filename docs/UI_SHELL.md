# 界面外壳（v5.1）：统一主题 + 可收起的左侧菜单

## 一套令牌，四页共用

`web/theme.css` 是唯一的配色来源，被 `app.html`、`status.html`、`admin.html`、`login.html` 共用
（工作台自己也用同一组值）。改色只改这一个文件里的变量：

| 变量 | 值 | 用在哪 |
|---|---|---|
| `--nav-bg` | `#0b1324` | 顶栏 / 左栏 / 底栏（深空蓝黑） |
| `--nav-line` | `#1b2842` | 深色区域分隔线 |
| `--nav-ink` / `--nav-muted` | `#c3d0e8` / `#7d8dab` | 深色区正文 / 次要文字 |
| `--nav-active` / `--nav-active-ink` | `#13244a` / `#8fb4ff` | 当前菜单项 |
| `--bg` / `--card` / `--line` | `#f2f5fb` / `#fff` / `#e3e9f5` | 正文底色 / 卡片 / 描边 |
| `--primary` | `#2f6bff` | 强调色：主按钮、KPI 数字、链接 |
| `--ok` / `--warn` / `--bad` | `#10b981` / `#f59e0b` / `#ef4444` | 状态 |

设计约束：**不用渐变遮罩、不用投影**。科技感来自深色外壳与冷蓝强调的对比，以及表头小字距、
数字等宽（`tabular-nums`）这些细节。

## 左侧菜单收起（`app.html`）

- 顶栏左上 `☰` 切换：完整（196px，图标 + 文字 + 计数）↔ 窄栏（60px，只留内联 SVG 图标）
- 快捷键 `Ctrl/⌘ + B`
- 状态写 `localStorage.wb_nav_collapsed`，刷新后保持
- `≤900px` 自动隐藏左栏与切换按钮（窄屏优先保证内容区）
- 图标是内联 SVG（`stroke: currentColor`），不引外网 CDN，窄栏与完整态同一套图形

## 页面差异

| 页面 | 处理 |
|---|---|
| `app.html` | 深色顶栏 + 可收起左栏 + 深色底栏状态条 + 白色内容卡 |
| `status.html` | 顶栏转深色，KPI/卡片/表格统一，`pre` 用深色代码块 |
| `admin.html` | 顶栏转深色，表格表头淡底、按钮描边风格 |
| `login.html` | 左品牌板由渐变改为**纯深空蓝黑** + 1px 分隔线；`W` 标改纯蓝；输入聚焦只改描边不发光 |

## 验收

```powershell
# 主题文件可访问
curl.exe -s -o NUL -w "%{http_code}`n" http://127.0.0.1:8010/static/theme.css
# 四个页面都引到它
Select-String -Path web\*.html -Pattern 'theme.css'
```

截图：`docs/screenshots/workbench-nav-full.png`、`workbench-nav-mini.png`、
`page-status.png`、`page-admin.png`、`page-login.png`。
