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
