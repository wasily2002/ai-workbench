# R63 报告：AI 对话层最后四项（引用 / 用量 / 导出 / 留出评测）

> 状态：四项全部落地、测试与截图齐全；**评测暴露了 R62 的真实短板**，本文如实写出来。
> 验收：`tests/test_r63_ai_layer.py`（18 passed），`tests/test_r62_lora.py` 同步不回归。
> 迁移：`092_lora_eval.sql`（`lora_evals` 表）。

## 1. 引用来源 chip

问题：工具读了文件/检索了知识库之后，答案里没有任何可点的「文件：块」入口，用户无法回原文核对——对外演示等于"说了但拿不出证据"。

做法（后端 → 前端一条链，不新增读路径）：

| 层 | 落点 |
|---|---|
| 检索 | `app/indexer.py` 的 `search_fts` SELECT 补 `c.chunk_index`，命中块从此有块号 |
| 技能 | `files.search` 返回 `refs[]`（`kind=kb`，含 file_id/version_id/chunk/title/heading/snippet）；`file.read` / `doc.read` 返回 `kind=path` |
| 透传 | `run_one` 把 `refs` 原样带出并写进 `ai_actions.result_json`；`_collect_refs` 去重、过滤无坐标来源、上限 12 条 |
| 汇总 | `respond_events` 的 `done.meta.refs[]` 与助手消息 `meta_json.refs` |
| 渲染 | `hud/copilot.html`：`refsHtml` + `bindRefs`，kb 芯片点开是原文抽屉（`/api/files/{id}/versions/{vid}/chunk`），path 芯片跳到 `/hud/files.html?path=` |
| 深链 | `hud/files.html` 支持 `?path=`，打开后状态栏提示"来自对话引用" |

原则：**没有真实坐标就不出芯片**。宁可这条回答底下什么都没有，也不贴装饰。

截图：`docs/screenshots/r63-copilot-refs.png`（1440）与 `r63-copilot-refs-mobile.png`（500）。

## 2. 上下文用量条

`GET /api/ai/sessions/{sid}/usage` → `{messages, chars, est_tokens, ctx_limit, pct, level}`。

- 不装分词器：中文 1 字≈0.7 token、ASCII 4 字符≈1 token，**宁高估不低估**（高估只会让人早点新开会话）。
- `level`：<80% ok / ≥80% warn / ≥95% bad；前端 3 px 细条 + `上下文 15 / 2.0k · 2 条 · 1%`，bad 档出现「新开会话」。
- 单独端点、不搬消息：每轮生成完都要刷一次。

## 3. 会话导出

`GET /api/ai/sessions/{sid}/export?fmt=md|json`：

- Markdown 带标题、会话 ID、创建/更新时间、本会话模型、每轮问答、**工具名 + ok/fail + 耗时 + 结果首行**、来源路径/块。
- 文件名 `会话标题-YYYYMMDD.md`，`filename*=UTF-8''` 保证中文名不乱码。
- 前端顶栏「导出」按钮走 fetch + blob（要带 Authorization 头）。

## 4. LoRA 固定留出评测集

- `app/lora_eval.py`：按「最后一条 user 内容」的 sha1 取模 10，落在 bucket 0 的进留出集（封顶 30 条），**跨来源去重**；`ensure_holdout` 落 `~/.ai-workbench/lora/eval.jsonl`，同一撮就冻结不重写。
- `lora_data.build()` 先划走留出集再写 `sft.jsonl`——训练与评测不相交，有测试守着。
- `POST /api/lora/adapters/{name}/eval`（支持 `offset/limit` 分片）、`GET .../evals`；`lora_evals` 表留档。
- 分片是必须的：这台机器上一条请求跑太久会被宿主直接杀掉（实测进程消失），页面按 5 条一片循环。

### 实测结果（wb-sft-v2，16 条留出，CPU，88 s）

| 口径 | 结果 |
|---|---|
| 路由原样命中 `tool_acc` | **0 / 15** |
| 路由映射后命中 `alias_tool_acc` | **15 / 15**（见下） |
| 回话内容词重合 ≥30% | 0 / 1 |

这组数字要读清楚：**模型意图几乎没错，名字全错**。它把「定位」答成 `math`、「读文件」答成 `open`、「列房间」答成 `rooms`、「算力」答成 `show`、「待领任务」答成 `viewTask`——全是通用指令数据里的叫法，不是我们这 20 个带命名空间的 id。

处理（`app/tool_alias.py`）：把模型输出按无歧义同义词表拉回封闭工具集，映射不上就当作"不调工具"（`file.write` 调错会改文件，宁可少调）。这就是约束解码那一层，OpenAI/Anthropic 的 function calling 也是这么干的。同一批输出映射后 15/15 全中。

结论：**R62 的"会说话了"是真的，"学会了路由"在当时并不成立**；R63 用 88 秒把这件事量化出来，并给出了不依赖继续训练的纠偏层。要继续提原样命中率，只能加步数/加样本（CPU 一晚上量级），或换 1.5B+GPU——属于硬件决策，不在本轮。

## 5. 回归与遗留

- 测试：`test_r63_ai_layer.py` 18 passed；`test_r62_lora.py` / `test_ai_copilot.py` / `test_doc_read.py` 35 passed。
- 截图：`r63-copilot-refs.png`、`r63-copilot-refs-mobile.png`、`r63-lora-eval.png`；`docs/screenshots/r63-files-deeplink.png`（文件页深链）。
- 遗留（明确）：① 群红包真实支付仍按用户"暂定"不做；② 原样路由命中率需要更多训练步/GPU；③ 评测量的是"代理指标"，人评质量仍需人工抽检；④ 引用只覆盖 `files.search` / `file.read` / `doc.read` 三类来源，其余技能没有可定位坐标故不出芯片。
