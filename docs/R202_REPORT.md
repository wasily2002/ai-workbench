# R202：证据包 PDF 化与公证回执回填 —— P0 收口

> 对应 `docs/REMAINING_v2.md` P0 末条「证据包 PDF 化与公证回填」。
> 结论先行：**每个证据包现在自带一份「正本 PDF」**（`evidence-pack.pdf` 装进 zip 里），
> 页数 / 摘要 / 路径落库；公证或可信时间戳回执回填后**强制重排正一次**，
> 回执编号就直接印在正本第七节上。正本唯一输入是包内 `manifest.json` + 包自身摘要，
> 所以「正本与包同源」这件事是**可自证的**：PDF 上印的 manifest sha256 == 包里该文件的实际 sha256。

## 1. 为什么用 PyMuPDF，不引入 reportlab

| 方案 | 状况 | 结论 |
|---|---|---|
| reportlab / fpdf2 / weasyprint | 环境里都没装，C 盘长期只剩 3–4 GB | 不装新 wheel |
| playwright 打印 PDF | 要拉整套 Chromium 打印链路，起一次几秒、字体回退不可控 | 太重 |
| **PyMuPDF 2.3（已装，`fitz`）** | 自带排版 API + 可嵌入系统 TTF/OTF | 采纳 |

`app/pack_pdf.py` 是一个 ~180 行的极简竖排文档类（A4 595×842、边距 50、
游标 `y` 下移、`need()` 越界自动翻页，`title/h2/kv/para/footer` 五种块），
不追求通用排版能力，只保证「八节固定结构 + 页码 + 不串页」。

## 2. 正本结构（八节，固定顺序）

| 节 | 内容 | 为什么要这一节 |
|---|---|---|
| 零 | 完整性摘要：zip 包摘要 + manifest 摘要（各 4 行折行显示） | 让读者能自己复核「这份 PDF 对应哪个包」 |
| 一 | 交易门禁检查：合同存在 / 已签署 / 规则已确认 / 已实名 / 已支付，逐项 `√ 通过` 或 `× 未满足` + `n/5` 结论 | 一眼看出这单够不够做交易证据 |
| 二 | 合同：编号、哈希、签署方式与状态、签署时间、证书、时间戳令牌 | 合同是主证据 |
| 三 | 规则确认：规则版本 + 用户 + 确认时间 | 规则版本是「当时同意的是哪一版」的锚 |
| 四 | 实名校验：姓名（脱敏）、证件摘要、渠道单号、同意条款与时间 | 实名原文不落 PDF，只落摘要 |
| 五 | 支付流水：通道 / 金额 / 状态 / 单号 / 时间 | 和订单状态互相印证 |
| 六 | 合规快照与许可：快照存在性 + 效果许可 + 数据集许可（R202 新增） | 把「这个标的当时允许怎么用」钉进正本 |
| 七 | 公证 / 可信时间戳回执：机构、回执编号、回执哈希、回执时间 | 未回填时**明写**「尚未回填公证/时间戳回执」，不假装有 |
| 八 | 声明 + 生成时刻（UTC） | 说清正本是派生物、防篡改靠摘要与第三方回执 |

页脚统一：`证据包 PACK-000001 · 由 AI Workbench 生成 · 与包内 manifest 同源` + `第 N / M 页`。

## 3. 代码改动

### 3.1 新增

- `app/pack_pdf.py` —— 文档类 + `build(manifest, pack_id, zip_sha256, notary, out_path, manifest_sha256)`；
  字体惰性探测（`msyh.ttc → simhei.ttf → simsun.ttc → Deng.ttf`，都没有才退回内置 `china-s`），
  `save()` 里先 `subset_fonts()` 再存。
- `app/migrations/107_pack_pdf.sql` —— `compliance_packs` 增 `pdf_path / pdf_sha256 / pdf_pages /
  notary_provider / notary_receipt_path`（`notary_cert_no / notary_hash / notarized_at` 早已存在，复用）。

### 3.2 改 `app/compliance_api.py`

- `create_pack(..., with_pdf=True)`：**先落 zip → 生成正本 → 把 `evidence-pack.pdf` 追加进 zip →
  再算最终 zip 摘要写库**。顺序不可颠倒，否则「PDF 上印的 zip 摘要」会指向一个还没有 PDF 的包。
- manifest 增 `snapshot / effect_licenses / dataset_licenses` 三段（第六节的来源）。
- `POST /api/compliance/packs/{pid}/pdf`：`force` 重排。重排一律**先写 `.new.pdf` 再
  `os.replace`**；目标被占用落不下时，退到带时间戳的新文件名并把库里的 `pdf_path` 指过去。
- `GET /api/compliance/packs/{pid}/pdf`：FileResponse，库里没有就当场生成。
- `POST /api/compliance/packs/{pid}/notary`：写 provider / cert_no / receipt_hash / notarized_at /
  回执文件（`<PACK_DIR>/notary/`），写完**强制重排一次**；`GET .../notary` 回读。

### 3.3 改 `app/snapshot_api.py`（顺手收掉历史双结构）

`POST /api/compliance/packs/{order_id}/build` 原先自己拼一套 manifest（与 `compliance_api` 两套结构、
缺 `manifest.sha256.txt`），导致同一个订单能建出两个包、其中一个过不了校验。
现在一律**委托 `compliance_api.create_pack`**，返回兼容字段 `pack_id / zip_path / manifest_hash / pdf`。

### 3.4 改 `web/app.html`（合规页）

- 表格新增「正本 / 回执」列：`正本 2 页` 徽标、`回执 NOTARY-UI-0001` 徽标。
- 操作列：`正本 PDF`（`data-dl`，`window.open`）/ `重排复本`（`data-pdf`）/ `回执`（`data-notary`）/ `校验`。
- 行内回执表单 `#nk-row`：机构、回执编号、回执哈希、回执时间、保存。
- 底部说明：「正本是派生物……回填回执后必须重排一次，正本上才会出现回执编号。」

## 4. 实测

后端 `scripts/r202_be.py`（临时库 `D:\wbshots\r202ws`）：**16/16 PASS**

| 段 | 断言 | 实测 |
|---|---|---|
| A1–A4 | 造包带正本、zip 内含 `evidence-pack.pdf`、页数≥1、`pdf_sha256` 与落盘一致 | `pages=2`、`129 659 B` |
| B1–B3 | 首部标「证据包正本」、PDF 内 manifest 摘要 == 包内摘要、订单号/金额印在正本上 | 摘要 `6d3034c9…` 两边一致 |
| C1 | 未回填时明写「尚未回填」 | 命中 |
| D1–D4 | 回填 `中证司法链 / NOTARY-2026-0001` → 强制重排 → 正本出现机构与编号 → 不再出现「尚未回填」→ 库可查 | 全中 |
| E1–E2 | `GET /pdf` 200、下载字节与落盘一致 | `129 614 B` 一致 |
| F1–F2 | 未动过的包校验通过；改 zip 一个字节后 `hash_mismatch` | `valid=True` → `hash_mismatch` |

界面 `scripts/r202_ui.py`（临时库服务 8014）：**8/8 PASS，RESULT PASS**

造包 `pack=4 pages=2` → 合规页出现「正本 / 回执」入口 → 四个按钮渲染 → 正本按钮 `data-dl=4`
→ 回执表单展开 → 回填提示「回执已回填，正本重排 2 页」→ 表格出现 `NOTARY-UI-0001` 徽标 → 状态列显示正本页数。

体积与页数：A4 两页、**126.7 KB**（子集化后）。

真实库兼容（`GET /api/compliance/packs/1/pdf`，包 #1 是 R202 之前建的、库里没有 `pdf_path`）：
`200 application/pdf`、**122 659 B / 2 页 / 119.8 KB**，首行「证据包正本」命中——老包能当场补出正本，不用重建。
真实库已跑过 `107_pack_pdf.sql`（`apply_migrations` → `pending=[]`）。

## 5. 踩坑（都是实测撞出来的）

1. **`pymupdf.open()` 之后不 `close()`**：D 段重排时 `os.replace` 报
   `cannot remove file ... Permission denied`（Windows 文件被自己占着）。所有读写口一律
   `with`/显式 `close()`，渲染脚本同理。
2. **哈希被折行切断**：第一版把 sha256 按 8 字符一行切，行宽不够时又被 `_wrap` 二次切断，
   B2 断言 `PDF 内摘要 == 包内摘要` 直接失败。修法：**16 字符一行切 4 行**，且比较时两边都去空白。
3. **headless 里点「正本 PDF」拿不到页 URL**：Chromium 把 PDF 标签页立刻交给内置查看器/下载器并关闭，
   `wait_for_load_state` 抛 `TargetClosedError`、`page.url` 为空。修法：UI 断言改为**结构性验证**
   （`data-dl` 指向正确 pack），可达性由后端 E 段覆盖。
4. **内置 `china-s` 是等宽全角字体**：中文没问题，但数字与英文被按全角撑开，整页看起来「字间距被拉散」，
   第一版渲染出来就是这效果。修法：改用系统字体（微软雅黑优先），中英文各按自身宽度排。
5. **嵌入整份中文 TTF → 正本 12.4 MB**：`msyh.ttc` 是 19 MB 的字体集合，`insert_text(fontfile=…)`
   默认整份嵌入。修法：`save()` 前 `doc.subset_fonts()`，**12.4 MB → 126.7 KB**。
6. **✔ / ✘ 缺字形**：雅黑与黑体都没有 U+2714 / U+2718，排出来是「□」，验收一眼露馅。改 `√ / ×`。
7. **kv 折行跨页丢标签**：sha256 的 4 行值被页脚切成「下一页顶部几行没有标签的哈希」。
   修法：`kv` 的折行块（≤8 行）要么全留本页、要么整体挪页。
8. **h2 标题吊在页底**：第一版「四、实名校验」标题留在第 1 页底部、内容全在第 2 页。
   修法：`h2` 的 `need()` 预留「标题 + 两行正文」高度。

## 6. 还没做（边界，明确写清）

- **真实公证 / 可信时间戳供应商未接**：`POST .../notary` 现在接受人工回填（机构、编号、回执哈希、回执文件），
  没有对接任何公证处或时间戳服务（要凭据与付费账号）。
- **正本没有数字签名**：现在是「摘要自证 + 第三方回执」，不是 PDF 签名证书链。
- 真实库里的老包 #1（order 16，2026-12-19 由旧 `snapshot_api` 建）没有 `pdf_path`；
  `GET /pdf` 会当场补生成，但库里那条不主动重建。

## 7. 文件清单

新增

- `app/pack_pdf.py`
- `app/migrations/107_pack_pdf.sql`
- `scripts/r202_be.py`、`scripts/r202_ui.py`
- `docs/R202_REPORT.md`
- `docs/screenshots/r202-a-pack-pdf.png`（合规页：正本 2 页 + 操作列四按钮）
- `docs/screenshots/r202-b-notary-filled.png`（回填回执后的徽标与提示）
- `docs/screenshots/r202-c-pdf-page1.png`（正本第 1 页：零～三节）
- `docs/screenshots/r202-d-pdf-page2.png`（正本第 2 页：四～八节，含已回填回执）

修改

- `app/compliance_api.py`、`app/snapshot_api.py`、`web/app.html`
- `docs/REMAINING_v2.md`、`docs/ROADMAP_P0_P7.md`
