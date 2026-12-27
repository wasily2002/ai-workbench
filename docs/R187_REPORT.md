# R187 · 把真语料索引进库，顺手纠正上轮一个结论

> R186 的局限 1 写的是「中文 FTS 仍然弱」，并注明「分词问题还是库存太小，这轮分辨不出来」。这轮把它分辨清楚了。

## 一、先修语料，再谈分词

R186 收尾时文件库里有 11 份文件、11 个分块，其中 10 份是 demo 数据，每份只有 **40–130 字节**（就是「# 配额规则\n免费套餐 3 世界 / 500 分块。」这种一两行的占位内容）。在这个语料上测「台账/报价/工作台」搜不到，**根本没资格归因到分词**。

所以这轮先做数据：把仓库里**真实存在**的设计文档导入文件库。

- 来源：`D:\wasily-work\ai-workbench\docs\*.md`（173 份），只取 `≤ 220 KB` 的，**按体积从小往大**排，取前 40 份——先保覆盖面，不让一份大文档吃掉预算；
- 走已有的 `importer.import_file()`（落 blob、建设版本、建 chunks + fts），`source_type="manual"`；
- **幂等**：先读 `files.original_path` 集合，已存在的一律跳过。实测重复路径条目 **0 组**，本轮 40 份 **40/40** 都在库里；
- 脚本可复跑：`R187_MAX=40`（默认）继续导下一批，`R187_MAX=0` 只做探测不动数据。

结果：**库从 11 份 / 11 块 → 51 份 / 94 块**，新增 40 份 / 115 KB / 83 块。

## 二、结论：分词没坏，之前是库存太小

同一批词，导入前后对比（`chunks_fts` 直接计数）：

| 词 | R186（11 份 demo） | R187（51 份） |
|---|---|---|
| 台账 | 0 | **5 块 / 3 文件** |
| 报价 | 0 | **4 块 / 2 文件** |
| 客户 | 0 | **1 块 / 1 文件** |
| 工作台 | 0 | **20 块 / 13 文件** |
| 规则 | 1 块 | **23 块 / 15 文件** |
| 接口 | 1 块 | **36 块 / 21 文件** |
| 三分量 | — | **40 块 / 30 文件** |
| 验收 | — | **40 块 / 25 文件** |

**「中文 FTS 弱」是错的**，`tokenize_zh`（jieba）+ `build_match_query`（逐词加引号、OR 连接）在真语料上工作正常。之前的 0 命中只有一个原因：**库里没有任何一段文字含这些词**。

顺带把查询构造单独验了一遍，确认 `jieba.cut("客户") = ['客户']`、`build_match_query → '"客户"'`、`MATCH '"客户"'` 与裸 `MATCH '客户'` 结果一致（都是 1 块）——查询层没有多绕一层。

## 三、内容搜索现在给的是真实原件

之前搜到的全是「文件库副本 · 原件已不在盘上」。现在新增的 40 份 `original_path` 指向 `docs/` 下真实文件，内容搜索直接给**原件路径**：`mirrored=0 / skipped=0`。

实测「台账」→ `total=3`，第一条 `AI_ORGANIZE.md`（`D:\wasily-work\ai-workbench\docs\AI_ORGANIZE.md`），点选填入 → `file.read ok 13 ms`、4155 字节、70 行。demo 那 11 份仍走副本兜底（`mirrored=1`），两条路并存、互不干扰。

## 四、界面

`docs/screenshots/r187-{a-corpus,b-hit}.png`：

1. **a-corpus**：内容模式搜「台账」→ 面包屑「内容 · 在 3 个文件里命中「台账」」，三条全是**内容命中**（真实原件），带各自命中的片段；
2. **b-hit**：选中 `AI_ORGANIZE.md` → 执行 → `file.read ok 13 ms`、4155 字节、摘要。

## 五、回归

**金标未退化**：纯规则 18/20 = 90%、召回 17/20、带模型 20/20 = 100%（这轮没改路由与工具，只改数据）。

## 六、这轮动了数据，说清怎么退

导入是可撤销的，但**不会自动撤销**。需要退回原状时（`docs` 下的导入件按软删处理）：

```sql
UPDATE files SET deleted_at = datetime('now')
 WHERE source_type = 'manual'
   AND original_path LIKE '%ai-workbench\docs\%';
DELETE FROM chunks_fts WHERE chunk_id IN (
  SELECT c.id FROM chunks c JOIN files f ON f.id = c.file_id
   WHERE f.source_type = 'manual' AND f.original_path LIKE '%ai-workbench\docs\%');
DELETE FROM chunks WHERE file_id IN (
  SELECT id FROM files WHERE source_type = 'manual'
    AND original_path LIKE '%ai-workbench\docs\%');
```

blob 是内容寻址的共享仓库，**不要删**（可能被其他文件引用）。

## 七、局限（照旧不粉饰）

1. 只导了 40/173 份，剩下 133 份还没进库；`docs/` 之外的代码文件（`app/*.py`）也没导——语料仍不完整，搜不到的东西可能只是没进库。
2. `import_file()` 本身不去重（每次 INSERT 新行），幂等是我在脚本层做的；如果别处直接调 `import_file`，会产生同路径重复条目。
3. 导入后「文件」页会多 40 条记录，用户看到的文件库不再是原来的 11 份 demo——这是真实数据变化，不是界面 bug。
4. `主管`/`供应商`/`销售` 这类词仍可能 0 命中，原因同上：语料里没有，不代表检索坏了。这轮没做「搜不到时给出这个解释」的提示。
5. 副本目录（`_content/`）的清理策略仍然没有。
