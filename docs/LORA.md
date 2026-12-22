# 真 LoRA 微调（R62）

这一页回答一个问题：**「本机模型怎么变成'我们公司的模型'」**。答案不是提示词、不是 RAG，
是拿工作台自己跑出来的真实语料，真训一个 LoRA 适配器，训完能直接当模型选。

## 一、和 R30「只做路由」的区别

| | R30（数据面） | R62（训练面） |
|---|---|---|
| 解决的问题 | 听懂了该调哪个工具 | 说话像不像这台工作台的人 |
| 产物 | `evolve_routes` 最近邻路由 | `lora_adapters` 里的 PEFT 适配器 |
| 能不能改语气 | 不能 | 能（人设/口吻从语料里学） |
| 训练依赖 | 无（纯字面/向量） | torch + transformers + peft |

两条链**共用同一份语料**：`evolve_samples`（路由对）、`ai_messages`（副驾对话）、
`group_messages`（群里 AI 回复）。所以越用越有料，不是一次性 demo。

## 二、数据：`app/lora_data.py`

三条来源、三条规矩：

1. **路由样本**（`evolve_samples`）：成功的 → `{"tool": ..., "args": ...}`；失败的 → `{"tool": null}`，
   教它「没听清别乱开工具」。这比让它自信地调错工具安全。
2. **副驾对话**（`ai_messages`）：同会话里紧邻的 user→assistant 成对，带前两轮做上下文；`feedback='down'` 的丢掉。
3. **群聊**（`group_messages`）：人对 AI 的提问 + 紧接的 AI 回复，教「在群里怎么说话」。

规矩：只取真实发生过的（不合成）、按用户原话去重、按 id 升序 + sha1 记录（可复现）。
单条 2–900 字，超长截断；少于 8 条直接拒绝训练（"训了也是过拟合"）。

落盘：`~/.ai-workbench/lora/sft.jsonl`，每行 `{"messages":[{role, content}...]}`。

## 三、训练：`app/lora_train.py`

- **真训**：`peft.LoraConfig(r, lora_alpha=2r, dropout=0.05, target_modules=注意力投影)` +
  手写训练循环（AdamW + 梯度裁剪 + 梯度累积 `LORA_GRAD_ACC`，默认 2）。
- **只学 assistant 段**：prompt 的 label 置 -100，否则模型会把"复述用户的话"也当目标。
- **CPU 友好**：本机 torch 是 `+cpu`、显卡 2 GB，默认只训 0.5B / r=8；
  实测 0.5B fp32、122 条样本、12 步、grad_acc=2 → 约 10 分钟，loss 1.45 → 0.9x。
- **不装懂**：缺 peft/缺基座/样本太少/基座找不到注意力层，一律 `status=failed` + 原始异常进 `err`；
  进程重启会把残留的 `running` 标成「进程重启中断」（`_sweep_stale`）。
- **进度可看**：每 5 步写一次 `step/loss`，前端 2.5 s 轮询。

产物目录：`~/.ai-workbench/lora/adapters/<name>-<job>/`
（`adapter_model.safetensors` + tokenizer + `train_meta.json`，含 lr/r/样本数/final_loss/耗时）。

## 四、推理：`app/lora_serve.py`

为什么要单独一条推理路：llama.cpp 挂 LoRA 需要先把 PEFT 转 GGUF，而 `.venv` 里的
`llama-cpp-python` 轮子不带 `convert_lora_to_gguf.py`，为一个小适配器去拉整个 llama.cpp 仓库不划算。
所以走 **transformers 直接加载「基座 + 适配器」**，在模型列表里以 `lora:<名字>` 出现。

- `ai_local.list_models()` 会把适配器并进模型下拉（带 `lora: true`）；
- `ai_local.use_model("lora:xxx")` 记为当前模型，之后 `chat/chat_stream` 自动路由到 LoRA；
- 不带流式的真流式不存在：`chat_stream` 整段算完再按 12 字切块吐，页面表现一致；
- CPU 0.5B：首字 1–3 s，短回答够用；1.5B 以上不建议在 CPU 上跑。

## 五、接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/lora/stats` | 语料统计 + 训练栈版本 + 基座列表 + 适配器 + 最近任务（首屏只调这一个） |
| POST | `/api/lora/dataset` | 重新构图（`limit` 8–5000） |
| GET | `/api/lora/dataset` | 抽样看喂进去的到底是什么 |
| POST | `/api/lora/jobs` | 开训（base_model / steps / lr / r / limit / name） |
| GET | `/api/lora/jobs` `/jobs/{id}` | 任务列表 / 详情（含日志） |
| POST | `/api/lora/jobs/{id}/cancel` | 取消（下一个 micro-batch 前生效） |
| GET | `/api/lora/adapters` | 适配器列表（含文件是否还在） |
| POST | `/api/lora/adapters/{name}/use` | 设为全工作台当前模型 |
| POST | `/api/lora/adapters/{name}/smoke` | 真跑一句，回 `{text, elapsed_ms}` |
| DELETE | `/api/lora/adapters/{name}` | 从列表移除（不删文件） |

参数校验：`steps` 5–2000、`r` 1–32、`lr` 1e-6–1e-1、基座必须有 `config.json`；
非法一律 400，依赖不全 409（并把 `hint` 带回去）。

## 六、界面

在「进化」页顶部（`/hud/evolve.html`）：语料一行说明 → 基座下拉 + 步数 + r + 开训 →
进度条（step/总步数/loss）→ 适配器列表（设为当前模型 / 答一句 / 删除）→ 输出框。

## 七、实测（这台机器，CPU）

- 语料：`evolve_samples 155`（成功 153）+ 副驾 110 条消息 + 群聊 15 条 AI 回复 → 构图 **122 条**；
- 训练：qwen2.5-0.5B-Instruct（HF fp32）、r=8 on q_proj/v_proj、可训 0.54M/494.6M（0.11%）；
- 12 步 × grad_acc 2、lr 3e-4：loss 1.4453 → 0.9 上下，适配器落盘，能推理。
- 已知限制：CPU 单线程训 1.5B 太慢（不建议）；GGUF 不能直接训（要 HF 格式基座）；
  适配器没有自动评测集，「学没学到」目前靠 `smoke` 抽样看。

## 八、选择要落盘（R62.1）

「设为当前模型」原来只存在内存里，服务一重启就悄悄退回 GGUF，页面上看着像被自动换掉了。
现在选择写进 `~/.ai-workbench/lora/pin.json`（`{"model": "lora:<名字>"}`）：

- 勾 `lora:` → `_write_pin()` 写文件，`_LORA_PIN` 置位；重启后 `_read_pin()` 读回，仍是那个适配器；
- 改选任何 GGUF → 写空值，`/api/ai/models` 里 `current` 回到那个 GGUF；
- `status()["model"]` 与 `model_gb` 在钉住适配器时也报适配器，不再出现「选的是 LoRA、报的却是 GGUF」；
- 适配器被删掉时，`_read_pin()` 只认 `lora:` 前缀、不校验存在性，真正的失败在首次推理时以
  `ok:false` 报出来（不阻断服务启动）。

