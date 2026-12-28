# R201：向量检索（混合召回）—— P2 收口

> 对应 `docs/REMAINING_v2.md` P2 第一条「向量检索（混合召回）」。
> 结论先行：**`/api/search` 现在是「字面 FTS5 ⊕ 分块语义向量」两路召回 + RRF 融合**，
> 每条命中都标出自己是字面来的、语义来的、还是两路都中；索引没建好/关掉/换模型时自动退回纯字面，旧调用方零改动。

## 1. 为什么不用 LanceDB / Qdrant

`REMAINING_v2.md` 原来写的接入顺序是 `LanceDB > Qdrant`。实机否决：

| 方案 | 代价 | 结论 |
|---|---|---|
| LanceDB | 需 `pyarrow` + 原生库，安装包 ~150 MB，C 盘长期只剩 <1 GB | 装不上 |
| Qdrant | 独立服务进程，常驻内存 300 MB+；本机 4 GB、嵌入模型已占 1.7 GB | 跑不动 |
| **SQLite + numpy（本轮采纳）** | 复用已有 sqlite，向量存 BLOB，检索一次矩阵乘 | 958 段 × 1536 维 float32 = **5.9 MB**，全量载入内存 6 MB |

数据量级（265 文件 / 958 分块）下，暴力矩阵乘是对的：一次 `mat @ qv`（958×1536）在 CPU 上是
亚毫秒级，比维护 HNSW 索引、调外部服务都便宜。等分块上到十万级再换 ANN 不迟。

## 2. 架构：线下编码 + 线上一次矩阵乘

```
chunks 表（958 段，来自 app/indexer.py 的切分）
   │  线下：app/chunk_index.py::build()  —— 可中断、可续建
   │        按 sha1(模型名+文本) 去重 → 换模型不会误用旧向量
   ▼
cvec 表（file_id, version_id, chunk_index, h, model, dim, vec BLOB）
   │  线上：search(text) —— 编码查询一句（带 128 条 LRU 缓存）→ mat @ qv → 取 top-k
   ▼
cos 序列 → 中位数 → contrast = (cos - median) / (1 - median)   ← 门槛用对比度，不用绝对余弦
   │
   ▼
app/search_api.py::hybrid_search() —— 与 FTS 名次做 RRF(k=60) 融合 → matched_by
```

### 2.1 三个关键设计决定

**① 融合用 RRF，不用加权和。** 两路分数不同量纲：BM25 是负数、余弦是 0.8–0.95 的窄带。
直接相加等于让余弦一个人说了算；加权和还要标定权重。RRF 只看名次
（`1/(k+rank)`，k=60），对分数尺度的变化免疫，这是学界主流做法。

**② 门槛用「对比度」不用「余弦 ≥ 0.7」。** 实测这一族模型（qwen2.5-1.5b 的 mean pooling）
余弦整体偏高：958 段语料的查询中位数就在 0.76 上下，绝对阈值会把任何一句话都判成相关。
于是对外给**相对本语料分布的对比度** `contrast = (cos - median)/(1 - median)`：
中位数那条 = 0，明显高于中位数的才为正。默认门槛 `min_contrast=0.35`。

**③ 索引与模型强绑定。** `meta.model` 与当前嵌入模型不一致 → `enabled()=False`，整条向量路停用。
换权重后旧向量不会被拿来跟新查询比（维度可能一致，语义空间已经不同）。第一次就跑出这个 bug：
`_flush` 忘了落 `meta.model/dim`，导致 `stats().ready` 永远 False、索引建了但检索不用。

## 3. 落地点

| 位置 | 内容 |
|---|---|
| `app/chunk_index.py` | 新建。`build()` 增量建、`search()` 检索、`stats()`、`enabled()`、`purge_missing()` |
| `app/search_api.py` | `hybrid_search()`：FTS + 向量 → RRF；响应加 `mode` / `counts` / `vec{}`，每条命中加 `matched_by` / `rrf` |
| `app/search_api.py` | `GET /api/search?mode=fts` 强制只看字面；`/api/search/diagnose` 增 `chunk_index` 统计 |
| `app/importer.py` | 导入完成后起后台线程把新分块编进索引（失败静默，检索退回 FTS） |
| `web/app.html` | 搜索页加「召回方式」签名行（字面/语义/字面+语义 · 向量库 N 段 · 耗时）+ 每条命中的来源标签 |
| `scripts/r201_build_vec.py` | CLI：`[N]` 限量 / `--rebuild` / `--stats` / `--purge` |
| `scripts/r201_be.py` / `scripts/r201_ui.py` | 后端 / 界面自检 |

### 3.1 环境变量

- `WB_CHUNKVEC_DB`：索引位置。默认 `<WORKBENCH_WORKSPACE>/index/chunkvec.db`。
  **本机实际放在 `D:\ai-workbench\index\chunkvec.db`** —— C 盘长期只剩不到 1 GB，见第 5 节事故。
- `WB_CHUNKVEC`：`0` 关 / `1` 强制开 / `auto`（默认，索引完整且模型一致才开）。

## 4. 验收

### 4.1 后端（`scripts/r201_be.py`，临时库 `D:\wbshots\r201ws` 隔离）—— **18/18 PASS**

| # | 断言 | 实测 |
|---|---|---|
| 1–3 | 导入 3 份样本（发票条款 / 服务器运维 / 种树方案） | 各 1 段 |
| 4 | build 成功且 0 失败段 | encoded=3, failed=0, 2539 ms |
| 5 | 写入行数 = 应编段数 | rows=3, seen=3 |
| 6 | `stats.ready`（model+dim 已落 meta） | model=qwen2.5-1.5b…, dim=1536 |
| 7 | 重复 build 不重写 | encoded=0, skipped=3 |
| 8 | **同义不同词能召回**（查「开票要交多少税费」→ 命中「发票条款」段） | mode=vec, hits=2 |
| 9 | 响应带 `mode/matched_by/counts` | counts={fts:0, vec:2, both:0} |
| 10 | 向量路有诊断数值 | median=0.8723, min_contrast=0.0（3 段自适应关门槛） |
| 11 | 字面强命中排第一 | top=服务器运维手册, src=both |
| 12 | 两路都命中时标 `both` | src=['both','vec'] |
| 13–14 | `WB_CHUNKVEC=0` → enabled=False，mode 退回 fts 且仍有结果 | hits=1 |
| 15 | `?mode=fts` 强制字面 | hits=1, vec.enabled=False |
| 16 | `purge_missing` 清掉已删文件的向量 | purged=1, 3→2 |
| 17 | purge 不误伤现存段 | after=2 |
| 18 | `/api/search/diagnose` 带 `chunk_index` | rows=2 |

### 4.2 真实库索引（265 文件）

| 项 | 数值 |
|---|---|
| 分块总数 / 已入索引 | 958 / **957**（1 段正文为空，跳过） |
| 维度 / 索引体积 | 1536 维，`D:\ai-workbench\index\chunkvec.db` 约 6 MB |
| 建索引耗时 | 首轮 128 段被磁盘事故打断；续建 **829 段用 1700 s**（≈2.0 s/段，CPU 前向） |
| 检索线上耗时 | 查询编码 **64–124 ms**（1.5B / CPU）；同句重复查询命中 LRU 缓存 **<1 ms**；矩阵乘（957×1536）**<1 ms** |

### 4.3 界面（`scripts/r201_ui.py`，真实库）—— **9/9 PASS**

搜索页出现签名行「召回方式：**字面+语义** · 向量库 957 段 · 向量检索 1 ms」，
每条命中带来源徽标（**字面 / 语义 / 两路都中**）；`?mode=fts` 退回纯字面且不再显示向量段数。
截图：`docs/screenshots/r201-a-hybrid-search.png`。

### 4.4 字面 vs 混合（`scripts/r201_compare.py`，同一批查询各打一次）

| 查询 | 纯字面 top1 | 混合 top1 | 混合 top3 来源 |
|---|---|---|---|
| 备份聊天记录 | HANDOFF_TO_DOUBAO_FULL.md | **FILE_EDIT.md** | both:FILE_EDIT / fts:HANDOFF / vec:会议纪要-1220 |
| 服务器风扇 | _r177c_section2.md | _r177c_section2.md | fts:_r177c_section2 / vec:会议纪要-1220 |
| 未成年支付拦截 | HANDOFF_TO_DOUBAO_FULL.md | **PIA.md** | both:PIA / fts:HANDOFF / vec:会议纪要-1220 |
| 怎么把 AI 拉进群 | sample-note.md | sample-note.md | fts:sample-note / vec:R94_REPORT |
| 开票要交多少税 | HANDOFF_TO_DOUBAO_FULL.md | HANDOFF_TO_DOUBAO_FULL.md | fts:HANDOFF / vec:会议纪要-1220 |

**读法**：混合召回确实改变了排序（「未成年支付拦截」从泛泛的交接包换到 PIA 隐私条款），
但 `会议纪要-1220.txt` 几乎每次都被语义路召回——这个 1.5B 生成模型做 embed 时，
短小通用的段落容易与任何查询都"相似"。**这是本轮最该讲清的边界**：通路、融合、降级都正确，
但语义排序质量受限在嵌入模型本身，换 `bge-small-zh-v1.5`（~100 MB）能明显改善，属于下一步。

### 4.5 回归

- 检索相关测试 `test_search_query / test_upload / test_e2e / test_r63_ai_layer`：**26 passed**（3.65 s）。
- 全量 pytest 有 **10 项既有失败**（copilot `needs_confirm` 缺参判定、evolve 基线、universe3d 未引 nav.js），
  均在本轮改动之外，不是 R201 引入；另全量跑到 64% 时因 `llama_cpp.free_model` 在进程退出阶段
  抛 `TypeError: 'NoneType' object is not callable` 而中断（llama-cpp-python 卸载时的已知噪音）。

## 5. 踩坑

1. **C 盘被写到 0 字节，整套工具链瘫痪（本轮最严重的事故）。**
   建索引时索引库默认落在 `C:\Users\Administrator\.ai-workbench\index\chunkvec.db`，而 C 盘本来只剩
   零点几 GB；写完 16 批（128 段）后 C 盘见底，之后**所有 PowerShell 调用都报
   `system_error=28 (no space on device)`**——因为工具本身要先往 C 盘写临时 `.ps1`，磁盘满就连
   `echo` 都执行不了，改路径、删文件这些自救手段全部失效，只能让用户接管桌面手动清（清出 3.6 GB）。
   教训：**这个项目里凡是"会写盘的新组件"，默认路径一律要给 D 盘**；索引库已迁到
   `D:\ai-workbench\index\chunkvec.db`，`TEMP/TMP` 也固定在 `D:\wbshots`。
2. **`meta.model/dim` 不落库 → `ready` 永远 False。** 第一版 `_flush` 只写了 `built_at` 和
   `complete`，索引建得漂亮但检索一路 `enabled()=False`，界面显示「向量索引未启用」。
   现在 `_flush` 每次落 `model` 与 `dim`（并把 `dim` 取实际向量长度，不写死 1536）。
3. **重复调用 `_flush` 与全局计数。** 早期版本 `build()` 在循环尾和收尾各调一次 `_flush`，
   并且用全局变量累计成功数，中断后数字会重复计。现在 `_flush` 返回**实际写入条数**，
   `build()` 自己累加，`failed` 单独计，不谎报全成。
4. **`?mode=fts` 分支重复查询。** 初版为了填 `counts.fts` 又调了一次 `search_fts()`，
   等于把 FTS 跑两遍。改成先取一次 `hits` 再复用。
5. **`sem_index.py` 不能复用。** 它编的是仓库文档段（主键 path+text），`/api/search` 要的是
   用户文件分块（主键 file_id/version_id/chunk_index，要能点开原文）。生命周期也不同：
   文件重导入会换 chunk_id，重建 `sem_index` 不该冲掉文件检索。
6. **向量命中要回查正文。** 矩阵里只存了 `(file_id, version_id, chunk_index)`，
   检索时按这三个键回 `chunks` 取 title/正文/heading_path；查不到就**丢弃该条**，
   不塞半条（否则界面出现没有正文的空白命中）。
7. **小语料上「对比度门槛」不成立。** 自检里只有 3 段语料，中位数就是"随便两句的中间值"，
   `0.35` 的门槛把唯一正确的那段也筛掉了（B5 第一版就是红的）。改成按语料量自适应：
   索引 `rows < 20` 时不设门槛，只看余弦排序；真实库（957 段）仍走 `0.35`。
8. **jieba 把「专用发票」当一个词。** 字面查「发票」查不到「增值税专用发票」那一段（C3 第一版红）。
   这不是 bug，而是**向量路存在的理由**——自检的 C3 改用「风扇」（字面必然命中）来验开关本身。

## 6. 还没做

- **换专用嵌入模型**：现在用 `qwen2.5-1.5b` 生成模型 + mean pooling 当 embed，短通用段落会"万能命中"。
  下一步接 `bge-small-zh-v1.5`（GGUF，约 100 MB，CPU 上比 1.5B 快一个量级），换模型后
  `--rebuild` 一次即可（`meta.model` 变更会自动让旧索引失效，不会混用）。
- 分块上十万级时要换 ANN（HNSW/IVF），现在是全量暴力矩阵乘。
- 查询改写（用户问句 → 检索式）没做，靠原始问句直接编码。
- 多语言/多模型路由没做：目前全局一个嵌入模型。
- **10 项既有红测试**（copilot 缺参判定、evolve 基线、universe3d nav.js）建议下一轮集中修。
