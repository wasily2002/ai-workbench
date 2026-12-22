# AI 副驾：工作台的对话入口（R23）

页面：`/hud/copilot.html` · 后端：`app/ai_copilot.py` / `app/ai_copilot_api.py` / `app/ai_local.py`

一句话：**对话不是聊天框，是「技能调度台」——每句话要么落成一个真动作，要么老实说做不到。**

## 1. 为什么先做技能、后接模型

参考豆包工作台那类产品的运行逻辑，一条消息的生命周期是三段，而不是"模型直接吐字"：

```
用户一句话
  → 规划(plan)：这句话要动谁？（0..n 个技能）
  → 执行(run)：技能做真实的事（查库、改库、算坐标、发任务单），带耗时
  → 回答(answer)：模板合成；打开「深度思考」时把工具结果交给本机模型改写
```

先做规划与技能，是因为这三件事**只有技能能保证**：可复核（同样的输入同样结果）、可审计（每条动作落库）、
可解释（失败时说得出是哪个技能挂了）。模型在这里只负责"把事实说人话"，不负责决定做什么。

## 2. 技能目录（8 个，全是真动作）

| 技能 | 参数 | 做什么 |
| --- | --- | --- |
| `workspace.overview` | — | 查库：文件 / 分块 / 世界 / 公开世界 / 算力任务 / 已验证 |
| `files.search` | `query` | 走既有的 FTS 检索本机文件分块，返回标题 + 命中片段 |
| `world.list` | — | 列出世界（可见性、半径） |
| `world.locate` | `lat, lon` | 经纬 → 世界坐标（以惠州为锚点，x/z、直线距离、方位角） |
| `compute.stats` | — | 算力账本：任务、通过、驳回、积分池、前三名 |
| `compute.publish` | `cx, cz, res, span` | **写库**：发布一块高程瓦片任务单（复用 R22 的 spec/摘要/难度） |
| `compute.board` | — | 待领任务板 |
| `time.now` | — | 本地时间 |

有副作用的技能在目录里带 `side_effect: true`，页面/调用方可以据此做二次确认（下一步）。

## 3. 规划是确定性的，所以可测

规则而不是模型，换来三个好处：**可测**（`plan()` 是纯函数）、**免费**（不烧算力）、**可解释**（用户能看懂为什么调了这个技能）。

```
"工作台里有什么"      → [workspace.overview]
"任务板还有几块"      → [compute.board]
"定位 22.5431 114.0579" → [world.locate{lat:22.5431, lon:114.0579}]
"发布一块高程瓦片 1200 2400" → [compute.publish{cx:1200, cz:2400}]
"你好"                → []（回答能力清单，不瞎编）
```

顺序也有讲究：**先判副作用动作**（发布），再判只读查询；否则"发布一块任务"会被"任务"两个字抢去查任务板。

## 4. 本机模型：真的用上了，而且能降级

`app/ai_local.py` 扫 `D:\wasily_models` 与 `~/.ai-workbench/models` 下的 GGUF：

- 本机实际运行：`qwen2.5-1.5b-instruct-q4_k_m.gguf`（1.04 GB），运行时 `llama-cpp-python 0.3.38`（CPU 轮子）。
- 懒加载：服务启动不加载，第一次「深度思考」才加载（实测 **2.4 s**）；一句 12 token 约 **1.5 s**。
- 3B 的 qwen 与 moondream2（视觉）也在盘上，靠 `AI_LOCAL_MODEL` 可切；mmproj 文件被主动排除（不能单当语言模型）。
- **降级契约**：找不到权重 / 没装运行时 / `AI_LOCAL_ENABLED=0` 时，回答退回技能模板，
  `meta.degraded=true` 且 `meta.llm_error` 写明原因。页面显示「模型未加载，已降级为工具摘要」。
  不装模型也能用，装了模型才更像人话——这是自进化路线的第一块砖。

实测（真调）：

```
问：算力积分怎么样（deep=true）
答：工作台算力积分：6 个任务，通过 3 个、驳回 1 个；积分池 5 分。前三：workbench-hz-01 5 分、cheat-node-demo 0 分。
   （本机 qwen2.5-1.5b-instruct-q4_k_m.gguf，5513 ms）
meta: {deep:true, model:"qwen2.5-1.5b…", degraded:false, elapsed_ms:5532}
```

## 5. 页面：照豆包工作台的骨架

- 左：会话列表（标题取自首条消息、条数、更新时间），顶部「＋ 新对话」；
- 中：消息流（用户靠右、AI 靠左），助手气泡里**内联工具卡**：`◆ workspace.overview · ok · 5 ms`，点开看结构化结果
  （`kv` 键值表 / `list` 卡片），气泡底部是耗时与模型名；
- 右/下：输入区 —— 技能快捷 chip、Enter 发送 / Shift+Enter 换行、「深度思考（本机模型）」开关；
- 顶部徽章：`qwen2.5-1.5b-instruct-q4_k_m · 已加载 · llama-cpp-python`、`技能 · 8`；
- 全站蓝黑主色、无阴影、无渐变遮罩，和星图/工作台一致。

截图：`docs/screenshots/copilot-chat.png`（同一会话里一条工具回复 + 一条本机模型回复）。

## 6. 数据落库：说了什么和做了什么分开存

| 表 | 作用 |
| --- | --- |
| `ai_sessions` | 会话（标题、模型、更新时间） |
| `ai_messages` | 消息正文 + `meta_json`（工具列表、耗时、模型、是否降级） |
| `ai_actions` | 每次技能调用单独一行：工具名、参数、ok、结果、耗时 |

分开存的意义：助手说了一句话，但它到底调了什么、是否失败、多慢——事后能查，不靠"模型自述"。
`GET /api/ai/sessions/{id}` 一次返回会话 + 消息 + 动作三份，便于复盘。

## 7. 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/ai/runtime` | 本机模型状态（权重、运行时、是否已加载、调用次数） |
| GET | `/api/ai/skills` | 技能目录（含 `side_effect`） |
| POST | `/api/ai/sessions` | 新建会话 |
| GET | `/api/ai/sessions` | 会话列表 |
| GET | `/api/ai/sessions/{id}` | 会话 + 消息 + 动作 |
| POST | `/api/ai/sessions/{id}/messages` | 一轮对话 `{text, deep}` |
| POST | `/api/ai/ask` | 一次性提问（内部开会话） |

## 8. R24：边跑边画 + 写库要点头

R23 的两处硬伤这轮补掉了：回答要等整轮跑完才出现；写库动作没人把关。

**流式（SSE）**：`POST /api/ai/sessions/{id}/stream`，五种事件

```
plan   → 这一轮打算调哪些技能（页面先显示「规划：workspace.overview」）
tool   → 单个技能结果，跑完一条推一条（工具卡立刻出现，不用等模型）
delta  → 本机模型逐 token 吐字
pending→ 有写库动作还没确认
done   → 助手消息已落库的完整对象（含 meta）
```

实测（`GET`/POST 真调，1.5B 模型）：

```
plan: ['workspace.overview']
tool: workspace.overview ok=True 3ms | 工作台里有 13 个文件…
delta: '工作' '台' '里' '有' …（逐段到达）
done: 工作台里有 13 个文件…（本机 qwen2.5-1.5b-instruct-q4_k_m.gguf，6581 ms）
```

页面侧用 `fetch` + `ReadableStream` 自己切 SSE 帧，不引第三方库；只在用户贴着底部时才自动滚屏——
往上翻历史的时候不会被新内容拽回去。

**写库确认**：`side_effect` 技能先不执行，返回 `pending` + `confirm_token`
（对「会话 id + 这一轮计划」取 sha256 前 16 位，换了计划令牌就对不上）。页面画一条琥珀色确认条，
点「确认执行」才发第二次请求；第二次请求**不带新话**，服务端沿用该会话最后一条用户消息重新规划，
所以不会多出一条用户消息。

实测：

```
发布一块高程瓦片 500 500 → plan:['compute.publish'] → pending token 716c0260867ff4d9 → 任务数不变
确认执行（confirm=true） → tool: compute.publish ok 17ms → 已发布任务单 #7（129²·span 20000m·1 分）
```

REST 面同理：`POST /messages` 的 `{text, deep, confirm}` 默认 `confirm=false`，
所以「嘴上说发布」不会真的建任务单——这条有回归测试盯着（`test_messages_endpoint_also_requires_confirm`）。

**依赖入库**：`requirements.txt` 补 `llama-cpp-python>=0.3.38` 与 `diskcache>=5.6`（CPU 轮子装法写在注释里：
`--extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu`）。不装也能跑，副驾自动降级。

截图：`docs/screenshots/copilot-confirm.png`（确认条）、`copilot-confirmed.png`（确认后工具卡展开）。

## 9. 还没做（明确留着）

- **流式输出**：已做（R24，SSE）。
- **多步计划**：`plan()` 只输出"一轮工具"，还不支持"先查再改"的链式计划与失败重试。
- **副作用确认**：已做（R24，pending + confirm_token + 页面确认条）。
- **微调自进化**：模型只做了推理接入，LoRA / 轨迹微调还没做（路线表 R27）。
- **工具入参抽取**：规则式抽取经纬/坐标能覆盖常见说法，更复杂的自然语言参数要靠模型 function-calling。
- **会话内 ‖ 并发**：llama.cpp 的上下文用一把锁串行，两个页面同时「深度思考」会排队（1.5B 上单次 6 s 左右，排队可感知）。

## 10. R37：按"优秀对话产品"的口径补齐对话层

R24 有了流式和确认条，但对话本身还停留在"一张纸"：答案是一坨纯文本，刷新只能回到最新一条会话，攒下的会话改不了名也删不掉，答得不好只能把问题再打一遍。

### 10.1 页面做了什么

| 能力 | 做法 | 为什么必须有 |
|---|---|---|
| Markdown | 自己写 `md()`：标题 / 粗斜体 / 行内代码 / **围栏代码块（带语言与「复制」）** / 有序无序列表 / 引用 / 分割线 / http(s) 链接，先转义再渲染 | 断网也要能读；模型与工具输出本来就带结构 |
| 停止生成 | `AbortController`，`■ 停止` 只在流式期间出现（`body.busy`），已吐出的部分保留 | 长答案不该逼人等 |
| 重新生成 | 每条助手消息带「复制」，最后一条另有「重新生成」；走 `POST /stream {regen:true}`：不留新用户消息、删掉上一版答案，只重算 | 不然历史里会并存两版答案 |
| 会话改名 / 删除 / 搜索 | `PATCH /sessions/{id}`、`DELETE /sessions/{id}`、`GET /sessions?q=`（标题或正文 LIKE）；侧栏 hover 出 `✎ ✕` | 会话多起来以后，找得到、命名得了才算资产 |
| 记得上次会话 | `localStorage.wb_ai_sid`，刷新回到你刚才那条，而不是最新一条 | 之前的"刷新丢上下文"就是这个 |
| 空态 | 四张建议卡（工作台里有什么 / 读一下 README.md / 算力积分 / 定位…），点一下填进输入框 | 第一次进来知道能干什么 |
| 输入体验 | 输入框自动长高（26–200 px）、Enter 发送 / Shift+Enter 换行、`isComposing` 兼容中文输入法 | 中文输入法回车选词不能被当成发送 |
| 移动端 | ≤860 px 时侧栏变抽屉（`≡` 打开、点遮罩关），建议卡单列 | 手机上是真能用而不是挤成一团 |
| 复制 | 消息级复制 + 代码块级复制，`navigator.clipboard` 失败回退 `execCommand` | 内网 http 下 clipboard 会被禁 |

### 10.2 后端补的三件事

- `rename_session(sid, title)`：空标题 400（一排「新对话」等于没有侧栏）、不存在 404。
- `delete_session(sid)`：连 `ai_messages` 与 `ai_actions` 一起清，返回删掉多少条消息。
- `drop_last_assistant(sid)` + `stream{regen:true}`：重新生成时沿用最后一条用户消息、先删上一版答案。

### 10.3 验收

- `tests/test_ai_sessions.py` 7 例：空标题 400 / 改名生效 / 404；按标题与按正文都能搜到、无关词搜不到；删除后消息清空且二次删除 404；`drop_last_assistant` 只删答案不删提问、没有答案时返回 0；`stream{regen:true}` 不新增用户消息且旧答案被替换；空会话 regen 400；页面能力断言（markdown、regen、stop、abort、搜索框、`window.__ai`、会话记忆）。
- 全量 **335 passed**（R36 328 → +7）。
- 无头实测：`工作台里有什么` → 真实工具卡 + 357 ms；点「重新生成」后用户消息数不变（2 → 2）、助手消息仍 2 条、只剩 1 个重生成按钮。
- 截图：`docs/screenshots/r37-copilot-empty.png`（空态 + 四张建议卡 + 会话搜索框）、`r37-copilot-chat.png`（真实一轮问答 + 工具卡）。

### 10.4 仍然缺（下一轮的口径）

附件/图片输入、消息编辑后重发、多模型切换（现在只有本机 GGUF + 降级）、答案点赞/点踩回流训练样本、会话分组与置顶、长会话滚动虚拟化、流式过程中的 markdown 代码块逐字高亮。

## 11. R38：附件、改问重发、点赞点踩、置顶

上一轮把"看起来像对话产品"补齐了，这一轮补的是"用久了以后才知道缺"的四件事。

### 11.1 附件真的能读

- `POST /api/ai/upload`（multipart，`session_id` + `file`）→ `~/.ai-workbench/ai_uploads/<会话>/<时间>_<原名>`，返回 `{name, path, size}`；单文件上限 10 MB（413），空文件 400。
- 页面：`📎` 选择、拖进窗口、直接粘贴都行；待发附件显示成芯片，可逐个移除；发送时正文后面追加 `附件：- 名字 → 路径`。
- **副驾会自动读**：`plan_any` 先用 `_attachment_calls()` 从消息里揪出 `ai_uploads` 路径，把 `file.read` 插到计划最前面，并丢掉 `files.search`（拿一长串路径去全文检索只会出噪声）。实测 `file.read ok · 17 ms`。
- `fs_edit.roots()` 把 `~/.ai-workbench/ai_uploads` 也算一个授权根，否则副驾只会回"不在授权根内"。
- 用户气泡里附件渲染成芯片，路径不占正文；会话标题只取第一行、并剥掉附件清单（否则侧栏全是"看看这个附件 附件： -r38-…"）。

### 11.2 改一句话重发

用户消息 hover 出「编辑」→ 原地变 textarea →「保存并重发」：先 `POST /sessions/{sid}/truncate {after_id: mid-1}` 把这条及之后全删，再按新内容重跑。半截历史不会留下，也不会多出一条重复提问。

### 11.3 点赞 / 点踩

助手消息 hover 出 👍 👎，落到 `ai_messages.feedback`（迁移 080：`1 / -1 / 0`，再点一次取消）。存字段不存 meta —— 进化层要能一条 SQL 取到"哪些答得不好"，才能变成训练信号。用户消息不接受反馈（404）。

### 11.4 置顶

侧栏 hover `☆` → 置顶，列表按 `pinned DESC, updated_at DESC` 排；常看的那条不会被新对话挤下去。

### 11.5 验收

- `tests/test_ai_chat_r38.py` 7 例：置顶排到最前 / 取消置顶 / 不存在 404；反馈 1/-1/0 生效、非法分值 400、用户消息 404；`truncate` 清掉该轮之后 4 条、`after_id=0` 400；`save_upload` 落盘内容一致、按会话分目录、超限与空文件报错；带附件时计划里 `file.read` 在最前且没有 `files.search`；`~/.ai-workbench/ai_uploads` 能被 `fs_edit` 解析并读出内容（Windows 上 `expanduser` 认 `USERPROFILE`，用例里两个都设）；页面能力断言（`attach / uploadFiles / pin / up / down / edit / truncate / userHtml / takeAttachments`）。
- 全量 **342 passed**（R37 335 → +7）。
- 无头实测：上传 `r38-brief.md` → 芯片 1 个 → 发送后芯片清空、正文带路径；副驾 `file.read ok`；👍 落库（`feedback=1`）；会话出现 `★`。
- 截图：`docs/screenshots/r38-copilot-attach-feedback.png`（附件芯片 + 工具卡 + ★ 置顶）。

### 11.6 仍然缺

图片/PDF 的视觉理解（现在只当文件读文本）、附件大小与清理策略、点赞数据真正喂给微调（现在只落库）、多模型切换、会话分组标签、超长会话虚拟滚动。

## 12. R39：PDF/docx 读得动 + 换模型不用改环境变量

### 12.1 为什么先做 PDF

附件能传之后，用户第一件事就是拖一份**真的报价单/招标文件**进来——那些都是 PDF。之前的 `file.read` 只认 UTF-8 文本，二进制一律 415，等于「附件功能好看但读不懂」。

新增 `app/doc_read.py`（不引第三方 PDF 库，用本机已有的 PyMuPDF）：

| 类型 | 实现 | 限制 |
| --- | --- | --- |
| `.pdf` | PyMuPDF 逐页 `get_text("text")` | 最多读 40 页、正文最多 60000 字（超出截断并标注） |
| `.docx` | zipfile 读 `word/document.xml`，按段落抽 `<w:t>` | 同上；只取正文，不解析表格样式 |

三条边界写死在代码里，也是文档承诺：

1. **扫描件不装懂**：整份平均每页不足 20 字即判 `scanned=true`，回答里直接说「没有文本层，需要 OCR」。
2. **打不开就说打不开**：损坏/加密的 PDF 抛 `DocError("bad_pdf")`，不会静默返回空串。
3. **没有引擎也要明说**：缺 PyMuPDF → `DocError("no_pdf_engine")`。

### 12.2 附件按扩展名分流

`ai_copilot._attachment_calls()` 现在看扩展名：`.pdf/.docx/.doc` → `doc.read`，其余仍走 `file.read`；两者都在计划最前，且把 `files.search`、`workspace.overview` 这类「顺手加进来」的工具一起丢掉——问一份附件，就该只答这份附件（R38 首测里 `workspace.overview` 混进答案，噪声明显）。

回答文本只给「读到什么」，路径放进 kv 卡片：`《r39-quote-cn.docx》：docx，912 字节，正文 108 字。开头：CNC 加工报价单 No.2024-1123 ⏎ 客户：致远精密 …`。上传时加的时间戳前缀在显示名里剥掉。

### 12.3 换模型不用重启、不用改环境变量

`ai_local` 增加：

- `_PREFERRED`（模块级，优先级高于 `AI_LOCAL_MODEL`）
- `list_models()`：逐个标 `current`，并给 `vision`（`moondream` 主干不能当对话模型，页面上灰掉）
- `use_model(name)`：模糊匹配后设 `_PREFERRED`，**只丢已加载实例、不预加载**——下一条消息才真正重载（3B 在 CPU 上首载要几十秒，不能让「切换」按钮卡在那里）

端点：`GET /api/ai/models`、`POST /api/ai/models/use {name}`（找不到 404 `model_not_found`）。

页面：顶部模型徽章可点 → 弹层列本机权重（名称 / 大小 / 当前 / 视觉专用），点一个即切，徽章变成「… · 待加载（下一条生效）」。

### 12.4 顺手修掉的三处体验债

- 工具卡默认展开**最后一张**：结构化结果（kv/list）藏在折叠里等于没做。
- 有卡片的工具不再重复渲染纯文本，答案与卡片各说一层，不重复。
- 会话标题 `clean_title()`：只取第一行、整块剥掉附件块，并清洗了库里 5 条历史脏标题（之前侧栏会出现「看看这个附件 附件：- r38-not…」）。

### 12.5 验收

- `tests/test_doc_read.py` 6 例：PDF 抽文本与页数、docx 抽段落、不存在文件、扩展名不支持、损坏 PDF 报 `bad_pdf`、模型清单（跳过 mmproj、默认 1.5b 为 current、moondream 标 vision）与 `use_model` 切换 / 未找到抛 `KeyError`。
- 全量 **348 passed**（R38 342 → +6）。
- 真实链路：`POST /api/ai/upload`（912 B docx）→ `POST /api/ai/ask` → 只跑 `doc.read`（15–290 ms）→ 卡片四行（路径/类型/页数/正文），中文内容完整；对照大 PDF（19 MB、内嵌中文字体）文本层同样完整。
- 截图：`docs/screenshots/r39-copilot-doc.png`（文档卡片）、`r39-copilot-model.png`（模型选择弹层）。

### 12.6 仍然缺

- 图片/扫描件 OCR：R39 时未做（moondream2 **单张约 60 s** 且中文差）；**R40 已改用 RapidOCR 落地**，见 §13。
- 表格/样式：docx 只取正文段落，表格按行拼平；PDF 不做版面还原。
- 换模型后首轮延迟（3B 首载）未测；会话级模型（每个对话钉不同模型）未做。

## 13. R40：扫描件与图片也能读（RapidOCR）

### 13.1 判据还是那条：先抽文本层，抽不到才 OCR

`doc_read.extract(path)` 的行为：

| 输入 | 处理 |
| --- | --- |
| 有文本层的 PDF | PyMuPDF 直接抽（更快、更准，保留原文换行） |
| 扫描件 PDF（平均每页 < 20 字） | 逐页 150 dpi 渲染 → RapidOCR 识别，最多 `MAX_OCR_PAGES=5` 页 |
| `.png/.jpg/.jpeg/.webp/.bmp/.tif` | 直接 OCR |
| docx | 仍走 zip 抽 `<w:t>`（结构化文本不该浪费算力去识别） |

OCR 结果写进同一个 `text` 字段，`meta` 里多 `ocr=True / ocr_pages / truncated_pages`，卡片多一行「OCR 已识别 n 页」，摘要里写「扫描件，已 OCR」或「OCR 识别」。**超过 5 页只 OCR 前 5 页并明写**，不假装全文读完。

### 13.2 冷启动与预热（实测数字）

| 场景 | 耗时 |
| --- | --- |
| 首次调用（onnxruntime 初始化 + 模型加载） | **~45–52 s**（实测一次 51.7 s） |
| 预热后的后续调用 | **~4.6 s/页**（实测 4606 ms） |
| 中文识别质量 | 单页报价单四行（含编号/材料/单价/交期）全部正确，仅丢了行内空格 |

所以 `app/main.py` 的 lifespan 里加了后台线程预热（`OCR_WARMUP=0` 可关）：服务起来 45 s 后第一个拖扫描件的人就不用白等。这是"能商用"和"演示级"的分界线——不能让人第一次点就以为程序卡死。

选型结论（都是实测，不是猜）：moondream2 单图约 60 s 且中文差（问中文答 "Yes"）已弃用；`pytesseract` 装了 Python 包但本机没有 tesseract 可执行文件，等于没有；RapidOCR 走 onnxruntime，自带模型、离线可用、中文准，才落地。

### 13.3 验收

- `tests/test_doc_read.py` 9 例：PDF 文本层、docx、缺失文件、不支持扩展名、损坏 PDF、**图片 OCR**、**扫描件 PDF 走 OCR**、**`ocr=False` 时不 OCR 只标 scanned**、模型清单与切换。
- 全量 **357 passed**（R39 348 → +9）。
- 真实链路：造一份 6.5 MB、只有图层的采购合同 PDF → `POST /api/ai/upload` → `doc.read` 51667 ms（冷）／4606 ms（热）→ 认出「采购合同 No.CG-2024-0912 / 供方：惠州精工 / 数量 300 套 单价 126 元 总价 37800 元 / 交付 2024-12-30 前 质保 12 个月」。
- 截图：`docs/screenshots/r40-copilot-ocr.png`。

### 13.4 仍然缺

- 表格结构（OCR 只出文本行，行列关系丢了）；手写体、印章遮挡的鲁棒性未测。
- 大文档（>5 页）目前只读前 5 页，没有"继续 OCR 后 5 页"的按钮。
- 图片里的图表/图纸尺寸标注不做几何理解（那是微观抓取层的事，不是 OCR 的活）。

### 扫描件分页：说「继续读」就往下读（R46）

`MAX_OCR_PAGES = 5` 是单次预算，不是总上限——30 页的合同以前只能读到第 5 页，用户唯一的出路是重新发一遍路径。

- `doc_read.extract(path, ocr_from=0, ocr_pages=None)`：`ocr_from` 0 起算的起始页，`ocr_pages` 本次预算。
- 返回 `ocr_from / ocr_to / next_page / truncated_pages`；`next_page` 是**1 起算**的页码（给人看、给下次调用），
  没有下一页就是 `None`。
- `summary()` 直接写进回答：「已 OCR 第 1–5 页，还剩 3 页（说「继续读」就接着读第 6 页起）」。
- 新技能 `doc.resume`（无参数）：读的是**上一份带「继续」的文档**，路径与页码记在 `_DOC_RESUME`
  （单机工作台只有一个操作者，记最近一次就够）；没有历史就直说「还没读过带继续的文档」。
- 规划：`plan()` 里 `继续|接着|再|往下` + `读|看|翻`，或 `下一页|后面的页` → `doc.resume`，
  带「第 N 页」就把 N 传进去（「接着读第 7 页」）。
- `doc.read` 也接受可选 `page` / `pages`，一次要 3 页也行。
- 副驾页支持 `?session=<id>` 深链（以前只认 localStorage，截图/分享/回看会话都会被最新会话顶掉）。

**实测**：8 页扫描件 → 第一轮 `doc.read` 3.7 s 读 1–5 页并提示「接着读第 6 页起」；
一句「继续读」→ `doc.resume` 读到 6–8 页，卡片「OCR 已识别 3 页」，不再提示继续。
截图 `docs/screenshots/r46-ocr-continue.png`。


## R51 · 会话级模型 + 表格结构（2026-12-22）

对标 DeepSeek / Kimi 的对话页，这一轮补的是两处「专业用户第一天就会踩」的缺口。

### 1. 会话级模型（每条会话各用各的权重）

以前只有「全局换模型」：换一次影响所有会话，而且新会话一出生就把当时的默认权重名写死在 `ai_sessions.model` 里，
全局再换，老会话纹丝不动——看着像生效，其实是每条都钉死了。

现在：

- `create_session()` 默认**不钉**模型（`model` 存 NULL = 跟随全局），只有明确指定才记下来；
- `PATCH /api/ai/sessions/{id}/model` `{model}` 只改这一条，传 `""` 回到跟随默认；
- `respond_events()` 每轮先读 `session_model(sid)`，把它交给 `ai_local.chat_stream(..., model=...)`；
- `_Runner.ensure(want)` 只有**权重真的不同**才卸载重载（1.5B-q4 加载 ~2.4 s，不能每句都吃）；
- 页面上的模型弹层在有会话时变成「本会话用哪个权重」，顶部徽标显示 `… · 本会话`；
  没开会话时仍是「默认权重（新会话都跟它）」。

`meta` 里同时记 `model_want`（这个会话要的）与 `model`（真正加载着回答的），
选了一个不存在的权重时接口直接 404 `model_not_found`，不假装能用。

### 2. 表格结构还原（OCR / docx）

以前扫描件的表格只剩一串散字（「料号 数量 单价 4620 38.5」），行列关系全丢，模型只能猜哪个数字在哪一列。

`app/doc_read.py` 现在保留 OCR 的**框**：

1. `_ocr_boxes()`：取每段文字的 x0/x1/cy/h；
2. `group_rows()`：按纵向中心聚成行（容忍度 = 字高中位数 × 0.55），行内按 x 排序；
3. `table_from_rows()`：列心用「左边界聚类」估（容忍度 = 页宽 1.6%），
   要求 ≥3 行、每行 ≥2 格、列心 ≥2 且 ≥70% 的格子能落到某列上，否则**不硬套表格**；
4. `rebuild_tables()`：把连续的多格行段换成 markdown 表，段外的正文保持一行一条。

docx 同理：`<w:tbl>` 先按行列抠成 markdown 再放回原位置（以前整张表被压成几行文字）。

对话页顺带补了 GFM 表格渲染（`hud/copilot.html` 的 `md()`）：不认管道的话，
表格回到对话里又会变成一串 `| 料号 | 数量 |`，等于把结构丢第二次。

`summary()` 的「开头」只取正文行，表格单独附在后面（最多 24 行），日志式的 `⏎` 不再灌进表格里。

### 3. 「读一下 x.png」能直接用了

以前只有把文件拖进来（附件块 `附件：名 → 路径`）才走 `doc.read`，手打「读一下报价单.pdf」什么都不发生。
现在规则里加了「动词 + 文档扩展名」这一条，中文文件名里粘在开头的动词会被剥掉（`读一下报价单.pdf` → `报价单.pdf`）。

### 4. 验收

- `tests/test_r51_session_model.py`（5）：会话隔离、未知模型 404、模型名真的传到推理层、只在换模型时重载、状态如实上报；
- `tests/test_r51_ocr_table.py`（5）：行列还原、非表格不硬套、段落与表格混排、docx 表、真 OCR 一张表格图；
- `tests/test_r51_copilot_ui.py`（3）：表格渲染标记、会话级弹层文案与 PATCH 分支、弹层不再压住侧栏；
- 截图：`docs/screenshots/r51-session-model.png`（会话级模型弹层）、`r51-ocr-table.png`（一张表格图 → 真表格）。

### 5. 已知短板

- 会话级模型没有「按会话记住上下文窗口」：每轮都只带最近 4 条历史，长对话会丢早期结论（要接入滚动摘要）；
- 表格还原不处理**合并单元格**（跨行跨列的格子会被拆成空格），也不认无线表的纯对齐排版（只能靠列心碰运气）；
- 表格只在 OCR/docx 里有；PDF 文本层的表格仍是 `get_text("text")` 的散行，要换 `find_tables()` 才能真正还原。
