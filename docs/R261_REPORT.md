# R261 报告：邮箱附件「直接看内容」

用户诉求原话：**「要可以直接看文件」**。截图里点 `QT-261227-001.xlsx` 之后，预览框贴出来的是一段
`{"detail":{"error":"file_gone","hint":"附件文件不在了，对这封邮件「补拉附件」再试"}}` 原始 JSON。

## 一、为什么会长成这样（两个真问题叠在一起）

1. **前端只会把二进制当文本吐**：旧 `previewAtt()` 对非图片/PDF 一律
   `fetch('/api/mail/att/{id}/inline').then(x => x.text())` 塞进 `<pre>`。
   xlsx 是 zip 二进制，当文本读是乱码；接口返回 410/JSON 时，错误体就被原样显示成「内容」。
2. **提示里说的「补拉附件」后端根本没有**：只有整封邮件级的 `POST /api/mail/msg/{msg_id}/refetch`。
   所以既看不懂、也没法自救。
3. **还有一层根因是本轮挖出来的**：库里 `mail_atts.path` 存的是**绝对路径**，R257 把数据目录从
   C 盘搬到 `D:\ai-workbench-data` 之后，8 条附件记录全部还指着
   `C:\Users\Administrator\.ai-workbench\mail_atts\...` —— 文件其实搬过去了、还好好的，
   只是路径过期，于是**每一份附件都被判成「文件不在了」**。这就是用户那张截图里唯一的那个 xlsx
   明明是 6.2 KB 真实文件却打不开的原因。

## 二、本轮改了什么

### 1. 服务端拆文件：`app/mail_att_view.py`（新建）

只读、不落副本、不改文件：

| 类型 | 产出 | 上限 |
|---|---|---|
| `xlsx/xlsm` | `kind=sheet`，`sheets[{name,rows,n_cols,truncated}]`（公式取缓存值） | 400 行 / 60 列 / 单格 400 字 |
| `docx` | `kind=doc`，`blocks[{t:'h'|'p'|'li'|'table'}]` 按文档顺序 | 30 万字符 |
| `pptx` | `kind=ppt`，`slides[{i,title,lines}]` | 同上 |
| `csv/tsv/txt/md/log/json/yml…` | `kind=text`，`{text,truncated}` | 同上 |
| 图片 / PDF | `kind=raw`，`raw_kind=image|pdf`，前端仍走 inline 让浏览器自己画 | — |
| `.xls`（老格式） | `kind=old_excel` + 人话提示（venv 里没有 xlrd） | — |

`refetch(att_id)`：按 `mail_atts.msg_id` 调 `app.mail_api.mail_refetch(msg_id)` 回 IMAP 重取原始报文，
再按 `msg_id + filename` 查回新记录（`INSERT OR REPLACE` 会让 id 变，所以返回新 `att_id` 给前端再预览一次）。

### 2. 路径拆迁自愈：`app/mail_client.py`

```python
def _rebased(p, msg_id):        # 文件还在、只是前缀过期 → 按 <工作目录>/mail_atts/<msg_id>/<文件名> 找回来
def att_path(att_id):           # 找到就顺手把库里的 path 改对（自愈，不用等运维）
def repair_att_paths() -> int:  # 幂等批量校正，启动时跑一次
```

`app/main.py` 的 lifespan 里加了一次 `repair_att_paths()`，真校正了东西会打一条 warning。
**实测这次校正了 8 条 —— 库里 8 份附件全部从「丢失」变回「可看」**（`scripts/probe_r261_view.py` 输出
8/8 `ok:true`，含用户截图里那两份 `QT-261227-001.xlsx`）。

### 3. 两个新接口：`app/mail_client_api.py`

- `GET /api/mail/att/{id}/view` → 上面那套结构化内容（404 只在记录不存在时给）
- `POST /api/mail/att/{id}/refetch` → 真去 IMAP 重拉，返回新 `att_id`

### 4. 前端：`hud/mail.js` + `hud/mail.html`

- `previewAtt()` 整体重写：先取 `/view`，按 `kind` 渲染
  **工作表（多标签 + sticky 表头 + 数字右对齐）/ Word 段落 / PPT 分页 / 纯文本 / 图片 / PDF iframe**。
- **表头不再瞎猜**：`sheetHead()` 按「首行实填格子 ≥ 一半列数且不是纯数字」判表头。报价单那种
  「第一行是合并大标题」的表不再把标题当表头，`<table class="vtbl nohead">` 整张当正文渲染。
- **错误必须是人话**：`pviewErr()` 给卡片（标题 + 说明 + 三个按钮），`bindPrevActions()` 接
  「补拉附件」（成功→用新 id 自动重开预览）/「下载」/「存到文件…」；FastAPI 的 `{"detail":{…}}`
  先摊平再读，绝不再把 JSON 贴进预览框。
- **入口文案与判定修对**：`PREVIEWABLE` 原来只认图片/PDF/纯文本，xlsx/docx/pptx 既没有「直接看」
  按钮、文件名 tooltip 还写着「不能预览」——用户只能去点文件名，正好撞进那段 JSON。
  现在 office 类型都算可看，按钮统一叫 **「直接看」**，附件区提示改成「点名字直接看内容，不用下载」。
- `hud/mail.html`：预览弹层放宽到 `min(94vw,1120px)`，`.pbody` 改 `display:block`（另留 `.center` 给图片居中），
  新增 `.vwrap/.vshtabs/table.vtbl/.vnote/.vdoc/.vppt/.verr` 样式。

## 三、取证（`docs/screenshots/`）

| 图 | 说明 |
|---|---|
| `r261-b-sheet.png` | 点 `QT-261227-001.xlsx` → 报价单整张以表格呈现（22 行、无表头误判、金额列右对齐），预览框里**没有任何 JSON** |
| `r261-d-gone.png` | 文件确实丢掉时的卡片：「这个附件的文件不在了」+ 补拉附件/下载/存到文件 + 一句解释 |
| `r261-e-image.png` | 图片附件 inline 显示（`r177c-logo.png`） |
| `r261-a-mail-list.png` | 邮箱页基线（列表/阅读窗格/右侧会话） |

自测断言：`pBody` 里 `hasJson=False`、表格 `rows=22 / head=0 / cls=vtbl nohead`、图片 `img=True`。

## 四、测试

- 新增 `tests/test_r261_att_view.py`（5 passed）：csv→表格、图片→raw、**过期路径自愈并回写库**、
  真丢了给 `file_gone` + 含「补拉附件」的 hint、`repair_att_paths` 幂等。
- 回归：`pytest -q -k "mail or chain"` → **89 passed / 954 deselected**。

## 五、还没做的（如实记）

- `.xls`（97-2003 老格式）venv 里没有 `xlrd`，目前只会提示「老格式，下载后用 Excel 打开」。
  真要支持得补依赖，本轮没动。
- 副驾页 `hud/copilot.html` 仍留着 R51 那份独立 Markdown 渲染器（与 `hud/md.js` 重复），
  助手消息仍是「头像 + 边框卡片」——**等用户点头**再统一。
- 合规面板 8/9 仍缺 `filing_no / filing_date`（要先去属地网信办拿到号再回填上链）。
- `hud/index.html`（驾驶舱 2D）、`hud/micro.html`、`hud/entity.html` 三个已撤下页面是否物理删除仍未决。
