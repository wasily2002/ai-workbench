# R63 计划：把 AI 对话层补到「可对外演示」的最后四项

> 状态：**四项已全部落地并验证**（C 盘已清理出 8.09 GB，命令/测试/截图通道恢复）。
> 落点见 `docs/R63_REPORT.md`；验收 `tests/test_r63_ai_layer.py`（15 passed）。
> 依据：R62.2 已 push（`4aa7e0a`），全量 565 passed；本计划基于对 `hud/copilot.html`（925 行）
> 与 `docs/API_INDEX.md` 的逐条核对，只做**真正缺的**，不重做已有能力。

## 0. 已具备、本轮不动（避免返工）

停止生成（`abortCtl.abort()`）、重新生成、编辑重发（`/truncate`）、消息/代码块复制、
点赞点踩反哺进化（`feedback+learn`）、附件选择/拖拽/粘贴（10 MB 上限）、会话列表/搜索/改名/置顶/删除、
`?session=` 深链、会话级模型（`PATCH /sessions/{id}/model`）、Markdown（表格/代码块/引用）、
工具卡（kv/list）、副作用「确认执行」。

## 1. 引用来源 chip（最高优先）

**问题**：工具读了文件/检索知识库后，答案里没有可点的「文件 : 块」入口，用户无法回原文核对，
这在对外演示里等于「说了但拿不出证据」。

**做法**
- 后端：`done` 事件的 `meta` 增 `refs[]`，每项 `{kind:"file", file_id, version_id, chunk, title, page?}`；
  来源取 `file.read` / `files.search` / `workspace.overview` 工具卡的原始参数与返回。
- 接口：复用已有 `GET /api/files/{id}/versions/{vid}/chunk?chunk=n`，不新增读路径。
- 前端：`hud/copilot.html` 的 `toolHtml()` 下方渲染 `refs` 芯片，点击 → 新窗口 `/hud/files.html?file=<id>&chunk=<n>`，
  落点高亮该块；无 `file_id` 的来源（纯文本工具结果）不进芯片，避免假引用。

**验收**：问「读一下 README.md」，回答下方出现 ≥1 个芯片；点开落在对应块；`AI 里没有来源的句子不出现芯片`。

## 2. 上下文用量条

**问题**：长会话逼近 `AI_CTX` 时用户无感知，只会觉得「它变笨了」。

**做法**
- 后端：`GET /api/ai/sessions/{sid}` 增 `usage {chars, est_tokens, ctx_limit, pct}`（`est_tokens ≈ chars/1.6` 中文粗估，
  `ctx_limit` 取 `AI_CTX`）；`done.meta` 同步带一份。
- 前端：输入框上方一格 3 px 细条 + 右侧文字 `12.4k / 32k`；`pct ≥ 0.8` 变 `--warn`，`≥ 0.95` 变 `--bad`，
  并出现「新开会话」按钮（不带弹窗，不打断输入）。

**验收**：塞 30 轮后条子到 80% 变色；点「新开会话」后归零；`AI_CTX` 改动后数值跟随。

## 3. 会话导出

**问题**：会话只能看不能带走，交付/存档都要手抄。

**做法**：`GET /api/ai/sessions/{sid}/export?fmt=md|json` → `text/markdown; charset=utf-8`，
内容含标题、时间、每轮提问/回答、工具调用（名称/耗时/参数摘要）、来源芯片的原文路径；前端会话项 ops 加「导出」。

**验收**：`curl` 得 200 + 可读 Markdown；文件名 `会话标题-YYYYMMDD.md`；含工具行与会话级模型名。

## 4. LoRA 固定留出评测集（R62 遗留的唯一功能缺口）

**问题**：训完只能 `smoke` 抽样肉眼看「学没学到」。

**做法**
- `app/lora_eval.py`：从 `sft.jsonl` 按 **sha1 后两位取模** 分层抽 30 条做留出集，
  落 `~/.ai-workbench/lora/eval.jsonl`（一旦生成就冻结，后续训练不得使用）。
- `lora_data.build()` 增 `holdout=30`：写训练集时剔除留出集 id。
- `POST /api/lora/adapters/{name}/eval`：逐条真推理，判分口径
  ① 路由题：解析输出 JSON 的 `tool` 是否等于期望 `tool` → `tool_acc`；
  ② 回复题：期望关键实体串命中率 → `reply_hit`；返回逐条 `pass/fail` + 汇总。
- 页面：适配器行加「评测」按钮，结果 `tool_acc 0.83 · reply_hit 0.71 · 30 条 / 4 min`。

**验收**：`lora:wb-sft-v2` 实跑出分数并存 `lora_evals` 表（迁移 `092`）；同一适配器重复评测结果一致（`temperature=0`）。

## 执行顺序与节奏

1 → 4（后端可并行，前端各一次改动）→ 2 → 3。每项：改代码 → 跑单测 → 全量（分批跑，避开宿主杀进程）→ 三端截图 → push。
四项完成后出 `docs/AI_CHAT.md` 现状对照表（对标 DeepSeek / Kimi / 豆包），把剩余差距写清楚而不是含糊带过。
