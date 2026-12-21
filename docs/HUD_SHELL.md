# 工作台外壳（导航 / 入口 / 控制台）— R35 巡检与修复

这一轮不是加功能，是**把已经做出来的东西按"能不能交付"过一遍**：
一个真实用户从任何一页进来，能不能走遍所有功能、有没有一眼就露馅的小毛病。

## 1 怎么巡检的

自建无头 Chrome 巡检脚本（`%TEMP%\uni_audit.mjs`，CDP 直连，1592×809），
带 token 逐页打开 14 个 HUD 页面，每页等 6.5 s 后抓四类证据：

- `Runtime.exceptionThrown`（页面脚本抛错）
- `console.error`
- `Network.responseReceived` 里 status ≥ 400 的请求
- 页面结构：标题、正文长度、按钮数、`<a>` 数量、正文里是否出现「读取失败 / undefined / NaN / [object Object]」

## 2 巡检结果（修复前）

| 页面 | 导航链接数 | 异常 | 失败请求 |
|---|---|---|---|
| index | 7 | 0 | `/favicon.ico` **404** |
| copilot | 10 | 0 | — |
| evolve | 8 | 0 | — |
| files | 7 | 0 | — |
| indoor | 8 | 0 | — |
| micro | 7 | 0 | — |
| universe | 6 | 0 | — |
| universe3d | 10 | 0 | — |
| world | **2** | 0 | — |
| world3d | **1** | 0 | — |
| planet | 7 | 0 | — |
| market | **3** | 0 | — |
| plugins | 6 | 0 | — |
| control | 4 | 0 | `/api/pc/audit` **401** |

没有脚本异常是好事，但四件事说明"功能够了、产品没成"：

1. **入口不齐**：同样一个工作台，14 个页面各写一条 `<nav>`，链接数 1→10 不等。
   `world.html` / `world3d.html` 只有 2 条和 1 条，进了图书馆就回不去副驾；
   `market.html` 连星图都进不去。当前项样式还分三种（`active` / `on` / 无）。
2. **控制台的审计日志一直 401**：`hud/app.js` 只发 `X-LAN-Token`、且从不读 URL 里的 `?token=`，
   而新接口认 `Authorization: Bearer`。用户从带 token 的链接进来，页面能开、接口全红。
3. **控制台功能等于没交付**：`PC_CONTROL_ROOTS` 不配就整页「未加载」，用户看不到能访问什么、
   也不知道为什么被拒。
4. **图书馆的唯一标识重复**：所有租户的默认库都叫「我的图书馆」，切换器又拼了一次后缀，
   于是变成「我的图书馆 · 我的图书馆」，八个同名选项无从分辨。

## 3 修了什么

### 3.1 一条导航，全站共用（`hud/nav.js`）

- 页面里只留 `<nav id="hudNav"></nav><script src="nav.js" defer></script>`，顺序与样式由脚本统一给出：
  驾驶舱 / 星图 / 星图 3D / 我的星球 / 图书馆 / 副驾 / 室内 / 微观 / 文件 / 进化 +「更多」（工作台 / 插件 / 市场 / PC 控制）。
- 当前页用 `location.pathname` 判定，只有一种高亮样式（`#2f6bff` 下划线，无阴影无渐变）。
- 两种页面布局分别处理，不硬压画面：
  - **有贴顶固定层的全屏页**（星图 3D / 世界 3D / 我的星球）：把 `top:0` 的 `header/.topbar/.layer` 整体下移 44 px，画布尺寸不动；
  - **其余页面**（含 `overflow:hidden` 的满高页，如图书馆）：给 `body` 加 `padding-top:44px`，满高页同时 `height:calc(100vh - 44px)`。
- 首页原来那行重复的「AI Workbench · 驾驶舱」删掉了（导航已经带了品牌与位置）。

### 3.2 控制台开箱可用

- `app/pc_control.py`：`PC_CONTROL_ROOTS` 未配置时，默认只放开**本仓库目录**（不进 home、不碰整机），
  并暴露 `roots()`；要放开更多盘符仍必须显式设环境变量。
- 新增 `GET /api/pc/roots`：返回可访问根、是否来自默认值、允许的命令。
- 控制台页加载时先问根，把第一个根填进输入框并直接列出来，页面上写清「默认只放开本仓库目录；要放开更多盘符请设置 PC_CONTROL_ROOTS」。
- `hud/app.js`：从 `?token=` 读一次并落到 localStorage；同时发 `X-LAN-Token` 与 `Authorization: Bearer`（老接口、新接口都认）。
  这一条顺手把审计日志的 401 修掉了。

### 3.3 图书馆切换器

`worldLabel(w)`：名字、默认库标记、租户短号、可见性拼一次，名字本身就叫「我的图书馆」时不再重复追加后缀。
现在选项是「我的图书馆 · 7f786d」这种能分辨的形式。

### 3.4 favicon

`GET /favicon.ico` 返回内联 SVG（蓝黑底 + 四个蓝块），不再 404，也不额外落二进制文件。

## 4 修复后复测

同一套巡检脚本再跑一遍：

```
index       links=17  exc=0  cerr=0  bad=
copilot     links=15  exc=0  cerr=0  bad=
evolve      links=16  exc=0  cerr=0  bad=
files       links=15  exc=0  cerr=0  bad=
indoor      links=15  exc=0  cerr=0  bad=
micro       links=15  exc=0  cerr=0  bad=
universe    links=15  exc=0  cerr=0  bad=
universe3d  links=15  exc=0  cerr=0  bad=
world       links=17  exc=0  cerr=0  bad=
world3d     links=16  exc=0  cerr=0  bad=
planet      links=17  exc=0  cerr=0  bad=
market      links=15  exc=0  cerr=0  bad=
plugins     links=16  exc=0  cerr=0  bad=
control     links=15  exc=0  cerr=0  bad=
```

14 页导航条目一致（14 条 + 各页自身链接），零异常、零 console error、零失败请求。

截图：`docs/screenshots/r35-nav-index.png`、`r35-nav-u3d.png`、`r35-nav-w3d.png`、
`r35-nav-world.png`、`r35-control-roots.png`。

## 5 还剩的问题（按优先级，下一轮接着做）

| 优先级 | 问题 | 说明 |
|---|---|---|
| P0（R36 已修） | 文件编辑器缺删除 / 改名 / 移动 | 现在只能读一个、写一个，`files.html` 只有「打开 ↑」；真拿它当本机编辑器会立刻卡住 |
| P0（R36 已修） | `file.read` / `file.write` 槽位不认裸文件名 | 副驾说「读一下 README.md」，槽位只在「盘符路径或含分隔符带扩展名」时成立 |
| P1 | 编辑器无语法高亮、无 diff | 保存覆盖前看不到改了什么；至少要有"改前/改后"对照 |
| P1 | 卫星城的楼点不进室内场景 | 两套坐标（世界坐标 / 室内平面）没打通，点楼只会飞过去，进不去房间 |
| P1 | 副驾会话不持久 | 刷新即丢上下文，豆包式「历史会话」还没有 |
| P2 | 星图 2D / 星图 3D 是两套交互 | WASD/鼠标规则不完全一致，切换后手感断 |
| P2 | 移动端只有部分页面适配 | 室内 / 微观在 390 px 宽下按钮会挤 |
| P2 | 「更多」菜单只有 hover | 触屏上点不开；应支持 click 展开 |
| P3 | 空态文案仍是散的 | 每个页面的"还没有数据"各写一句，应该抽一套统一的下一步引导 |

## 6 验收

- 新增 `tests/test_hud_shell.py` 20 例：每页都必须挂统一导航、导航必须能走到每个功能页、
  `nav.js` 单源、favicon 不再是 404、`app.js` 从 URL 取 token 且发 Bearer、
  `/api/pc/roots` 根内可列 / 根外 403、图书馆切换器不再重复后缀。
- 全量 **317 passed**（R34 297 + 20）。

## R36 回填：P0 两条已修

| 原问题 | 现在的状态 |
|---|---|
| 文件编辑器缺删除 / 改名 / 移动 | `fs_edit.rename/move/delete/restore` + `POST /api/fs/{rename,move,delete,restore}`；删除是软删进 `~/.ai-workbench/filedelete/`，页面状态行可点「撤销」 |
| `file.read` / `file.write` 不认裸文件名 | `resolve_lenient`：纯文件名按名找、相对路径写错按尾巴回退、同名多处按「近/浅/新」排序，打平才报 `ambiguous`；槽位识别 `notes.md` 这类裸文件名 |

顺手在 P1 里拿掉一项：保存前有行级 diff（`+n/−n` 与逐行着色），见 `docs/FILE_EDIT.md` §9。剩下的 P1/P2/P3 不变：卫星城楼点不进室内、副驾会话不持久、2D/3D 手感、移动端、`find` 未建索引。
