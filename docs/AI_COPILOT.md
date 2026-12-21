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
