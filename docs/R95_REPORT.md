# R95 · 把「玩具感」换成真实材质（贴图 / 光照 / 反照率）

> 本轮输入：「你每个场景做的都和玩具的效果，我要的是和真实世界一样的贴图效果。」
> 本轮口径：以「街道档、座舱档、飞行档、星图档」四张实拍截图为验收依据，逐张人眼比对，
> 不用「改了代码」当结论。

## 1. 自检：玩具感不是审美问题，是七个可测量的渲染缺口

在 `hud/universe3d.html`（单文件 3D 场景，three 走 `/static/vendor/three.min.js`）里定位到：

| # | 缺口 | 证据 | 后果 |
|---|---|---|---|
| 1 | 没有 tone mapping、没有 sRGB 输出、没有环境反射 | renderer 只 `setClearColor` | 高光直接截断，白墙一片死白 |
| 2 | 地面/道路/建筑全是纯色 `MeshStandardMaterial` | `mkRoad` 三层纯色带 | 没有材料感 |
| 3 | 程序化贴图分辨率极低 | `windowTexture()` 64×128、12 px 一窗 | 一栋楼一整张窗贴图拉满 |
| 4 | 贴图没有米制 UV | `PlaneGeometry(1,1)` 被实例缩放到 19×2400，UV 仍 0..1 | 纹理被拉成面条 |
| 5 | 代码里 `t.colorSpace = THREE.SRGBColorSpace` 在该版 three 下是 `undefined` | 该版本只有 `encoding`/`sRGBEncoding` | 贴图按线性解释，整体发灰 |
| 6 | 阴影只在最低档之外才开，且无环境光遮蔽 | `shadowMap` 条件分支 | 楼与地之间没有接触暗部 |
| 7 | 立面自发光过亮 | `emissive: 0xffd9a0, emissiveIntensity: 0.22` | 白天立面被抬到 ~0.95，高空看是白色泡沫积木 |

## 2. 本轮改动

### 2.1 新增 `hud/pbr.js`（约 380 行，`window.PBRKit`）

- `tex(name, kind, tileMeters)`：按米制平铺加载贴图；`loader.load` 回调后才挂到材质（见 §3 坑 2）；统一按当前 three 版本标 sRGB。
- `metersUV(geo, w, h)`：把几何 UV 改写成米制（路面 19 m × 路长）。
- `worldUV(mat, {horizontal, vertical, from, emissive})`：用 `onBeforeCompile` 注入世界坐标 UV，含 `USE_INSTANCING` 分支，按物体空间法线 `normal.x/z` 选立面朝向，替换 `map_fragment` 与 `emissivemap_fragment`，并叠一层墙脚脏化。
- `facade(kind)`：1024² 程序化立面（6 开间 × 4 层，含墙体颗粒、砖缝、窗台梁、玻璃渐变、窗中梃、随机暖冷亮灯、竖向雨痕）。
- `surface(name, opts)`：一次拿到 color/normal/rough 三张图的 PBR 材质，带 `keepColor` 保留 tint。
- `env(renderer)`：PMREM 环境图（默认关闭，见 §3 坑 1）。

### 2.2 渲染管线

- renderer：sRGB 输出 + `ACESFilmicToneMapping`（曝光 1.05 / 软件渲染 1.0）+ `PCFSoftShadowMap`。
- 太阳：`DirectionalLight` 强度 1.65 → **2.35**，半球光 0.68 → **0.95**。
  1.65 是室内三点光的量级；正午户外在 three 里要 2.3–2.6 才像太阳，环境光不同步抬会让暗面直接掉成纯黑。

### 2.3 材质与 UV

- 路面：人行道 `PavingStones070`（3.2 m 一格）、车道 `Asphalt012`（5.5 m 一格）、中线保持纯色带 emissive、跑道道面 `Asphalt012` + 米制 UV。
- 楼体（主城 `buildCity`）：`PBRKit.facade('glass')` + `worldUV(1/20, 1/14.4)`（6 开间 ≈ 20 m、4 层 ≈ 14.4 m）。
  基色 `0x969ca4`、`emissive 0x2a1d10 / 0.18` —— 真实窗玻璃白天几乎不自发光。
- 卫星城（`buildCityPatch`）：从「64×128 小窗贴图」换成同一套 facade + worldUV，屋顶 `Concrete034`。
- 地标（`buildLandmarks`）：`0xd7dee8` 纯色 → `0x8d949d` + `Concrete034` 三图（电视塔、双塔原来就是两根白柱子）。
- 远景楼群（`buildSprawl`）：`Concrete034` + 实例色 0.30–0.42。
- 屋顶 `Metal032`、底层商铺 `Concrete034`、地形近/中两层换成 `Grass004`（草）/`Concrete034`（沙砾/冰）。
- 车漆 `roughness 0.52→0.24`、`metalness 0.04→0.62`。
- 地形细节 UV：一格 **64 m → 8 m**（原来近景 64 m 才有一次草纹，人眼只能读到纯色绿）。

### 2.4 反照率总闸 `toneDownWhites(root)`

建完场景扫一遍 `local` 树：

- 低档的楼是「无光照 `MeshBasic` + 实例色 0.94 白」，先升成 `MeshStandard`，才有太阳侧向光与背光面；
- 实例色（`instanceColor`）逐实例乘 0.46 —— 材质基色再暗也压不住实例色；
- 明显发白的 `emissive`（亮度 > 0.3）压到 0.18 倍；
- **底盘**（几何竖直跨度 < 3 m 的平面：草地/海面/大平原）压到 0.70 —— 程序化草地反照率约 0.7，真实草地只有 0.15–0.25。

## 3. 本轮踩到并写进代码注释的四个坑（不要回退）

1. **`scene.environment = PMREM 贴图` 会让整个场景渲染成纯黑**（无 GPU 的 SwiftShader 下）。
   用「A 原样 / B 关 env / C 关 toneMapping」三张对比图定位（`scripts/r95_diag.py`），B 图恢复。
   现改为默认不挂环境，仅 `?env=1` 启用。
2. **贴图不能先挂再等加载**：未完成的 `Texture` 采样为纯黑，会让整条街首帧全黑。改为加载回调后挂 + `needsUpdate`。
3. **合并后的楼群 `position.y` 也是 0**：用 `position.y <= 2` 判「底盘」会把楼群一起当草地压（只压 0.70，还是白）。
   正确判据是**几何自身竖直跨度**（`boundingBox` 高度 < 3 m 才是平面）。
4. **染红测试才定案**：先用 raycast 把命中对象染红再截图（`scripts/r95_tint.py`），
   证明「白积木」= 城市楼群 + 地标，而不是 `buildSprawl`（低档 `sprawl:0` 根本不生成）。
   前两轮改 `buildSprawl` 材质「无变化」就是这个误判造成的。

## 4. 验证

| 项 | 结果 |
|---|---|
| 街道档 | 沥青颗粒与车辙、铺装砖缝、立面窗框/楼层线/随机暖光、金属漆车身 |
| 座舱档 | 路面裂纹与斑驳、太阳光晕、天空渐变、楼群窗格层次 |
| 飞行档（220 m） | 楼群与地标从「白色泡沫积木」变灰混凝土 + 深色屋顶，草地由塑料绿转为橄榄绿 |
| 报错采集 | 四档无 `console.error` / 无 4xx/5xx / 无网络失败 |

资源许可：ambientCG（CC0，8 套材质、24 个文件）；Solar System Scope（CC BY 4.0，基于 NASA Blue Marble / VIIRS，8K 日面 + 4K 夜面 + 4K 云图）。

## 5. 仍然不像真实世界的地方（下一轮的第一优先级）

按「影响屏幕面积 × 人眼敏感度」排序：

1. **草地没有草纹**：地形贴图在近景仍是纯色 —— 8 m 一格的 UV 已在几何上生效，但近平层
   （`buildGridTerrain`，TILEW=3200，256² 噪声）仍走程序噪声，没接真实草地材质。
   下一轮：近平层与坡面统一接 `Grass004`，并按坡度混入土色。
2. **树是圆锥**：`buildStreet`/`buildPeds` 的植被是 `ConeGeometry`。真实需要至少
   树干 + 三层错位枝叶 + 顶点色随机，或换成 instanced billboard + alpha 贴图。
3. **天空无云**：地面仰望有 3 层云平面，但天空盒是纯渐变，头顶是一片干净蓝。
   下一轮：在 sky 加一层 FBM 云噪声（或把 4K 云图投影到天穹），并让云的密度跟随场景主题。
4. **城市边缘是绿圆盘**：cityR 外直接是草地，缺「城乡结合部」（矮厂房、田块、道路延伸带）。
   `buildOuterRoads` 已有路，但没有沿路的低层建筑与田块。
5. **无接触阴影**：低档是 `shadow:false`，楼与地之间没有 AO。
   下一轮：低档也开一张 512² 阴影图，或给楼体加廉价的「地面暗角贴片」。
6. **`?env=1` 环境反射未在真机验证**：本机只有 SwiftShader，无法证明有独显时不黑屏。

## 6. 复现方式

```powershell
# 起服务
Start-Process -FilePath "cmd.exe" -ArgumentList "/c","start","/B","",".venv\Scripts\python.exe","-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8010" -WindowStyle Hidden

# 四档截图（每次换端口，旧 headless 残留会占端口）
$env:PYTHONPATH="D:\wasily-work\ai-workbench"
.venv\Scripts\python.exe scripts\r95_shot.py --port 9440 --only globe,street,cockpit,fly

# 确认「白块」是谁（染红再截图）
.venv\Scripts\python.exe scripts\r95_tint.py 9441
```
