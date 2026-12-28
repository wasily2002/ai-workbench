# R197：AI 自己挑技能 → 沙箱实测 → 通过才入库

> 一句话：以前「从 GitHub 找技能」只是把 **看得顺眼** 的项目列出来（描述漂亮、星星多），
> 采进来却发现 import 就报错、甚至 import 就执行 shell。这轮加了**三道闸门**：
> 下到本机 → 在这台机器上真跑一遍 → 只有过关的才允许进技能库。

## 一、三个候选方向里为什么选这条

用户这轮给了三条路，我选第三条（自己挑 + 沙箱实测 + 记录复用），理由如下：

| 方向 | 可行性 | 结论 |
| --- | --- | --- |
| 多个 1.5B 拆分协作 + 向量库长记忆 | 单机内存够呛；1.5B 当「拆解者/裁判」质量太差，拆开也合不起来 | **先不做**，等接上能写代码的大模型再谈 |
| 多文件补丁的对话句式 | 已有 `self_patch` 单文件闸门，扩到多文件只是语法糖 | 可做但收益小，放到需要时再加 |
| **AI 自己挑技能 + 沙箱实测 + 入库** | 直接治「AI 显得蠢」的根：技能本身跑不起来 / 带后门 | **本轮做** |

「AI 很蠢、不能正常工作」很多时候不是模型不行，是**它拿到的工具本身是坏的**。先把工具准入管住，
再谈模型拆分才有意义。

## 二、做了什么

### 后端 `app/skill_sandbox.py`（新，约 480 行）

**第 1 步 拉**：`remote_size()` 先 HEAD `codeload.github.com/{repo}/zip/HEAD` 看 Content-Length，
超 `MAX_ZIP`=20 MB 不下载。下载后解到 `~/.ai-workbench/sandbox/skills/<owner__repo>/`，
上限 `MAX_FILES`=1200、`MAX_UNZIP`=60 MB，`_flatten()` 把 GitHub 多包的一层目录抬平。

**第 2 步 测**：

- `inspect()` 纯静态：文件数 / 体积 / .py 数 / .js 数 / 有无 SKILL.md / 许可；解析
  `requirements.txt`、`pyproject.toml`、`setup.py`、`Pipfile`、`environment.yml`，
  比对 `HEAVY_DEPS`（torch、tensorflow、jax、vllm、transformers、onnxruntime、cuda、
  triton、deepspeed、faiss、sentence-transformers）——**一个都不许装，装上就是几个 G**；
  `DANGER` 表逐条数敏感调用（os.system / subprocess / rm -rf / shutil.rmtree / eval( / exec( /
  `__import__(` / pickle.loads / base64.b64decode / .ssh / id_rsa / crontab / chmod 777 /
  socket.socket / requests.post / urllib.request），每条给 file + line + 为什么。
- `probe()` 真跑：全部 .py 逐个 `python -m py_compile`；再挑入口（优先 selftest/smoke，
  其次带 `__main__` 的最浅那个），在**断网子进程**里跑——runner 先把
  `socket.socket` / `create_connection` / `getaddrinfo` 打成抛异常，再 `runpy.run_path`，
  超时 30 秒。**断网是为了防「装进去就开始外传数据」。**

**第 3 步 判**：`usable` / `needs_review` / `reject`，每条给中文人话理由。

- 直接 reject：体积超限、重型依赖、文件过多、**动态执行 + 外发/执行同现**、
  **起 shell + 删目录同现**、碰 .ssh/私钥、既无 py 也无 SKILL.md。
- 只警告：编译不过、自测退出码非 0 或超时、单点敏感调用、主要是 JS/TS。
- 注意：**单独出现 `urllib.request` 不判死**，只记警告——否则所有正常联网工具全被毙掉。

**入库**：`promote()` 先复核结论必须是 `usable`，才复制到 `~/.ai-workbench/skills/<slug>/`，
有候选 id 时再调 `skill_mine.adopt()` 登记进技能表；没有候选 id 就明确返回
`registered:false`，**不冒充「已登记技能」**。

**自动挑**：`auto(need, k, tries)` → 搜 → 候选按「本次检索词相同」优先排序（否则「装读 PDF 的」
会拿到上周搜翻译留下的候选）→ 逐个下 → 测 → 第一个 usable 就装，返回每一步的证据。

### 接口 `app/skill_sandbox_api.py`（新）

`/api/skills/sandbox/` 下 7 个端点：`list`、`fetch`、`{slug}/inspect`、`{slug}/probe`、
`{slug}/verdict`、`{slug}/promote`（**必须 body.confirm 才装**）、`auto`
（`confirm=false` 时干跑：体检通过但不入库，标 `dry_run`）。

### 界面 `hud/plugins.html`

- 「从 GitHub 找技能」卡里加：一段「沙箱实测」说明（讲清三色结论与准入条件）、
  `#autoNeed` 输入框（「缺什么能力？例如 把 PDF 里的文字抽出来」）、
  「先体检（不装）」/「体检+装上」两个按钮、结论区、沙箱现状行。
- 每张候选卡多一个 **「体检」** 按钮：点了就下载 → 编译 → 实测 → 就地出结论
  （含自测输出尾部 400 字、敏感调用清单），usable 才出现「装进技能库」。

### 对话 `app/ai_copilot.py`

新增技能 `skill.autopick`（`side_effect=True`，会真下载并执行，必须过一次确认）+
`plan()` 规则：说「找个技能装上 / 自己挑一个 / 给我加个 XX 能力」就走它，排在联网规则之后。

## 三、实测

### 后端 `scripts/r197_be.py`（11 项全过）

| 用例 | 结论 | 理由串原文 |
| --- | --- | --- |
| `t-good`（有 SKILL.md + 能跑的 main.py） | **usable** | 结构 3 文件 / 0.0 MB / 1 个 .py，有 SKILL.md；依赖 0 项，未见重型库；编译 1/1 通过；实测跑了 main.py → 退出码 0（124 ms） |
| `t-syntax`（多一个坏文件） | needs_review | 1 个 .py 编译不过（broken.py） |
| `t-danger`（os.system + urllib + eval + rm -rf） | **reject** | 既有动态执行又有外发/执行调用（eval(、os.system、urllib.request）；有「起 shell + 删目录」的组合 |
| `t-net`（只有 urllib） | needs_review | 单独外发只算警告，不一刀切 |
| `promote("t-danger")` | 被拒 | not_usable |
| `promote("t-good")` | 搬到正式库 | `~/.ai-workbench/skills/t-good`，`registered=False`（没给 cand_id 就不冒充登记） |

**真实网络那一段（最有价值的一条）**：`auto("read text from pdf file")` 真下了 3 个仓库，
**一个都没放行**：

```
ManojKumarPatnaik/Major-project-list → reject：既没有 Python 代码也没有 SKILL.md，装了也用不上
nidhaloff/deep-translator            → needs_review：自测入口退出码 1（ModuleNotFoundError: No module named 'requests'）；有 7 处敏感调用 requests.post
tanmuhittin/laravel-google-translate → reject：既没有 Python 代码也没有 SKILL.md
```

这三个恰好就是「搜索排前面但真装上不能跑」的典型——**这道闸门在有意义的样本上真的拦住了东西**。

### 界面 `scripts/r197_ui.py`（15 项全过）

- 输入框 / 说明 / 准入条件文案都在；空输入被拦住不发请求；
- 干跑 90 秒内出结论（不是一直转圈），结论只有「找到/没找到」两种，不出现模棱两可；
- 单仓库体检：1.55 MB / 9 文件 → reject，理由「既没有 Python 代码也没有 SKILL.md」；
- 不合格 promote 被拒，正式技能库没多出东西；
- 候选卡「体检」按钮 15 个都在；
- **跑完清空沙箱**，C 盘剩 0.51 GB。

## 四、踩的坑

1. **C 盘写满**（OSError 28）：跑到 auto 阶段时 PowerShell 报 `no space on device`，
   连 `echo ok` 都失败（执行前要写临时脚本）。清 `%LOCALAPPDATA%\Temp` + pip Cache +
   Doubao Cache 后释放 388 MB，shell 才恢复。已留 `D:\wasily-work\rescue-disk.bat` 应急。
   **教训：第三方仓库下载解压前先看 C 盘，沙箱默认放 C 盘是风险源（见「还没做」）。**
2. **zip 解压坑**：`urllib` 返回的对象不能直接喂 `zipfile`（缺 `seekable`），
   自制 shim 也踩同一坑，最后改 `zipfile.ZipFile(io.BytesIO(blob))`。
3. **字段名对不上**：`skill_mine.mine()` 返回的是 `candidates` 不是 `items`，
   第一版读 `items` 直接 `no_candidates`，已双兼容。
4. **候选跨任务串味**：上周搜翻译留下的候选会被这次的「读 PDF」检索捞出来，
   已改成「本次检索词相同的优先排前」。

## 五、还没做 / 待决定

- **「多个小模型拆分 + 向量库长记忆」没开工**：判断是单机内存与 1.5B 的判解质量撑不住，
  需要先接一个能写代码的云端大模型当「拆解者」，否则拆出来的子任务互相不认。
  这条要不要做、用什么模型，等你定。
- **沙箱目录还在 C 盘** → 已在 R197.1 解决（见下节）。
- **promote 的二次确认**：后端强制 `confirm`，前端按钮文案「体检+装上」算不算过了确认，
  没跟你确认过——如果你觉得不够，我再加一个弹窗。

## 七、R197.1：沙箱搬到 D 盘（用户要求「移动到D盘」）

上节「还没做」里第一条就是「沙箱还在 C 盘」——用户直接回了「移动到D盘」，本轮落地：

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 沙箱 | `C:\Users\...\.ai-workbench\sandbox\skills` | **`D:\ai-workbench\sandbox\skills`** |
| 正式技能库 | `C:\Users\...\.ai-workbench\skills` | **`D:\ai-workbench\skills`** |
| 清理策略 | 无（手动点的会一直攒） | **超 7 天自动清**，每次 `fetch` 前顺手 gc 一次 + 界面「立即清」按钮 |

- `app/skill_sandbox.py`：`SKILL_HOME = Path(os.getenv("WB_SKILL_HOME") or r"D:\ai-workbench")`，
  `BOX = SKILL_HOME/"sandbox"/"skills"`、`STORE = SKILL_HOME/"skills"`、`KEEP_DAYS = 7`，
  新增 `gc()`（按目录 mtime 判，超 7 天删，返回释放字节与删了谁），`fetch()` 开头调 `gc(silent=True)`。
  换位置只需设环境变量 `WB_SKILL_HOME`，不用改代码。
- `app/skill_sandbox_api.py`：新增 `POST /api/skills/sandbox/gc`；`GET /list` 多返回
  `home`、`store`、`keep_days`，界面据此显示「位置 D:\ai-workbench（D 盘，不占系统盘）· 超 7 天自动清」。
- `hud/plugins.html`：说明文案里的路径改成 D 盘；沙箱行加「立即清」按钮。
- 迁移：C 盘 `skills\t-good` 已搬到 `D:\ai-workbench\skills\t-good`，旧 `sandbox`/`skills`
  两个空目录已删除。

**实测 `scripts/r197p_be.py`（10 项全过）**：

- 沙箱 / 正式库都在 D 盘；C 盘旧沙箱目录已不存在；`t-good` 已搬过来（SKILL.md 在）
- 造一个 9 天没动的目录 → `gc()` 清掉，`freed` 有值，理由「清了 1 份（7 天没动）」；新下的不误清
- 真下一个仓库 → 落 `D:\ai-workbench\sandbox\skills\ManojKumarPatnaik__Major-project-list`，
  9 文件 / 1.55 MB，判定仍是 **reject**（搬盘没动到判定逻辑）
- 收尾清空沙箱，C 盘 0.51 GB / D 盘 14.83 GB

界面自检 `scripts/r197_ui.py` 搬盘后重跑：15 项仍全过。

**细节坑**：改完 `listing()` 的 docstring 时不小心把换行删了，函数体粘在字符串后面，
编译直接 `SyntaxError: invalid syntax`——`py_compile` 一跑就抓到，没有带到运行期。


## 八、文件清单

新增：`app/skill_sandbox.py`、`app/skill_sandbox_api.py`、`scripts/r197_be.py`、`scripts/r197_ui.py`、
`scripts/r197p_be.py`、`scripts/r197p_shot.py`
改动：`hud/plugins.html`、`app/ai_copilot.py`
截图：`docs/screenshots/r197-a-sandbox-ui.png`、`r197-b-auto-dryrun.png`、`r197-c-cand-check.png`、
`r197-d-box-on-d.png`
