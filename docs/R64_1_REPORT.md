# R64.1 报告：外部 job runner + 断点续训（把 R64 的"训练窗口"硬约束解掉）

## 一句话结论

R64 承认的那条硬约束——"这台机器单进程连续烧 CPU 60–90 秒就被环境回收，24 步训不完"——**已被解掉**：
训练改成**每段 2 步、存盘、退出**，进度记在 `lora_runs`，下一段用 `PeftModel.from_pretrained` 续权重。
实测 `wb-r64` 用 **12 段**跑满 12 步（中间被回收过一次，不影响），`wb-r64b` 走 **Windows 计划任务每分钟自动推一段**，无人值守也照样往前走。

## 为什么不是"加时间/换机器"

试过并确认无效的路子（R64 已记录，本轮再次确认）：
- 单进程 120 / 24 / 12 / 3 步全在 step 0–5 静默死；
- 开梯度检查点（峰值 3.5 GB → 2.6 GB）、把提示词压到 ~330 token、`MAX_SEQ` 640 → 448，都死；
- `torch.cuda.is_available() = False`（MX450 2 GB 不可用），没有 GPU 捷径。

所以唯一能成立的做法是**不与"会被杀"对抗**：把训练切成小段，让"被杀"变成正常路径。

## 设计（三条硬规则）

1. **状态在库里，不在进程里**：`lora_runs`（`095_lora_runs.sql`）存 `done_steps / seg / adapter_dir / last_loss / status / log`。
   刻意**不复用 `lora_jobs`**：`lora_train._sweep_stale()` 在服务启动时会把 `running` 一律标 `failed`，
   而分段训练"被杀是常态"，必须跨进程累积且不被误判。
2. **每段有预算**：默认 `--steps 2 --budget 40`，到点先存盘再退出。实测单段 = 基座加载 ~25 s + LoRA 注入 ~10 s + 每步 ~5.5 s。
3. **调度在外部**：`schtasks /SC MINUTE /MO 1` 每分钟拉起一个 `--once` 子进程；另有 `--loop` 模式（父进程只拉子进程、自身几乎不占 CPU）。文件锁 `runner.lock` 防叠加。

## 实测数据

| 项 | 值 |
|---|---|
| 基座 | `D:\wasily_models\qwen2_5_0_5b_hf`（fp32 0.93 GB） |
| 语料 | `sft.jsonl` 142 条（router 100 / copilot 50 / group 9） |
| `wb-r64` | 12 段 × 1 步 = 12/12，`final_loss 0.5501`，登记为 `lora:wb-r64` |
| 单段耗时 | 26.8 / 28.8 / 29.7 / 30.5 / 31.1 / 55.3 / 70.7 / 87.1 s（波动大，但每段都能落盘） |
| 中断 | 8.2 s 处被杀一次（`exit=-1`，无 traceback）→ 下一段照常从 9 步续上 |
| 留出集（16 条） | 6/16 命中；路由 alias 命中 **6/15 = 40%**（分片 0.4 / 0.4 / 0.667 / 0） |
| 对照 `wb-sft-v2` | R64 基线 alias ~7/15 = 47% |

**不粉饰的一句话**：机制跑通了，**质量还没超过 R64 的路由基线**。
原因是每段都重建 AdamW，1–2 步的有效更新量太小（12 步 ≈ 6 个样本的一次性梯度），
权重在动、但还不足以改写路由偏好。这也解释了为什么 `wb-r64b` 把目标定到 **60 步**并交给计划任务自己跑完。

## 接口（新增 6 个）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/lora/runs` | 分段训练进度列表 |
| GET | `/api/lora/runner/task` | 计划任务是否已注册 |
| POST | `/api/lora/runner/install` | 注册每分钟触发的计划任务（落 `.cmd` 包装脚本） |
| POST | `/api/lora/runner/uninstall` | 撤销计划任务 |
| POST | `/api/lora/runs/{name}/once` | 手动推一段（同样受预算保护，锁被占返回 `skipped:"locked"`） |
| POST | `/api/lora/runs/{name}/pause` | 暂停（`status=paused`，runner 看到就退出） |

进化页新增「分段训练」面板：进度行（`x/60 步 · 已 n 段 · loss · 状态`）、「推一段」「挂计划任务」「撤计划任务」。

## 本轮踩到的坑（都会复现）

1. **`schtasks /TR` 动作串上限 261 字符**：直接把整条命令塞进去会被截断，实测模型路径 `...qwen2_5_0_5b_hf` 被砍成 `...qwen2_5_`，跑起来报 `Repo id must use alphanumeric chars`。
   → 改为先落 `~/.ai-workbench/lora/runner/run_once.cmd`，任务只指向这个短路径。
2. **进程内跑评测时，加载 + 5 条前向 ≈ 90 s 会被杀**：改成每片 3 条（~100 s 上限内），或先用服务预热模型再打 API。
3. **`_append_log` off-by-one**：`old[-keep:]` 再 append 会变成 `keep+1` 行，被 `tests/test_r64_runner.py` 抓住，已改为 `[-(keep-1):]`。
4. **测试里伪造锁必须用"活着的 pid"**：写 `pid=1` 时 `psutil.pid_exists(1)` 为 False，`acquire()` 会判定为被强杀的旧锁并抢占，进而真跑一段训练。已改为写当前进程 pid。

## 测试

`tests/test_r64_runner.py`（8 条，10.4 s）：接口形状、`installed` 为布尔、**跨进程状态累积**、已训完即跳过、日志尾截断、锁互斥与释放、锁被占时 `/once` 必须回 `skipped:"locked"`、`_finish` 必须把适配器登记进 `lora_adapters`。

## 收尾行为

训满目标步数后 `_finish()` 会**自动撤销计划任务**——不留一个每分钟醒一次的僵尸调度。

## 还没做完（诚实清单）

- `wb-r64b`（60 步）由计划任务自己跑，**本报告落笔时 4/60**，预计约 30 分钟跑完；跑完会自动登记成 `lora:wb-r64b`。
- 分段训**不保留优化器状态**（跨进程无法带），所以同样步数下效果弱于单进程 continuum。若要真正逼近长程训练，下一步应把 AdamW 的 `exp_avg / exp_avg_sq` 一起落盘（每段 ~几 MB），这是可做的、不是空话。
- 计划任务是 `Interactive only`（当前用户登录态）；要做到开机即跑需要 `/RU SYSTEM` 或服务化，需管理员权限，未做。
