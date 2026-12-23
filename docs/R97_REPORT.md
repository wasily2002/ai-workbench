# R97 报告：城市地表分区 / 城乡过渡 / 接触阴影 / 树冠平滑

本轮目标（沿用用户指令）：把 3D 仿真世界继续推向「符合现代游戏的画质」。
上一轮（R96）解决的是「贴图已被盖住 / 被打爆」，本轮解决的是 **贴图是对的但整片不起作用** ——
一句话结论：

> 220 m 高空看到的一整片橄榄绿，不是地表贴图没画，而是**一张覆盖全城的贴图被 mip 平均成了平均色**；
> 换成「按街区类型拆成 4 个 InstancedMesh」之后，每个街区在远处只平均成自己的类型色，
> 城市肌理（路网 / 灰块 / 绿块）才真正出现。

## 1. 症状 → 证据 → 根因

| 症状 | 证据（怎么量的） | 根因 / 修法 |
|---|---|---|
| 飞行档 220 m：地面仍是「草坪城市」，街区内部全绿 | 先把程序化城市贴图 `toDataURL` 导出成 PNG（`scripts/r97_dump.py`），图里灰块、停车位白线、绿块都画对了 → 说明画对了但没显示 | **mip 平均**。一张 1024² 覆盖 ±720 m，透视把整座城压到约 200 屏幕像素，采样落到最低 mip = 全图平均色（橄榄绿）。改：按 block 类型拆 4 张 1024² 贴图（120 m → 8.5 px/m），每类一个 InstancedMesh |
| 平面「存在但看不见」的误判 | 染洋红测试（`r96_hide.py` + `expr97_paint.js`）：把材质 map 置空、color 设 `0xff00ff` → 整片城区变洋红 | 平面几何与层级都对，问题只在**纹理分辨率/ mip**；排除了「被地形盖住」这条路 |
| 街区地面像一块水泥板 | 近景截图放大：无路缘、无油渍、无补丁 | 贴图内加 0.4 m 路缘石描边 + 30 个深浅补丁/油渍（非绿地类型） |
| 城市边缘是一条硬矩形（像给地球贴了方毯子） | 飞行档截图四角可见直边 | `cityBlockType` 加半径 fade：`fade = clamp((r-0.72R)/(0.55R),0,1)`，绿地阈值 `0.40+0.55·fade`，外圈几乎全绿地，融进地形 |
| 树冠近看是「折纸球」 | 街景右侧近景树的棱面清晰 | 主冠 `foliageGeometry(2.35, 1)` → `(2.35, 2)`，`flatShading: true → false`（只多约 3 万面） |
| 楼像「贴」在地上（低档 `shadow:false`） | 低档楼底与地面硬切、无暗角 | 新增接触阴影：径向渐变暗片 InstancedMesh，按 footprint×1.15 铺在楼底，朝太阳反方向偏 2.8/4.2 m |
| 树干 0.13 m 二十米外看不见 | 街景远树只剩「绿球浮空」 | 树干 `CylinderGeometry(0.22, 0.42, 4.8, 6)`（真实行道树胸径 0.25–0.4 m） |
| 草长在沥青停车场上 | 草地判定只排除路面 13 m | 复用同一套 block hash：`grassAllowedAt()` 只允许「绿地内部」或「13–25 m 退线绿带」 |
| 草簇被新地面盖住 | 新地面在 `cityY+0.14`，草簇原在 `groundY-0.06` | 城内草簇抬到 `groundY+0.16`，不遮挡、也不 z-fight |

## 2. 本轮实现（`hud/universe3d.html`）

- `cityBlockSeed(bx,bz)` / `cityBlockType(bx,bz)`：120 m 路网 block 的确定性类型（绿地 / 停车场 / 广场 / 后巷），带城乡 fade。
- `grassAllowedAt(x,z)`：草的唯一裁据，与贴图同一套 hash（贴图与几何不会再打架）。
- `cityBlockTexture(kind, size=1024)`：每类一张；元素为沿街 13 m 人行道底、13–25 m 退线绿带、内部地块（停车位 2.6 m 白线 / 1.2 m 铺装缝 / 后巷设备块）、0.4 m 路缘、油渍补丁、细砂噪点（±6）。
- `buildCity`：`byKind[bx][bz]` 分桶 → 4 个 `InstancedMesh(PlaneGeometry(120,120))`，`y = cityY + 0.14`，`polygonOffset -3/-8` 压过近景地形。
- 接触阴影：仅 `!tier.shadow` 时建，1 个 InstancedMesh + 64² 径向贴图。
- 树冠：主冠 detail 2 + 平滑着色。

## 3. 验收

| 项 | 结果 |
|---|---|
| 全量测试 | 894 passed, 1 warning, 195 s |
| 验收矩阵 | 26/26 |
| 页面审计 | 17/17 |
| 截图 | `docs/screenshots/r97-street.png` / `r97-cockpit.png` / `r97-fly.png` / `r97-globe.png` |

复现命令：

```powershell
$env:PYTHONPATH="D:\wasily-work\ai-workbench"
& ".venv\Scripts\python.exe" scripts\r95_shot.py --port 96xx --only street,cockpit,fly,globe
& ".venv\Scripts\python.exe" scripts\r97_dump.py 96xx D:\tmp-wb\expr97_tex.js D:\tmp-wb\citytex.png fly
```

## 4. 下一轮清单（按优先级）

1. **天空云层**：天穹仍是无云渐变；在穹顶着色器加两层 FBM（积云 + 卷云），覆盖率接 `theme.cloud`。
2. **街区内容密度**：低档 130 栋楼摊在 144 个街区里，航拍仍是「停车场城市」；应把楼聚成「沿街连续排布 + 街区内院」，并按街区类型决定楼密度。
3. **屋顶细节**：远处楼群是纯白长方体，缺屋顶设备（水箱、机房、女儿墙）；可给楼顶加 2–3 件小盒体并复用材质。
4. **行道树成排**：现在树在街区内随机撒，真实街景是沿人行道等距成排（间距 6–8 m）。
5. **路网细节**：车道虚线已有，缺斑马线、停止线、路名牌、路灯杆（路灯杆已有 pole 几何，未沿路排布）。
6. **草场 SDF 遮挡剔除 + 距离淡出**：远景草簇仍会退化成噪点。
