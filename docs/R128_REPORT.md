# R128 报告：星系图（坐船选星球飞过去）

用户原话：「可以实现坐飞船飞出自己的星球到太空飞行访问其他的星球……可以在自己的星球飞，也可以飞出自己的星球在星际间穿梭。」

R127 之前只有一张**航线列表**：能看到"我的图书馆 4.2 万km"，但不知道自己朝哪，每次跃迁都是盲跳。
本轮补的是**俯视极坐标星系图**（`#routeMap`），列表保留在下面当补充。

主文件：`hud/universe3d.html`（572,469 字符，语法门 `bad blocks: 0`）。

---

## 一、做了什么

### 1. `drawRoute()` —— 星系图渲染

- 坐标：以 `ship.x/z` 为中心做极坐标。屏幕 `+x → 右`、`+z → 下`（俯视图惯例）。
- 半径：`RPIX * sqrt(d / maxD) * 0.96`。**必须开方压缩**——星系尺度差几十倍，线性映射会把近处全挤在圆心（一个点叠一团）。
- 图层顺序：按距离**由远到近**画，近的画在上层，免得被远处盖住。
- 三种符号：
  - `●` 行星（半径 4 / 气态行星 5）
  - `◎` 我的星球（半径 6，带锁定环）
  - `■` 空间站（6×6 方块，暖色 `#b07a3e`）
- 网格：3 圈等距环 + 十字；中心画自己的三角朝向标。
- 名字：**只给锁定目标 + 最近三颗**，超过 6 字截断加 `…`，坐标夹在画布内（`Math.max(4, Math.min(W-4, …))`）——上一版 8 个字直接顶出右边界被裁成「公共测试 (fo」。
- 底部读数：`已锁定 X · 12.7 万km · 外圈 ≈ 12.7 万km`，第二行是符号图例（图例**不画在画布上**，会压到边缘星点）。

### 2. `bindRouteMap()` —— 点图锁定

canvas 用 `width:100%` 铺满面板，所以点击坐标必须按 `getBoundingClientRect` 换算回画布像素：

```js
const px = (e.clientX - r.left) * (cv.width / r.width);
```

命中阈值 16 px，取最近的一个；`lockTarget(t)` 后立即 `renderRoute()` 重画。没点中给一句 toast，不静默失败。

### 3. 面板结构改成三段

`星系图`（画布 + 读数）→ `由近到远`（原来的列表，同名加 ①②③）→ `当前`（锁定项 + 跃迁按钮）。

调试出口：`window.__wbRouteHits()` 返回图上每个点的画布坐标，取证脚本据此**派发真实 click**，而不是绕过 UI 直接调 `lock()`。

---

## 二、取证

脚本：`scripts/r128_map.py`（CDP 9441+；`--port` 是调试端口，服务仍是 8010）

```
hits: {"n":15,"names":["我的图书馆","存在图（公共）","n_b","公共测试"]}
click: 我的图书馆
now: 锁定：我的图书馆 · 按 F 跃迁（25 能量，现有 100）
exceptions: []
```

- `hits.n = 15`：图上确实落了 15 个目标（13 星体 + 2 空间站）。
- `click` 走的是 canvas 真实点击派发 → 命中判定 → `lockTarget`，`#routeNow` 文本随之变化，说明**图与锁定状态是同一份数据**。

| 截图 | 读到的 |
|---|---|
| `docs/screenshots/r128-galaxy-map.png` | 抽屉整屏：星系图 + 列表 + 当前；HUD 已让位 |
| `docs/screenshots/r128-galaxy-locked.png` | 点中后：白圈高亮 + 连线到中心 + 名字 + 读数 |

---

## 三、验收命令

```powershell
cd D:\wasily-work\ai-workbench
& ".venv\Scripts\python.exe" scripts\r115_syntax.py            # bad blocks: 0
$env:TEMP='D:\wbshots\tmp'; $env:TMP='D:\wbshots\tmp'; $env:WB_SHOT_DIR='D:\wbshots'
& ".venv\Scripts\python.exe" scripts\r128_map.py --port 9441   # exceptions: []
```

人工：轨道档按 `M` → 看星系图 → 点任意一颗 → 底部出现「已锁定 X」→ 按 `F` 跃迁。

---

## 四、已知问题 / 下一轮

1. **图上不能旋转**：现在是静态俯视，飞船朝上固定为画布上方。飞行档里人是可以转向的，图不跟着转，"左舷/右舷"仍然要自己换算。下一轮把船的 yaw 画进图（中心三角已随 `cam.yaw` 预留位置，但未接）。
2. **没有轨道线/行星轨道环**：真实星系里行星绕恒星转，现在只有"等距环"这种战术网格。要做轨道可视化需要目标带轨道参数，现在的 `targets` 只有 `x/z/r`。
3. **精灵执行期镜头跟随**没做：精灵在 `SP_HOME` 施工时，如果玩家在飞，镜头不会去看工地。用户要的"精灵进入状态 → 我能在世界里看见它在干"目前只能自己飞过去。
4. 机号 decal 在追尾机位仍读不清；立面重复感 / 行人纸片 / 棒棒糖树 等存量画质未动。
5. `pytest`、`acceptance_matrix.py`、`r93_audit.py` 仍未补跑。

---

## 五、回滚

```powershell
git revert --no-edit <R128 commit>
```

单点回滚：删掉 `#routePanel` 里的 `星系图` 段与 `#routeMap` canvas、`drawRoute()` / `bindRouteMap()` / `window.__wbRouteHits`、`renderRoute()` 末尾那行 `drawRoute()`、`toggleRoute()` 里那行 `bindRouteMap()`；`#routePanel` 结构回到 R127 的「星系航线 + 当前」两段即可，列表逻辑不依赖地图。
