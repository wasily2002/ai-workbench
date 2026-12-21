# 本机文件编辑（R27）：改得动、改不坏、改过留痕

工作台要"能编辑本机所有文件"，但一个只会 `open/write` 的编辑器在这台机器上是灾难。这一轮把三件事做实：

1. **改得动**：目录树 + 编辑器 + Ctrl+S，副驾也能代你读写；
2. **改不坏**：只能动授权根目录内的文本文件，覆盖前一律先备份；
3. **改过留痕**：每一次写入落一条审计（改前/改后摘要与字节数），页面能看，链上节点也能复算。

页面 `/hud/files.html`，模块 `app/fs_edit.py` / `app/fs_api.py`，迁移 `072_file_edits.sql`。

## 1. 根目录白名单：这是唯一的边界

```python
roots()   # 读 WORKBENCH_FS_ROOTS（`;` 分隔），默认 D:\wasily-work + 进程 cwd
resolve(p)  # Path(p).resolve() 后必须落在某个根目录之内
```

关键在 `resolve()` 之后才判归属，所以这些全部被拒（403）：

| 写法 | 为什么拒 |
| --- | --- |
| `D:\wasily-work\..\Windows\System32\drivers\etc\hosts` | 规范化后落在根外 |
| `D:\wasily-work\link\to\outside.txt`（软链） | `resolve()` 已解链，落在根外 |
| `C:\Users\Administrator\.ssh\id_rsa` | 根本不在任何根内 |

不做"允许读、禁止写"的区分：**读也是能力**，能读 `id_rsa` 就能把密钥念给外面听。根目录就是根目录。

默认两个根（`D:\wasily-work` 与仓库 cwd）刚好覆盖工作台自己的世界描述、场景 JSON、代码与文档。要放开更多目录，改环境变量 `WORKBENCH_FS_ROOTS` 并重启——这是显式动作，不是默认行为。

## 2. 覆盖前先备份，再把摘要写进审计

```python
write_text(path, content, expect_digest=None, actor="workbench")
  → 旧内容存到 ~/.ai-workbench/filebackup/<ts>_<old_digest>_<name>
  → file_edits 落一行（action/bytes_before/bytes_after/digest_before/digest_after/backup_path/actor）
```

实测：`docs/_fs_demo.md` 第二次写入返回 `previous_digest=5a7cc90e…`、`digest=4f88338b…`、`backup=C:\Users\Administrator\.ai-workbench\filebackup\1797838641_5a7cc90e26d5d403__fs_demo.md`；页面历史区读到的三行依次是 `create 0→25 B`、`write 25→50 B`、`write 50→81 B`，每行都带"改前 → 改后"摘要。

备份文件名里带旧摘要，所以同一个文件被改十次就有十份互不覆盖的原件；审计行的 `backup_path` 直接指过去，回滚就是一次 `copy`。

## 3. 乐观并发：旧摘要写不进去

编辑器打开时拿到 `digest`，保存时带上 `expect_digest`。如果这中间别人（副驾、另一个标签页、脚本）改过文件，服务端比对不符直接返回 409 `digest_mismatch`，一个字节都不写。

```python
stale = read(p)["digest"]
write(p, "别人先写的", expect_digest=stale)   # ok，摘要已更新
write(p, "我后写的",   expect_digest=stale)   # 409，文件仍是"别人先写的"
```

这条是给"多工作台/多 agent 同时改一份世界配置"准备的：冲突必须显式暴露，不能让后写者静默覆盖。

## 4. 什么情况下不给你编辑

| 情况 | 行为 |
| --- | --- |
| 含 `\x00` / UTF-8 解码失败 | 415，判为二进制，只读 |
| 超过 512 KB | 只返回前 512 KB，`truncated=true`，保存按钮禁用（避免"保存把大文件截断"） |
| 目标是目录 / 不存在且未声明新建 | 400 / 404，不会猜你的意图 |
| 删除 / 重命名 / 移动 | **不做**。误删不可逆，先不提供这能力 |

## 5. 副驾也能改文件（且必须确认）

新增两个技能，技能总数 13 → 15：

- `file.read(path)` —— 读一段文本，卡片里给字节数、摘要与前 200 字；
- `file.write(path, content)` —— `side_effect=True`，走 R24 的琥珀色确认条，不确认不落盘。

规划规则（`plan()`）：

- 话里出现「改/写/保存」+ 带扩展名 + `X:\...` 绝对路径 → `file.write`，内容取"改成"之后的原文；
- 话里出现「读文件/看看文件/打开文件/文件内容」→ `file.read`。

例：`把 D:\wasily-work\ai-workbench\docs\a.md 改成 hello` → `file.write{path, content:"hello"}` → 页面弹确认 → 点确认才写，写完卡片显示新摘要与审计号。

测试里专门有一条守这个：不确认时文件内容仍是原样（`test_copilot_file_write_requires_confirmation`）。

## 6. 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/fs/roots` | 根目录列表 + 统计（edits / files_touched / bytes_written） |
| GET | `/api/fs/list?path=` | 列目录（目录在前，带大小与 parent） |
| GET | `/api/fs/read?path=` | 读文本：text/bytes/encoding/digest/truncated/editable |
| POST | `/api/fs/write` | `{path, content, expect_digest?, actor?}` → 摘要、备份路径、edit_id |
| POST | `/api/fs/mkdir` | 建目录（幂等） |
| GET | `/api/fs/history?path=` | 该文件的编辑审计，倒序 |

错误码映射：`not_found`→404、`forbidden`→403、`digest_mismatch`→409、`binary`→415、其余→400。

## 7. 验收

- 测试 `tests/test_fs_edit.py` 9 例全绿，全量 **236 passed**。硬约束用例：根外与 `..` 穿越 403 且目标文件未被改动、旧摘要 409 不覆盖、二进制 415、备份内容等于改前字节、审计字节数与 actor 正确、副驾未确认不改文件。
- 截图 `docs/screenshots/files-editor.png`（打开 `MICRO.md`，摘要 `aace12fee48508e4 · 4746 B · utf-8`）、`files-save.png`（页面内改完 Ctrl+S：状态"已保存 · 备份 有"，历史三行 `create/write/write`，徽章"编辑 3 次 · 涉及 1 个文件"）。
- 前端自检钩子 `window.__files.{ls,openFile,save,state()}`，无头截图靠它驱动，不用猜选择器。

## 8. 这一轮之后还缺什么（R27 时的口径，R36 已补齐前两条）

- ~~没有删除/改名/移动~~ → R36 已补，见 §9；
- 没有目录级锁与三向合并，多端同时改同一文件只能靠 409 让人重来；
- 编辑器没有语法高亮、没有 diff 视图，"改了什么"目前看审计摘要而不是看行级差异。

下一步（R28）：把副驾的交互轨迹（提问 → 计划 → 工具调用 → 结果 → 用户是否确认）沉淀成训练样本，对本机 Qwen2.5-1.5B 跑 LoRA，再用固定回放基准比较微调前后的计划命中率——这才是"自我进化"的可验收形态。

## 9. R36：把"一个真编辑器"该有的动作补齐

R35 巡检里文件编辑是唯一的 P0：能读一个、能写一个，但用户说「把 notes.md 删掉」「读一下 README.md」都不成立。

### 9.1 五个新动作，都在授权根内

| 动作 | 语义 | 拒绝条件 |
|---|---|---|
| `rename(path, new_name)` | 同目录改名，内容与 mtime 不动 | 目标已存在（`exists`）、名字含 `\/:*?"<>|`（`bad_name`）、传目录（`is_a_dir`） |
| `move(path, dest_dir)` | 换目录，仍必须在某个授权根内 | 目标同名已在（`exists`）、目标不是目录（`not_a_dir`） |
| `delete(path)` | **软删**：移到 `~/.ai-workbench/filedelete/<时间>_<摘要>_<名字>`，原位置消失 | 目录（`is_a_dir`） |
| `restore(edit_id)` | 从回收站放回原路径，只对 `action='delete'` 有效 | 原路径已被占（`exists`）、记录不是删除（`not_restorable`）、回收站里没了（`not_found`） |
| `find(name)` | 在授权根里按文件名子串找，精确命中优先、按 mtime 倒序，跳过 `.git/.venv/node_modules/__pycache__/.pytest_cache` | 名字短于 2 字返回空 |

每一次成功动作都写一条 `file_edits`（`action` = `rename|move|delete|restore`，`backup_path` 指向备份或回收站文件），所以 `/api/fs/history` 与页面「编辑 N 次」全程连续。

### 9.2 裸文件名与时序陷阱

R27 的槽位只认 `D:\...` 这种盘符路径，所以副驾对「读一下 README.md」永远执行不了。R36 加 `resolve_lenient`：

1. 盘符路径 → 原样 `resolve`（根外照样 403）；
2. 带分隔符的相对路径 → 先按原样试，失败**不等于**读不到：先按「路径尾巴」匹配（`docs/README.md` 能命中最深的那层同名），再退化成只按文件名找；
3. 纯文件名 → `find` 找同名；同名多处时按「是否在当前工作目录下 → 路径层级 → mtime」排序，`(近, 层)` 打平才报 `ambiguous` 并把候选路径列出来。

`roots()` 也顺手收敛了嵌套根：默认根是 `D:\wasily-work` 加 `os.getcwd()`，两者本来就重叠，不收敛会把同一个 README 数两遍、还让一句话被误判成「同名文件不止一个」。

实测：`读一下 README.md` → 副驾 `file.read` 成功读到 `D:\wasily-work\ai-workbench\README.md`（10353 字节、166 行）；槽位 `写进 notes.md` → `{path: "notes.md"}`；文件不存在时新建落 `roots()[0]`。

### 9.3 页面：先看 diff 再落盘

`hud/files.html` 的保存从「点一下直接写」改成两段：`save()` → `showDiff()` 出面板（`+n 行 / −n 行`、逐行 `+/-` 着色、`确认写入` / `取消`）→ `doSave()` 才真的 PUT。删除后状态行变成可点的「撤销」，点一下调 `/api/fs/restore`。左栏新增「按文件名找」，结果两行式（名字 + 相对路径 + 大小），不再是一列看不出谁是谁的同名文件。工具栏「重命名 / 删除」在没打开文件前是禁用的。

截图：`docs/screenshots/r36-files-diff.png`（README.md 加一行 → 面板 `+2 行 / −0 行`）、`r36-files-find.png`（`README.md` 命中 6 个，各带相对路径）。

### 9.4 验收

- `tests/test_fs_ops.py` 11 例：改名内容不动、目标已存在拒、非法字符拒；移动跨目录、同名拒；软删真的移走且撤销后字节一模一样、重复撤销报 `not_found`、目标被占时拒恢复；`find` 精确/模糊、重名报 `ambiguous`；副驾裸文件名读、写新文件落第一个根；槽位接受裸文件名；五个 HTTP 端点回路 + 删目录 400。
- 全量 **328 passed**（R35 317 → +11）。线上手验：五个端点全部按预期，`/api/ai/ask` 的「读一下 README.md」返回真实文件信息。

### 9.5 仍然缺

语法高亮（编辑器是纯 textarea）；三向合并（多端并发只能 409 重来）；`find` 是全根 `os.walk`，根目录很大时会慢（README.md 在 `D:\wasily-work` 下 ~0.9 s），后续应落 SQLite FTS 索引；回收站没有保留期与容量上限。
