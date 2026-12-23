# R73 报告：跑道真正可见 + 追尾取景收口 + 进近指引（PAPI / 偏流角）

**主题**：把「机场」从"能滑跑但看不见"补成"看得见、认得出、能按仪表进近"。

上一轮（R72）留了一个 P0：追尾视角地面档机位太远，机身只有几十像素。
这一轮顺着这条线挖下去，发现它其实和"跑道整条不显示"是**同一个根因家族**：
地面元素的高度基准不统一。修完之后两条一起好了。

---

## 一、自检发现的问题（每条都是先量后修，不是猜）

| # | 现象 | 真因 | 修法 |
|---|------|------|------|
| 1 | 道面沥青整条不显示，只剩中线虚线和边灯 | **两套标高基准**：道面板按 `groundY()`（地形基准 + 星球曲率），平台网格（apron）按 `rwyPadElevation()` 绝对值，本场差 0.6 m；道面顶面反而压在平台下 0.2 m 以上 | `buildAirfield()` 内 `const gy = padY`；`groundY()` 在硬平台内直接返回 `rwyPadElevation()`，不再叠曲率 |
| 2 | 飞机被"土"盖住（R72 遗留的"机身消失"） | 极坐标地形 1 km 半径上一格 50–150 m，只压平顶点时三角面跨过围界"架"到跑道上空 | 硬平台加宽（`PAD_HARD_W/L`）+ 围界内**地形开天窗**（`inPadHole`）+ apron 自带细分填洞 + 场坪抬到原始地形最高点 +2.4 m（真机场就是填方场坪） |
| 3 | 场坪标高在行星数据异步到达后永久错位 | `rwyPadElevation()` 缓存键只有 `planet.id` | 缓存键加 `cityY` 与 `R`；新增 `syncAirfield(dt)` 每 0.9 s 校一次，标高差 >0.25 m 自动重建 |
| 4 | 地面档追尾机位太远，机身几十像素 | `back = 26 + min(14, v*0.12)`、`lift = 7.5`，且改 fov 后没 `updateProjectionMatrix()` | `back = 20 + min(10, v*0.08)`、`lift = 2.6/3.4 + min(6, agl*0.03)`、`fov = 60 + min(10, v*0.08)`，补 `updateProjectionMatrix()` |
| 5 | 进近没有任何目视指引 | 缺灯、缺 PAPI、缺入口编号 | 入口外 300 m 进近灯列（10 组 × 3 灯）、门槛灯（前两盏绿）、左侧 4 组 PAPI（高白低红，3°）、「27」编号贴图 |
| 6 | 侧风进近看不出偏流 | HUD 只报侧风/顺风分量 | 追加 `偏流 N°左/右`（`crab = atan2(cross, tas)`） |
| 7 | 跑道没有边线 | 只画了中线与入口条 | 两侧 0.9 m 宽边线（30 m 宽真跑道必有）+ 沥青色提亮到 `0x3c424b` |

---

## 二、验收数据（无头 Chrome `--dump-dom` 实测）

```
cam(3,34,-1523) mesh(3,30,-1502) d=21.9 back=21.7 lift=3.4 fov=62
wingPx=294 scr=632,412 gy=30.0 pad=30.6 vis=true camMode=0 af=115 slabY=30.43 slabVis=1
```

HUD 实读：

```
空速 76 km/h（地速 76）   海拔 31 m（离地 0 m）
跑道 滑跑 76 km/h · 剩余 802 m · 推力位
风 4.3 m/s · 侧风 -3.4 · 顺风 2.6 · 偏流 9°左
```

- 翼展在屏上 **294 px**（1280 宽）——R72 只有几十像素，取景问题闭环。
- 离地 **0 m**、`slabY≈gy+0.4`、`slabVis=1`：道面与机身在同一平面上。
- 三端截图：桌面 1280×800、窄屏 760×1100 均正常，无卡片遮挡。

## 三、测试

`tests/test_r73_runway_visible_and_papi.py` 新增 10 条，把这一轮的**因果**锁住
（不是锁幸福值，而是锁"为什么这么写"）：

- `test_airfield_uses_one_elevation_datum`：道面/标线/灯必须与 apron 同一基准。
- `test_ground_y_is_flat_inside_the_apron`：场坪是平的，不叠星球曲率。
- `test_terrain_has_a_hole_under_the_airfield`：极坐标地形在围界内不发射三角面。
- `test_apron_mesh_fills_the_hole`：apron 自带细分 + 裙边，且**禁止 polygonOffset**（实测会压掉道面）。
- `test_airfield_rebuilds_when_terrain_moves`：标高漂移自愈。
- `test_runway_has_edges_dashes_and_approach_lights`、`test_papi_colour_follows_glidepath`、
  `test_head_wind_reports_crab_angle`、`test_chase_camera_frames_the_aircraft_on_ground`、
  `test_no_debug_dye_left_in_shipping_code`。

同时回归修了两条旧断言（R70 相机口径、R72 平台标高口径），它们描述的是**已被本轮替换掉的旧实现**。

```
85 passed in 3.28s
```

## 四、刻意没做的

- 不引入贴图/纹理做道面（滑行道、停机坪标线、轮胎痕）——先把几何与标高这条生命线做对，
  贴图属于"像不像"，在几何不对时做贴图等于在错误的平面上刷漆。
- 不做自研共识、不做从零写渲染引擎（用户已明确否决）。
