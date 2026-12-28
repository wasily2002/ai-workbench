# 文件查看器（P7-1）：点开文件就能看，缺插件由 AI 判断并自动安装

## 为什么做成插件

工作台里"能不能看某种格式"不该写死在前端。同一份文件在不同节点上可用的渲染能力不一样
（有的节点装了 Office 渲染器，有的没有），而本系统的定位是**多节点各自独立、按同一套接口互联**，
所以把"能看什么"表达成插件的能力声明：

```
plugins.manifest.viewer = {
  mode:  "text" | "image" | "sheet" | "office" | "embed" | "media",
  mimes: ["text/*", "application/json", ...],
  exts:  [".md", ".json", ...]
}
```

前端只认 `mode`（六种渲染器，`app/viewer_client.js` 里的 `window.WBViewer`），
后端负责"这个文件该用哪个插件、装了没、要不要装"。插件市场里新增一个查看器 →
工作台点开文件即可用，前端不用改一行。

## 六个内置查看器

| 插件 | mode | 覆盖 |
|---|---|---|
| `view.pdf` | embed | PDF（浏览器内嵌，可翻页/缩放/选字） |
| `view.image` | image | png / jpg / gif / webp / bmp / svg / avif |
| `view.text` | text | txt / md / json / yaml / 代码 / csv·tsv（带行号） |
| `view.sheet` | sheet | csv / tsv / xls / xlsx（解析成表格，前 200 行） |
| `view.office` | office | docx / doc / pptx / ppt（抽正文只读预览） |
| `view.media` | media | mp3 / wav / m4a / mp4 / webm / ogg / mov |

清单里 `type=view`，`entry=app/viewer.py`，`client_entry=app/viewer_client.js`，
权限只要 `ui:mount`（不申请文件系统、不申请网络）。

## 协商规则（`app/viewer.py::pick_viewer`）

1. MIME 精确匹配 → 置信度 0.98；
2. MIME 通配族（`image/*`、`text/*`、`audio/*`、`video/*`）→ 0.90；
3. MIME 为空或 `application/octet-stream` 时**以扩展名为准** → 0.85 / 0.80；
4. 无扩展名且 ≤512KB → 兜底 `view.text`，置信度 0.45；
5. 都不命中 → 返回 `None`，前端明确说"该格式暂无可用的查看插件"，**不伪造能看的假象**。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/files/{id}/raw` | 原始字节（`inline`），带 `X-Content-SHA256` 与 RFC5987 中文文件名；`?download=1` 转 `attachment` |
| GET | `/api/files/{id}/text` | 已抽取正文（chunks 拼接，`limit` 默认 200000） |
| GET | `/api/files/{id}/view-plan` | 只协商不落地：`viewer/installed/enabled/needs_install/alternatives` |
| POST | `/api/files/{id}/view?auto_install=true` | 缺插件就装 + 授 `ui:mount` + 启用，返回可渲染描述 |
| GET | `/plugin-assets/viewer_client.js` | 客户端渲染器（清单 `client_entry` 指向它） |

四个文件接口都按租户校验：**别人的文件一律 404**，不泄露"存在但不是你的"。

## 安装留痕

自动安装不是静默行为，两处落库：

- `plugin_installs`（租户 × 插件，`enabled=1`）；
- `viewer_installs(tenant_id, plugin_id, file_id, reason, auto=1)` —— 为什么装、因为点开了哪个文件；
- `ai_organize_runs(mode='viewer_install')` —— 与 AI 整理共用可回溯历史。

前端在安装发生时给一条 toast：`AI 判断需要「表格查看器」，已自动安装并启用`。

## 前端交互

- 文件表的标题和「打开」按钮都调 `openFile(id)`；
- 先渲染"AI 正在判断查看方式…"，拿到计划后按 `mode` 挂载；
- 查看器头部：文件名 + 插件名·置信度 + 下载 + 关闭（关闭只卸载面板，不动数据）；
- 失败时给"直接下载原文件"兜底。

## 验收命令

```powershell
# 需要哪个查看器（不落地）
curl.exe -s "http://127.0.0.1:8010/api/files/11/view-plan" -H "X-Tenant-Id: t_d2336071"
# 点开（缺就自动装）
curl.exe -s -X POST "http://127.0.0.1:8010/api/files/11/view" -H "X-Tenant-Id: t_d2336071"
# 原文直链（比对 sha）
curl.exe -s -D - -o NUL "http://127.0.0.1:8010/api/files/11/raw" -H "X-Tenant-Id: t_d2336071"
```

实测（demo 租户）：

- `客户台账.csv` → `view.sheet`，`MIME 精确匹配 application/vnd.ms-excel`，
  `actions: ["installed","enabled"]`，页面渲染出 3 行表格；
- `驾驶舱面板截图.png` → `view.image`，`/raw` 返回 200 `image/png`，131749 字节与库里 size 一致。

## 已知边界

- ~~xls/xlsx 走 `view.sheet` 但当前只解析 CSV/TSV 文本，二进制 Excel 会退化为"请下载"~~
  **R200 已补**：`GET /api/files/{id}/sheet` 用 openpyxl 按字节流解析 `.xlsx/.xlsm`（多工作表、单表 200 行上限、
  总单元格 20000 上限），前端先要解析结果、拿不到才退回文本解析。**仍未支持 `.xls`**（老二进制，本机无 `xlrd`），
  这类文件明确回 `xls_unsupported` + 下载兜底，不画假表格。
- docx/pptx 靠后端抽取正文（不保证版式），二进制 doc/ppt 同理退化；
- 图片 OCR 依赖本机 `tesseract`+`chi_sim`；未安装时**图片照常入库与预览**，只是检索不到图内文字
  （`app/parsers.py` 已把 OCR 异常吞成空串，不再让整次上传报失败）。
- R200 起，上传与预览的租户口径统一走 `app/tenant_ctx.py::tenant_of()`（显式 `X-Tenant-Id` > Bearer > default），
  修掉了「页面里传进来的文件、点开却是 404」。

## 对话入口（R200）

副驾里说「打开客户报价单.xlsx 看看」→ `view.open` 技能：找文件 → `pick_viewer` 协商 → 回
「用哪个查看器、装没装、置信度、为什么」并给可点开的文件引用。真正的「装插件」仍发生在文件页点开的那一刻
（`POST /api/files/{id}/view?auto_install=true`），对话里不静默装。
