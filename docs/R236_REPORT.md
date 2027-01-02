# R236 · 工作台主页屏改成「点自己的飞船才展开」，顺手修掉底部提示条压住面板

两条都是用户对宇宙页的原话：

1. **「这个应该是点击我自己的飞船才显示，默认不显示，第二张图片都被遮挡住了」**
   —— 「工作台主页」那块屏（`hud/worldsite.js`，R174 的产物）一进宇宙页就挂在相机右前方 3.6 m 处，
   自动显示、挡住航线；用户要的是**默认收起，点自己的船才展开**。
2. 截图 2 里「任务」「观测模式」两个面板都被底部提示条（WASD 那条）切了一块，字读不全。

---

## 1 屏改成「点自己的船才展开」

| 行为 | 之前 | 现在 |
|---|---|---|
| 进页面 | 自动显示（挂在相机右前 3.6 m） | **收起**（`grp.visible = false`） |
| 展开 | — | **左键点自己的飞船**（再点一次收起） |
| 键盘 | `Alt+Shift+H` 切换 | 保留 |
| 发现性 | 屏一直在，不用发现 | 收起时屏幕下方留一句「点自己的飞船 · 展开工作台主页屏」，**开过一次就撤掉**（`sessionStorage.wbSiteSeen`） |
| 点卡片 | 打开工作台主页窗体（`WBWin.open`） | 不变（展开后才响应） |

实现要点（`hud/worldsite.js`）：

- `shipGroup` 不在 `targets` 里，主场景的 `pick()` 打不到自己的船，所以这里**自己发一条射线**打到 `U.shipGroup()` 上；
  只认实体网格（`isMesh`），尾焰/光晕是 `Sprite`，不该算「点到船」。
- `__uni3d.shipGroup` 是 **getter**（`shipGroup: () => shipGroup`），不是网格本身 —— 直接当网格用会报
  `t.updateWorldMatrix is not a function`（本轮踩到，见 §4）。
- 相机拉远时船只有二十几个像素，逐网格射线太苛刻：射线没打中时，再把船的外接框投影到屏幕、留 35%/18 px 余量兜一层；
  船在相机后面或贴到眼前（包围框铺满半屏）时这条兜底直接放弃，免得吞掉别人的点击。
- 点到船 → `toggle()`；点到屏 → `openHome()`；`body.surface-mode`（落到地面）时整体不接管点击。
- 验收出口：`window.WBSite = {toggle, isShown, openHome, overShip(x, y)}`。

## 2 底部提示条不再压住两个面板

`.hint` 原来是 `left:330px; right:220px`，而「观测模式」（`.lodtip`）是 `right:218px; width:262px` ——
两边右边界撞在一起，提示条的右 258 px 一直藏在观测模式面板底下，左端又贴着「任务」卡。

改成 `left:340px; right:500px`（＝观测模式左缘 480 之外再留 20 px），两个面板的矩形与提示条**零重叠**；
宽度放不下时提示条自然折成两行，不再被截断。

---

## 3 取证（`scripts/r236_site_screen.py`，9/9 ALL PASS，1500×1000）

| # | 判据 | 实测 |
|---|---|---|
| 1 | 进页面默认收起 | `isShown=false`，屏的格格 `visible=false` |
| 2 | 提示条与「任务」零重叠 | overlap = 0（hint x 548–1000，missions 224–524） |
| 3 | 提示条与「观测模式」零重叠 | overlap = 0（lodtip 1020–1282） |
| 4 | 提示条整句读得全 | `WASD 推进 · Shift 加力 · … · G 我的游戏` |
| 5 | **点自己的飞船 → 屏展开** | 屏幕坐标 (750, 503) 真派发一次点击 → `isShown=true` |
| 6 | 展开后那句提示自动撤掉 | `#siteScreenHint` display=none |
| 7 | 再点一次自己的船 → 收起 | `isShown=false` |
| 8 | 点空白处不误展开 | (300,500) 点击后仍收起 |
| 9 | 展开后点卡片仍开主页 | `.wbframe/iframe` 出现，屏仍展开 |
| 10 | 无 JS 报错 | `[]` |

截图：`docs/screenshots/r236-a-default-hidden.png`（默认：只有船和 HUD，屏不在）、
`r236-b-click-ship.png`（点船后展开）、`r236-c-opened-home.png`（点卡片打开主页窗体）。
明细：`docs/screenshots/r236-selftest.txt`。

回归：`pytest -k "chain or mail or addr or site"` **38 passed**。R226 追尾跟转、R227 游戏入口都走键盘与
`pick()`，本轮没动那两条路径。

---

## 4 踩到的坑

1. **`__uni3d.shipGroup` 是函数不是网格**。页面里同时存在 `shipGroup: () => shipGroup` 这个 getter，
   我给导出对象加的裸 `shipGroup` 被后面的定义覆盖，取证脚本 `Box3().setFromObject()` 直接抛
   `t.updateWorldMatrix is not a function`。后来改成 `shipOf(U)` 同时兼容两种形态，并撤掉自己加的那行。
2. **Sprite 不能算「点到船」**：尾焰光晕的 sprite 比船体大得多，按 `intersectObject(..., true)` 全算会让
   船周围一大圈都变成「点船」，所以只认 `isMesh`。
3. **包围框兜底要有边界**：相机贴到船头时包围框会铺满半个屏，必须加「船在相机前方」和「框别超过 1.3 NDC」两道闸。

---

## 5 未决

- 屏仍是**相机相对固定位**（右前 3.6 m、偏右偏下），换窗口比例时位置会跟着变；要完全避免压住别的 HUD，
  得改成「贴船尾上方」的世界坐标挂点。
- 屏只有一张静态画（标题/地址/按钮），没有缩略预览；点开才是真主页。
- 别人的世界里这块屏现在也默认收起，访客要自己点船才知道有主页 —— 是否按「是否本人」分开显示还没定。
