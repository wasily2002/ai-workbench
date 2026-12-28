# R193 · 让 AI 去 GitHub 学新技能

> 用户原话：「要可以在互联网上学习找到新的先进的技能，可以到 github 上找」
> 口径：不做 CNC、不做询盘。这一轮只解决「工作台的 AI 遇到不会的活，能不能自己去互联网上找到现成能力，并把它变成自己能用的技能」。

---

## 1. 目标拆成四件事

| # | 要解决的问题 | 落地 |
|---|---|---|
| ① | 搜什么？乱搜只会污染候选 | **缺口驱动**：从 `evolve_gaps`（status=open，按出现次数）取用户真说过的话，用 `GAP_HINT` 正则表翻成英文 GitHub 检索词（翻译→`translation api`、识别→`ocr text recognition`、语音→`text to speech speech recognition`…），对不上就明说"请手填英文词" |
| ② | 搜回来的东西凭什么信 | 五个维度打分并**把依据摆出来**：相关度 45% / 星标 20% / 活跃 15% / 许可 10% / 非 fork 非归档 10% |
| ③ | 学到了怎么变成 AI 的技能 | 采纳 → 写 `skill_ext` 表 → `ai_kernel._skills()` 合并进同一张技能表 → 召回、路由、技能卡全部复用同一条通路 |
| ④ | 别人的代码不能乱跑 | `kind=info` 只登记能力（被调时回 `ext_needs_spec`）；只有用户手填 HTTP 模板并显式启用的 `kind=http` 才可执行，默认 `enabled=0` |

## 2. 做了什么

**新增后端**
- `app/migrations/104_skill_mine.sql`：`skill_cand`（候选，`repo` 唯一）+ `skill_ext`（已采纳）
- `app/skill_mine.py`（约 480 行）：缺口翻词、GitHub 检索（含降级源）、打分、候选/采纳/拒绝、外部技能卡导出与 HTTP 调用
- `app/skill_mine_api.py`：8 个端点（`/api/skills/mine/gaps|search|candidates|adopt|reject`、`/api/skills/ext|update|drop`），靠 `_autoload_routers()` 自动挂载

**改**
- `app/ai_kernel.py`：`_skills()` 合并 `skill_mine.ext_skill_map()`；`recall()` 增加「中文触发词直投」——外部技能的英文描述对不上中文提问（这是实现过程中实际撞到的墙，见 §4）
- `hud/plugins.html`：新增「从 GitHub 找技能」区块（缺口清单 / 候选带分数条与依据 / 已采纳列表 / 配接口表单），沿用页面既有蓝黑主色与 `--cyan/--blue` 变量

**三个关键设计取舍**
1. **候选表状态粘性**：`skill_cand.repo` 唯一，重新检索只刷新快照字段，**不改 state** —— 已采纳/已忽略的不会被下一次检索翻回 new。
2. **中文触发词随卡片落库**（`spec_json.zh`）：由「缺口原话 + 该检索词在 GAP_HINT 里对应的中文词 + 原话 2 字滑窗（滤虚词）」组成。没有它，英文技能永远进不了候选。
3. **检索有预算**：整轮最多 2 个检索词、词间 1.5 s、总时长 45 s（`WB_MINE_BUDGET` 可调）；匿名额度 10 次/分钟，被占满时自动退到 GitHub topic 网页源，并在界面标注"许可以及更新时间未取到"，**绝不编造活跃度**。

## 3. 实测

### 3.1 后端（`scripts\r193_be.py`，真联网，`RESULT R193-BE-OK`）

| 断言 | 实测 |
|---|---|
| 104 迁移建表 | `skill_cand` / `skill_ext` 均存在 |
| 缺口翻词 | 「帮我把这段外语翻译成中文」→ `translation api`；「把这张图里的表格读出来」→ `ocr text recognition` |
| 检索有结果 | `text to speech` → total 93343，落库 8 条 |
| 按分降序 + 依据齐全 | 首条 `LibreTranslate/LibreTranslate` 0.915（相关 100% / 18214 星 / 最近推送 2 天前 / 许可 AGPL-3.0） |
| 重复检索去重 | 候选总数 16 → 16（`saved=8` 是刷新不是新增） |
| 采纳 → 进技能表 | `ext.github.libretranslate.libretranslate` 出现在 `ai_kernel._skills()` |
| 中文问句能召回 | 探测句「帮我把这句话翻译」→ `[('files.search', 1.6), ('ext.github.libretranslate…', 1.5)]` |
| info 型不许执行 | 直接调 run 返回 `ext_needs_spec` |
| 状态不被检索覆盖 | 采纳后仍 `adopted`；忽略后仍 `rejected` |
| 缺口驱动 | `evolve.record_miss(...)` → `open_gaps` 含它 → `mine(gap_id)` 真的按 `translation api` 搜（total 16094） |

### 3.2 前端（`scripts\r193_ui.py`，`RESULT R193-UI-OK`）

缺口 3 条 → 点「按缺口自动找」→ 来源标注 `api` / `网页源` → 候选 12 条（每条带分数条与"为什么是它"）→ 点「采纳」→ 已采纳区 0→1 → 「配接口」展开 GET/POST + 地址 + 超时 → 保存并启用。全程无 JS 报错。

### 3.3 两次降级实测

- Android 出口被限流时（`403 API rate limit exceeded for 223.74.132.223`）→ 自动走 `github.com/topics/<slug>` 网页源，候选照常出，界面上每条写「许可未声明 · 更新时间未取到」；
- 网页源也 timeout 时（`read operation timed out`）→ 后端明确报 `github_rate + topics_fail`，**不伪造结果**；自检脚本转为「离线快照」模式继续验下游。

## 4. 踩到的坑（都已修）

1. **英文技能装进来却召回不到**：GitHub 的名字/描述全是英文，用户问的是中文，bigram 重叠为 0。第一版测试里 `recall("用 tts 把这段读出来")` 只回 `compute.stats 0.24`。→ 补 `_zh_of()` 生成中文触发词，`recall()` 里做关键词直投（+1.5）。
2. **检索词和词表只部分相同**：`text to speech` ≠ `text to speech speech recognition`，等值匹配导致中文词一个都没取到。→ 改成按词交集取最贴近的一条。
3. **裸子串匹配把"相关度"算爆**：`text` 命中 `Douyin_TikTok_Download_API` 的 topics，一堆不相干项目顶到"相关 100%"。→ 改词边界正则 `(?<![a-z0-9])w(?![a-z0-9])`。
4. **星标项封顶太低**（1e4 星即满分）导致前几名全是 100 分、没有区分度。→ 改成 1e5 星满分，实测同一批候选落到 95.8 / 92.1 / 91.5 / 91.1 / 90.0 / 88.5 / 83.7 / 75.7。
5. **降级源把 topic slug 回填成项目自己的 topics** → 相关性一律 100%（`unsloth`、`OpenMontage` 都被顶上去）。→ 降级源的 `topics` 置空，只按 name/desc 算。
6. **相关度 0 的结果也落库**，界面里混进"相关 0% / 许可未声明"的无关仓库（其中一条还带无关政治长文）。→ `_upsert_cand` 在 `rel<=0` 时直接丢弃，并清掉改口径前落库的噪声。
7. **缺口表里混着群聊整段 prompt**（多行、上百字），拿它当检索词搜出一堆无关项目。→ `open_gaps` 只取"≤80 字且单行"的一句话级缺口。
8. **改接口会把中文触发词一起抹掉**：`set_ext` 原来整份覆盖 `spec_json`。→ 改成合并写入。
9. 界面细节：缺口默认只显示 3 条 + 「展开全部 N 条」；没对上英文词表的缺口标 `没对上英文检索词` 并引导去输入框手填。

## 5. 自检与取证

```
.\.venv\Scripts\python.exe scripts\r193_be.py      → RESULT R193-BE-OK
.\.venv\Scripts\python.exe scripts\r193_ui.py      → RESULT R193-UI-OK
```

- `docs/screenshots/r193-a-mine.png` 首屏：说明 + 缺口 3 条（含"没对上英文检索词"标记）+ 候选带分数条
- `docs/screenshots/r193-b-search.png` 检索后：12 条候选，74.0~86.6 分，每条「为什么是它」+ 「已归档/更新时间未取到」标注
- `docs/screenshots/r193-c-adopt.png` 采纳后已采纳区出现，带中文触发词
- `docs/screenshots/r193-d-http.png` 配接口表单（GET/POST + 地址 + 超时 + 保存并启用）

## 6. 还没做（如实列出）

- **按缺口自动搜不是后台任务**：现在只有点按钮才搜。要不要做成定时（例如每天扫一次 open 缺口）待定。
- **`kind=http` 的接口模板要人手填**：没有"自动读 README 猜 API"的能力。这是安全取舍，不是遗漏。
- **同义触发词会一起召回多个 ext 技能**：4 个 TTS 类 ext 技能都在 zh 里含 `tts`，一句话会把它们全召回（recall 里各 1.5 分）。需要"同一触发词只留最高分 1 个"的去重策略。
- **许可只读 API 字段**：降级源拿不到许可时分数按中性计，不做二次核实。
- GITHUB_TOKEN 未预置：匿名 10 次/分钟；配上 `GITHUB_TOKEN` 可到 5000 次/小时（界面已写明）。
