# R92 报告：把「前端外壳」也变成可回归的数字

日期：2026-12-24 · 基线：`e04fe71`（R91）· 本轮提交后 HEAD 见 git log

## 0. 为什么换了一个方向

R91 的建议清单第一条是「检索专用编码器」。本轮开工前先做了一次全局自检，结论是
**检索那 24 条题已经被反复捕捞到边际收益接近 0**（R90 +3、R91 负结果），而
92 轮以来「页面能不能用」始终只有一条证据链：人肉点开看一眼截图。本地工作台要交付
给资方/客户，第一眼看到的不是召回率，是**页面在手机上会不会横向滚动、面板会不会
一片空白、控制台会不会报 500**。

所以本轮把前端外壳做成可回归的：`scripts/r92_audit.py`，17 个 HUD 页 × 2 个视口
（桌面 1440×900 / 手机 390×844），用真实无头 Chrome（CDP）逐个加载，采集
JS 异常、console error、4xx/5xx 请求、横向溢出元凶、首屏文本量，输出
`eval/results/r92-audit.json` 并以退出码判定。

## 1. 首轮自检：29/34 干净，5 处问题（2 处是口径误报）

| 视口 | 页面 | 症状 | 性质 |
|---|---|---|---|
| 两个视口 | 意识体 | `GET /api/revrelay/stats` → **500** | 真 bug |
| 桌面 | 驾驶舱 | — | 干净 |
| 手机 | 驾驶舱 | 整页 390 → **585**（+195px） | 真 bug |
| 手机 | 副驾 | 整页 390 → **534**（+144px） | 真 bug |
| 手机 | 控制台 | 整页 +27px | 真 bug（同根因） |
| 桌面/手机 | 行星 | scrollWidth +384 | **误报**（抽屉 `translateX` 移出屏 + `overflow:hidden`） |
| 桌面 | 群聊 | scrollWidth +311 | **误报**（右栏 `translateX(101%)` + `body{overflow:hidden}`） |

### 1.1 真 bug 一：库停在 102，接口 500，而界面只显示一个没人追问的数字

```
sqlite3.OperationalError: no such table: relay_events
  app/revrelay.py:144 in stats  ← /api/revrelay/stats
```

现场：代码已到迁移 **103**，本机 `metadata.db` 停在 **102**。三件事叠在一起才让这个
问题一直没被发现：

1. **没有任何东西在启动时检查库版本。** 本地单用户、一台机器一个 `metadata.db`，
   没有 DBA，也没有人会记得先 `python -m scripts.migrate`。
2. **失败形态是「某块面板空了」，不是「迁移没跑」。** 缺表抛 `no such table`，
   接口回 500，前端把 catch 一吞，页面上就是一块空白。
3. **`/api/health` 的 `schema_versions` 会误导人。** 它是
   `SELECT COUNT(*) FROM schema_migrations` = 行数。库里缺 052 号文件，于是
   「102 行」和「103 号」两个数字并存——看到 102 的人只会以为一切正常。

修复（`app/schema_guard.py`，新文件）：

* `status()` 只读：已应用集合、待应用集合、`version`（最大号）、`lag`。
* `ensure()`：启动时把待应用的迁移补上（幂等、失败不抛、`WORKBENCH_AUTOMIGRATE=0` 可关）。
* `health_fields()`：`/api/health` 新增 `schema_ok / schema_version / schema_applied /
  schema_expected / schema_pending`，并且在 `pending` 非空时写进 `degraded_reasons`
  （`schema_pending:103`）——降级必须自己说出来。
* `lifespan` 第一件事就是 `schema_guard.ensure()`，实测日志：
  `schema 自动补迁移：103 → v103`。
* 端点侧不再靠「库一定是新的」活着：`revrelay.stats()/head()/cursor_get()`
  缺表时返回 `ready:false` + 零值 + 原因，而不是 500。
* 验收矩阵第 2 项口径从「行数 == 文件数」（本来就飘红）改成
  **`schema_pending == [] and schema_ok`**。

复测：`/api/health` → `schema_ok:true, schema_version:"103", schema_pending:[]`；
`/api/revrelay/stats` → `{events:0, head:0, keep:5000, ready:true, role:"off"}`。

### 1.2 真 bug 二：手机上整页被内容撑宽（驾驶舱 585 / 副驾 534）

驾驶舱的元凶是**一张 6 列表格的 min-content**：

```
<div class="wrap grid">          /* grid，单列，但列宽 auto */
  <div class="card"><table>…世界/可见性/文件/体积/成员/账本…</table></div>
```

`.grid` 的隐式列宽是 `auto`，等于该列所有子项的 **min-content 最大值**；表格的
min-content 由不换行的表头与等宽数字决定 → 整列被撑到 565px，把 `body` 也撑到
585px。用户在 390 的手机上看到的是：整页可以左右拖，右上角的「刷新/暂停」跑到屏幕外。

修复（`hud/app.css`，一处生效全站）：

```css
.wrap.grid { grid-template-columns: minmax(0, 1fr); }  /* 列宽不许被内容顶开 */
.grid > * { min-width: 0; }
body { overflow-wrap: anywhere; }                      /* 长串（URL/哈希）不许撑宽 */
@media (max-width: 900px) {
  .card { overflow-x: auto; }                          /* 宽表格在卡片里自己横滚 */
  .card table { min-width: 100%; }
  .row.between { flex-wrap: wrap; }
  .wrap { padding: 14px; } .top { padding: 10px 12px; flex-wrap: wrap; }
}
```

副驾是另一类：顶栏不换行，模型徽标 `white-space:nowrap` 宽 299px，
`header{height:52px;display:flex}` 硬撑成 534px。修复（`hud/copilot.html` 的
≤860px 媒体查询内）：`header` 允许换行、品牌名 `ellipsis`、徽标
`max-width:min(54vw,240px)` + 省略号。控制台的 +27px 与驾驶舱同根因，随
`.grid>*{min-width:0}` 一起消失。

### 1.3 两处误报，以及被它们逼出来的口径

行星的详情抽屉是 `transform:translateX(calc(100% + 24px))` 藏在右侧、群聊右栏是
`translateX(101%)`；两者页面本身 `overflow:hidden`。**用户既看不到也滚不到**，但
`documentElement.scrollWidth` 照样把它们的宽度算进去。第一版审计因此报了 384/311，
差点让我去改一个不存在的 bug。

最终口径（写进脚本注释与报告，下一轮不再重复踩）：

* `html` 或 `body` 任一 `overflow-x:hidden` → 溢出被裁掉，记为 `clipped`，不算问题；
* `transform !== 'none'` 的元素不进「元凶列表」（抽屉/滑入面板移出屏是设计）；
* 其余条件不变。

复测：**34/34 干净，退出码 0**。

## 2. 本轮交付

| 文件 | 说明 |
|---|---|
| `app/schema_guard.py` | 新增：`status()/ensure()/health_fields()` |
| `app/main.py` | lifespan 首步自动补迁移；`/api/health` 增 5 个 schema 字段并进 `degraded_reasons` |
| `app/revrelay.py` | `stats()/head()/cursor_get()` 缺表容错，统计返回 `ready` |
| `hud/app.css` | 栅格 `minmax(0,1fr)`、`min-width:0`、窄屏卡片横滚、换行与 padding |
| `hud/copilot.html` | ≤860px：顶栏换行、品牌名与模型徽标省略号 |
| `scripts/r92_audit.py` | 新增：页面级可商用自检（17 页 × 2 视口，退出码判定） |
| `scripts/acceptance_matrix.py` | 第 2 项改用 `schema_pending/schema_ok` 口径 |
| `eval/results/r92-audit.json` | 本轮最终结果（34/34 干净，含每页指标） |
| `tests/test_r92_schema_guard.py` | 9 条：状态/落后/自动补/开关/health 字段/降级原因/缺表容错 |
| `docs/screenshots/r92-*.png` | 手机 390 的驾驶舱与副驾 |
| 论文 v2.7 | 新增第 6.19 节 |

全量测试：**877 passed**（R91 868 + 本轮 9）。

## 3. 这一轮暴露的更深的问题

1. **「自检」在 92 轮里一直是后端的特权。** pytest 129 个文件覆盖业务，前端只有
   截图。本轮补上的是最小集（加载 + 溢出 + 报错），交互（点按、滚动、表单、断网）
   仍然没有自动化——移动端真正的坑通常在交互里，不在首屏。
2. **降级信号不成体系。** `degraded_reasons` 之前只有 `tasks_running` 与配额告警，
   现在多了 schema；但「中继没配」「模型未加载」「检索语料未建索引」这些同样是
   降级，各自散在页面上，没有统一出口。
3. **每个页面各写一套外壳。** 副驾、群聊、意识体、进化各自定义 `header`，同一个
   手机断点要修四次（本轮就修了两次）。外壳应当收敛成一份 `hud/shell.css`。
4. **迁移号缺号（052）**：`schema_migrations` 不是连续序列这件事本身没问题，但
   任何拿「行数」当「版本」的地方都会错。已在本轮把唯一一处改掉。

## 4. 下一轮建议（按价值排序）

1. **把 `r92_audit.py` 接进一键验收并扩视口**：加 320（iPhone SE 一代）与 768（竖屏
   平板），并把「34/34 干净」写成验收矩阵第 26 项，让回归自动拦住。
2. **交互级自检**：登录态过期时的跳转、抽屉开关、发送消息的一次完整往返、
   断网时的提示文案——这些才是「商用交互」的真实体感，静态渲染看不出来。
3. **外壳收敛**：抽出 `hud/shell.css`（顶栏/侧栏/断点/焦点态），把 4 个页面各写一套
   的 header 合并；顺带统一 44px 可点区域与键盘焦点可见。
4. **降级信号统一出口**：`/api/health` 之外再给一个 `/api/selfcheck`，把 schema、
   中继、模型、语料索引、后台任务五类降级摊平，驾驶舱一张卡直读。
5. **检索专用编码器**（R91 遗留，唯一被反复证实又反复推迟的路）：本机离线蒸馏小模型，
   先量命中率与延迟，达不到判据默认关闭。
6. 论文形态确认（语言 / 会议或期刊 / 篇幅）——v2.7 仍是中文技术报告形态。
