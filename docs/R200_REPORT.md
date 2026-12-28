# R200 报告：P7 收口（表格真解析 + 对话入口 + 租户口径）

日期：2026-12-28 ｜ 分支 main ｜ 前置：`aa1512f`（R199）

本轮回答两个问题：
1. **「继续完善是不是至少要做到 p7」** → 是。核查结论写进 `docs/ROADMAP_P0_P7.md`：P1–P7 都有实现 + 文档 + 可复跑验收，P7 = 主线收口。
2. 顺着核查发现的 **P7 两处断链** 补掉，并修掉一个会让用户「传完文件打不开」的租户口径 bug。

---

## 一、P7-1：`.xlsx` / `.xlsm` 表格预览以前是假的

**症状**：`view.sheet` 的渲染函数直接把 `/api/files/{id}/raw` 当文本读，二进制 xlsx 出来是乱码；文档里也只敢写「二进制 Excel 会退化为请下载」。

**根因（两层）**：
- 前端没有「解析表格」的能力，也没有对应的后端接口；
- blob 落盘是 `sha256` 文件名（无扩展名），openpyxl 靠文件名判格式，直接 `load_workbook(path)` 会抛
  `InvalidFileException: openpyxl does not support  file format`（自检第一版就报这个）。

**改法**：
- 新接口 `GET /api/files/{id}/sheet?sheet=&limit=`：`.xlsx/.xlsm` 用 openpyxl **读字节流**、`read_only=True`
  （不整本载入内存），按 sheet 返回二维数组，单表 ≤200 行、总单元格 ≤20000，超了标 `truncated`；
  `.csv/.tsv` 走文本；`.xls` 明确回 `xls_unsupported` 并说明「另存 xlsx 或下载」；非表格回 `not_spreadsheet`。
- `viewer_client.js::sheet` 改成「先要解析结果 → 多工作表分块渲染（表名 + 行数/列数）→ 拿不到才退回文本解析」，
  并把「读不出来就说读不出来」写进 UI（`.xls` 直接给下载按钮，不画假表格）。
- `web/app.html` 补 `.vw-sheet-title / .vw-sheet-scroll / .vw-fail` 样式（表头 sticky、横向滚动、失败态）。

实测：`客户报价单.xlsx`（2 个工作表、6 行）→ `view.sheet`，`sheet_count=2`，解析 **4 ms**，
页面渲染出「客户报价 4 行·5 列 / 台账 2 行·2 列」，单元格值与 Excel 一致，无乱码。

## 二、P7-2 / P7-1：把能力接进对话（以前只有文件页上的按钮）

新增三个技能（`app/ai_copilot.py`）：

| 技能 | 副作用 | 做什么 |
|---|---|---|
| `view.open` | 否 | 按文件名/编号找文件 → `pick_viewer` 协商 → 回「用哪个查看器、装了没、置信度、为什么」，带可点开的文件引用 |
| `org.scan` | 否 | `ai_organize.analyze` 只读出建议，正文直接列出前 4 条（类型 + 文件 + 置信度 + 原因），不靠折叠卡片 |
| `org.apply` | **是** | 只执行置信度 ≥0.6 的建议，先过确认条；软删走回收站、标签可移除，回执写清「动了 N 处、哪几类」 |

路由规则三条（放在 `file.read` 之前，避免源码文件被抢走）：
`(打开|看看|预览) + 表格/文档扩展名` → `view.open`；`整理…文件/资料` → `org.scan`；
`(执行|确认|按建议)整理` → `org.apply`。
中文没有空格，「打开报价单.xlsx」会把动词一起捕进文件名 → 捕获后再剥一层动作前缀（自检抓出）。

实测：`帮我整理一下文件` → 59 ms 回「扫了 5 个文件，7 条建议：重复内容 1、游离文件 2、标题不规范 2、无标签 2」
并列出明细；`执行整理` → 先出「要写库：org.apply / 确认执行」→ 点确认 → 65 ms 回「动了 7 处…删的都在回收站」。

## 三、顺手修：上传与预览的租户口径不一致（真 bug）

**症状**：页面里上传成功，点开预览报 `打开失败：file_not_found`（界面自检第一次就是这么挂的）。

**根因**：写和读用了两套口径 ——
- `files_api.upload` 只认 `X-Tenant-Id` 头，没有就落 `default`；
- `viewer_api` 的 `_tenant()` 会**先按 Bearer 解析用户租户**，再退化 `default`。
  同一请求里前端只带 Bearer（`wb_tenant` 不常设）→ 文件在 default，预览按用户租户查 → 404。

**改法**：新建 `app/tenant_ctx.py::tenant_of(request, header)`（显式头 > Bearer > default），
`upload_files` 与 `viewer_api._tenant` 都走它。上传、列表、预览、整理从此同一口径。

## 四、自检

`scripts/r200_be.py`（临时 workspace，绝不碰真实 `metadata.db`）：**28 项全过**
- 解析：xlsx 多表/表头/数值/不乱码、csv 带引号逗号、`.xls` 明确拒绝、png 非表格拒绝；
- 接口：`/sheet` 200 + `sheet_count=2` + `ms`、`view-plan` 落 `view.sheet`、跨租户 404；
- 技能：三个都注册、`org.apply` 是 `side_effect`、`view.open` 说清查看器并带引用、`org.scan` 出结论；
- 路由：打开 xlsx → `view.open`（且文件名已剥动词）、整理 → `org.scan`、执行整理 → `org.apply`、
  打开 `app/main.py` 仍走 `file.read`；
- 真执行：`org.apply` 改库并写 `ai_organize_runs`（runs +1）。

`scripts/r200_ui.py`（服务带 `WORKBENCH_WORKSPACE=D:\wbshots\r200uiws`）：**11 项全过**
- 真上传 xlsx → 点开 → `vw-sheet` 渲染、真实单元格可见、两个工作表都在、无 `PK` 乱码；
- 副驾「帮我整理一下文件」→ 建议正文带条数；「执行整理」→ 先出确认条 → 点确认 → 回执。

截图：`docs/screenshots/r200-a-xlsx-preview.png`、`r200-b-copilot-scan.png`、`r200-c-confirm.png`、`r200-d-applied.png`。

## 五、踩坑

1. **openpyxl 按文件名判格式**：blob 是 sha 名 → 必须 `io.BytesIO(open(path,'rb').read())`，
   自检第一版 3 项 FAIL 全是因为这个。
2. **`/web/app.html` 是 404**：静态目录挂在 `/static`，裸路径是 `/app.html`；`wb_shot.api()` 的 BASE 还是老的 8010，
   自检里必须自己用 urllib 打 8013。
3. **app.html 首屏是登录墙**：临时库没有账号 → 先 `/api/auth/register` + `/login`，把 token 写进 localStorage
   再**重载一次**，否则首屏仍是登录页。
4. **文件区不是默认视图**：概览页不渲染 `#file-input`，得先点 `#nav a[data-view="files"]`。
5. **副驾的卡片是折叠的**：`list`/`kv` 卡只在点开工具行后可见，截图里几乎是个空方块（自检只看「卡片出现」会假过）。
   修法是把要紧信息写进正文，卡片只做补充。
6. **截图只截视口**：确认条在输入框下方，不 `scroll_into_view_if_needed()` 拍出来是空白。

## 六、还没做（边界，与 `ROADMAP_P0_P7.md` 同一口径）

- `.xls` 不解析（本机无 `xlrd`，不打算为老格式引依赖）；
- docx/pptx 仍是抽正文、不还原版式；
- 图片内文字检索依赖 `tesseract + chi_sim`；
- 整理只有 sha256 近重，没有语义去重；
- `view.open / org.scan / org.apply` 固定 `default` 租户（单机单人前提，多租户要注入租户上下文）。

## 七、文件清单

- 新增：`app/tenant_ctx.py`、`scripts/r200_be.py`、`scripts/r200_ui.py`、`docs/R200_REPORT.md`、`docs/ROADMAP_P0_P7.md`、
  `docs/screenshots/r200-a-xlsx-preview.png`、`r200-b-copilot-scan.png`、`r200-c-confirm.png`、`r200-d-applied.png`
- 修改：`app/viewer_api.py`（`/sheet` 接口 + `_tenant` 改走 `tenant_ctx`）、`app/viewer_client.js`（sheet 渲染）、
  `web/app.html`（sheet 样式）、`app/files_api.py`（上传租户解析）、`app/ai_copilot.py`（三个技能 + 三条路由）、
  `docs/FILE_VIEWER.md`、`docs/AI_ORGANIZE.md`（边界与对话入口更新）
