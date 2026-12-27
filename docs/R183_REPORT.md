# R183 · 路径字段从「候选列表」升级成「工作区浏览器」

> 承接 R182 的三条自陈局限：候选最多 12 条、没有搜索框、`q` 参数界面没接、挑不到想读的文件只能手打。
> 这轮把路径字段做成**能翻目录的文件浏览器**，仍然只做工作台自身的 AI。

## 一、后端：一个「浏览」接口，而不是两个

R182 的 `GET /api/ai/recent-files` 保留不动，新增 `GET /api/ai/browse?dir&q&want&limit`，行为按 `dir` 分档：

| 传参 | 返回 | 前端表现 |
|---|---|---|
| `dir` 空 | `mode="recent"`，直接复用 `recent_paths`（附件 → 文件库 → 工作区顶层），另给 `roots` | 「最近」面板 + 一行「▸ 打开工作区」入口 |
| `dir=某目录` | `mode="dir"`，`items` 是目录内容，`crumbs` 是从授权根到当前的路径链，`parent` 只在授权根**内**才给 | 面包屑 + 「↑ 上一级」 |

三条设计决定：

1. **目录的安全边界只有一处**——完全交给 `fs_edit.list_dir()`（先 `resolve()` 再校验 `roots()`，越界抛 `FsError("outside_roots")`）。AI 层不自己拼路径、不自己判断越界，避免出现第二套规则。
2. **根外不给「上一级」**：`D:\wasily-work` 的父目录是 `D:\`，不在授权根里，所以 `parent=None`，前端显示「已到根」。用户从任何入口都跳不出授权根。
3. **缓存/依赖目录不进列表**：`__pycache__ / node_modules / .git / .venv / dist / build / .next` 以及一切 `.` 开头的名字被跳过——翻进去也找不到能读的文件，只会污染候选。

条目带 `kind`（目录/图片/文档/文本/文件）和 `sub`（`97.5 KB · 1 分钟前`），目录优先排序，超过 `limit` 截断。异常映射：`ValueError` / `FsError` → 400，其他 → 500。

## 二、前端：一个选择器，两种模式

`bindPicker` 重写：点「最近」先渲染 `div.ph`（面包屑 `b` + `span` 状态 + `input.pq` 搜索框）+ `div.pbody`，内部状态 `curDir`。

- `mode="recent"`：面包屑显示「**最近** 附件/文件库/工作区」，列表首插一行「▸ 打开工作区 → `roots[0]`」；
- `mode="dir"`：面包屑显示当前目录尾名 + 「↑ 上一级」（`parent` 为空则「已到根」）；点目录项进子目录（**顺手清空搜索框**，否则会带着上一层的搜索词进新目录）、点文件项把绝对路径写进 input 并收起面板；
- 搜索框 250 ms 防抖后重新 `load()`，走同一个接口的 `q` 参数。

## 三、实测

`scripts/r183_browse.py`（21 项断言全过，`RESULT BROWSE-OK`）：

- **最近**：`mode=recent`，12 条候选，`roots=['D:\wasily-work', 'C:\Users\Administrator\.ai-workbench\ai_uploads']`；
- **翻根**：`items=11`（1 个目录 + 10 个文件），`parent=None`（上一级被挡住），面包屑 1 层，每个文件都带「大小 · 时间」；
- **逐级进目录**：`wasily-work → ai-workbench → app`，面包屑 3 层，`parent` 正确回指仓库根，`app` 下 183 条；
- **搜索**：`q=ai_copilot` + `want=text` 在 `app` 下命中 `ai_copilot.py` / `ai_copilot_api.py`；
- **want 筛选**：`want=text` 时文件全部落在 `_TEXT_EXT`，`want=doc` 时全部落在 `_DOC_EXT`；
- **边界**：`C:\Windows`、`C:\Users`、`D:\`、`C:\Windows\System32` 全部 `outside_roots` 拒绝；不存在的目录 `not_found`；
- **闭环**：浏览器里挑出的 `ai_copilot.py` 直接 `file.read` 成功（99885 字节、1976 行）。

**金标回归未退化**：纯规则 18/20 = 90%、召回覆盖 17/20、带模型 20/20 = 100%，与 R179–R182 一致。

## 四、界面

`docs/screenshots/r183-{a-recent,b-dir,c-search,d-read}.png`：

1. **a-recent**：「看看文件」→ 摊开「要执行：读本机文件的一段文本 还差 1 项」→ 点「最近」→ 面包屑「最近 附件/文件库/工作区」+ 搜索框 + 「▸ 打开工作区 D:\wasily-work」在首行；
2. **b-dir**：进 `wasily-work` → 面包屑「wasily-work 已到根」，列表含「▸ ai-workbench / 目录」和带「1 B · 3 天前」「637.4 KB · 8 天前」的文件；
3. **c-search**：进到 `app` 搜 `ai_copilot` → 两条结果「文本 · 97.5 KB · 1 分钟前」「文本 · 10.7 KB · 2 分钟前」；
4. **d-read**：选中 → 路径自动填入 → 执行 → `file.read ok 14 ms`、99885 字节 / 1976 行 / 摘要，带来源芯片。

## 五、局限（照旧不粉饰）

1. 只有**名字过滤**，没有内容检索；记得内容不记得文件名的场景还得靠 `files.search`。
2. `sub` 的时间只在 `recent` 模式下是「几分钟前」，目录模式下同样是相对时间——对几个月前的文件会显示「137 天前」，不如直接给日期好读。
3. 目录模式一次最多 120 条（前端 limit），`app` 这种 183 条的大目录会被截断，没有分页也没有「还有 N 项」提示。
4. 搜索是每次输入都打一次接口（防抖 250 ms），大目录下连续打字仍会发多次请求；没有做请求取消，理论上存在旧响应覆盖新响应的竞争（已用「读取中」占位缓解，未根治）。
