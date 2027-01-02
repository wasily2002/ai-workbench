# R250 · 邮件页对齐 Foxmail（日常可用级）

> 一句话：把「邮件」页从"能看能发"补到 Foxmail 日常够用——富文本 + 签名、收件人补全、排序分页、右键、快捷键、阅读窗格切换、附件预览与存到文件、邮件头详情、垃圾箱还原/清空、打印。

## 一、用户的诉求

> 「这里边收件箱里边的功能要完善，我记得之前和你说过要做的和foxmail一样，现在还没有完成。」

用户贴的截图是旧版浅色 `web/` 壳（左栏「首页/文件/收件箱/工单/合规…」），但那套壳不是当前工作台。
**整改对象锁定为 `hud/mail.html`（工作台「邮件」页）**，不新建「收件箱」页——`hud/inbox.html` 是"网页收藏"，页内已明写"不是邮件"。

## 二、做了什么

### 前端（`hud/mail.html` 整页重写 + `hud/mail.js` 整页重写 ≈ 1100 行）

| 能力 | 实现要点 |
| --- | --- |
| 富文本写信 | 正文 `contenteditable` + 工具栏（粗/斜/下划线、有序无序列表、引用、链接、字号、清格式），发送仍走 `POST /api/mail/send_rich`（`html` 字段） |
| 多份签名 | 签名弹层增删改 + 设默认；**新写信**自动插默认签名，回复/转发不插（避免污染引用）；重复插入先删旧 `[data-sig]` 节点 |
| 收件人补全 | 输入即查 `/api/mail/suggest`，通讯录优先、历史来往次之，下拉带"联系人/历史"标记 |
| 排序 | 时间（新→旧）/ 未读优先 / 主题 / 发件人 / 大小，升序可切 |
| 分页 | 60 封一页，底部「还有 N 封 · 加载更多」，不再一次拉 200 |
| 右键菜单 | 打开、回复、全部回复、转发、标未读、加/取消星标、复制地址、存进通讯录、删除 |
| 快捷键 | `j/k` 上下封、`r` 回复、`a` 全部回复、`f` 转发、`s` 星标、`u` 标未读、`Delete` 删除、`Ctrl+N` 写信、`Ctrl+Enter` 发送、`F5` 刷新 |
| 阅读窗格 | 「在右侧 ↔ 在下方」切换，记 `localStorage.wb_mail_pane` |
| 附件 | 就地预览（图片/PDF/文本，走 `/inline` 不带 attachment disposition）+「存到文件」落 R249 授权根 + 下载 |
| 邮件头 | 12 行详情：发件人/收件人/主题/时间/Message-ID/会话 ID/服务器 UID/所在账号/本地文件夹/大小/入库时间/带入回收站 |
| 垃圾箱 | 列表行内「还原 / 彻底删除」、左栏「清空」、读信区同名按钮 |
| 打印 | 隐藏 iframe `contentWindow.print()`，**不弹新浏览器窗口**（守"一切在工作台内"） |
| 换文件夹 | 清空右侧阅读区改显提示，不再残留上一封（截图里发现的问题） |

### 后端

- 新建 `app/mail_client.py`：签名 CRUD（删默认自动把最新一份顶为默认）、收件人补全、联系人落库、附件路径与「存到文件」（复用 `files_manage._dedupe` + `fs_edit._record(action="mail_att_save")` 留痕）、邮件头、垃圾箱还原/清空（200 一批 `purge`）。
- 新建 `app/mail_client_api.py`：10 条路由。
- 迁移 `122_mail_signatures.sql`：`mail_signatures(id,name,html,is_default,created_at)`。
- 改 `app/mail_workbench.py`：`box()` 增 `sort/asc`，返回 `has_more`；`order_m/order_q` 分开构造——FTS 分支带 `m.` 别名、非 FTS 分支 `SELECT *` 不能带别名（否则 `no such column`）。
- 改 `app/mail_workbench_api.py`：`send_rich` 与 `drafts/{did}/send` 的 INSERT 增 `body_html`（之前发出去的信在"已发送"里看不到富文本）。

分工守恒：`mail_api.py` 只和服务器说话，`mail_workbench.py` 只做本地库，`mail_client.py` 放两层兜不住的客户端小件。

## 三、取证

- `scripts/r250_check.py`：**28 passed / 0 failed**（分页不重复、未读优先、发件人升序、签名 CRUD 与默认补位、补全含 contact+history、坏地址 400 `bad_email`、重复存联系人 `existed`、inline 返回 `image/*`、存到文件落盘且重名加 `(2)`、越权 `bad_dest`、头详情含 Message-ID、垃圾箱 trash→restore→re-trash 往返、草稿带 html）。
- `tests/test_r250_mail.py`：**7 passed**（纯本地库逻辑，不碰网络）。
- `tests/test_mail_workbench.py`：**10 passed**（旧回归未破）。
- 截图 `docs/screenshots/r250-{a-inbox,b-compose,c-ctx,d-preview,e-signature,f-headers,g-trash,h-pane-bottom}.png`。

## 四、这轮修掉的坑

1. `box()` 排序 ORDER BY 一开始带 `m.` 别名，非 FTS 分支会 `no such column`。
2. `send_rich` 只落 `body_text` → 已发送里富文本丢失。
3. `mail_client.headers()` 在账号被删后 `acc["label"]` 直接 `TypeError`（单测暴露，已改成 `(账号已删)`）。
4. 自检脚本三处误判：FastAPI 400 体是 `{"detail":{...}}` 要取 `detail.error`；`POST /msg/{id}/trash` 被当 GET 调；垃圾箱可能被上一轮跑空。
5. 截图里发现"换文件夹右侧还留着上一封" → 加 `RESET_READ` 重置。

## 五、没做（老实说）

- Foxmail 的「规则可视化编辑」只到现有程度（表单式，没有拖拽条件树）。
- 全文索引仍走现有 FTS 方案，没有做本地倒排加速大信箱（万封级）。
- 附件预览不含 Office 文档（docx/xlsx 需转 PDF，未接转换器）。
- 用户口径里"和 foxmail 一样"未包含 RSS、日历、通讯簿独立窗口，这三块本轮不涉及。
