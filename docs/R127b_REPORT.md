# R127b 报告：蒙皮贴图分块 / 连续穿大气层 / 统一船模 / 轨道镜头收口

本轮做的是 R127 用户点名的四项（"1234 都做"）的落地 + 复审后的一轮美术收口。
主文件：`hud/universe3d.html`（567,119 字符，语法门 `bad blocks: 0`）。

---

## 一、改了哪四件事

### 1. 蒙皮贴图分块（`shuttlePaintTex` / `shipDecalTex` / `uvTune`）

地表穿梭机从"一整块白塑料"改成有真实涂装读法：

- 512² Canvas 贴图：灰白底 `#ccd3dc` + 26 条竖向明度带 + 板缝（横 3 环缝 / 竖 2 纵缝，深灰 2px 叠 1px 白边读板缝高光）+ 检修口（深框 + 四角铆钉）+ 黄黑警示条 + 细红识别带 + 40 块低透明脏污。
- **编号文字从平铺贴图里拿出来了**。上一版把 `WB-07 / SHUTTLE · 07` 画进可平铺贴图，到 L=13 的轨道船圆柱段上被周向拉成一片斜纹、字被拉扁（见下方"复审踩坑"）。现在编号用 `shipDecalTex('ORBITER · WB-07')` 生成透明底 decal 面片，左右各贴一片，只出现一次。
- 新增 `uvTune(g, ru, rv)`：按"米"给几何 UV 定标，**一个贴图循环 = 3 m**。不改 UV 时，3.4 m 长的一段机身会把整张贴图铺满，板缝全被拉斜。

### 2. 连续穿大气层（`buildSky` 的 `uSpace`）

- `ShaderMaterial` 新增 `uSpace`（0 地表 → 1 太空）、`uTop0` / `uHz0`（缓存当前主题的地表原色，用于插值，不写死地球蓝）。
- fragment：先 `mix(col, vec3(0.006,0.010,0.022), uSpace*0.95)` 压黑，再按 `dir.xz / max(|dir.y|+0.30,0.18) * 96` 格点 hash 叠星点（`smoothstep(0.9955,0.9994)` + 闪烁）；地平线以下那项乘 `(1.0-uSpace)`。
- `launchToOrbit()` 每帧：`uSpace = pow(clamp(p/0.86,0,1),1.35)`，云量 `0.9*(1-clamp((p-0.06)/0.5,0,1))`，`top`/`horizon` 向太空色插值；**`surface.scene.fog.color` 同步插值**（`launch.fog0` 缓存原色）。
- 暗幕 `#surfVeil` 起点从 p>0.34 改到 p>0.86，只用于盖换场接缝。

### 3. 统一船模（`buildShip`）

轨道船和地表穿梭机共用同一张蒙皮贴图，型号色只当乘子：

- `hullMat` / `hullMat2` 挂 `shuttlePaintTex()`，`hullMatW` 用 clone 后 `repeat 1/3`（翼面 ExtrudeGeometry 的 uv 直接是米）。
- `hullColor` 的 lerp 目标从 `0xdbeafe`@0.30 改为 `0xd6dde5`@0.52（白得正确，不再泛青）；`emissiveIntensity` 0.025 → 0.012。
- `darkMat` 改 `0x1b2029`；鼻锥用 `darkMat`。
- 新增三处结构收口：**鼻锥过渡环**（Torus 0x7d8592，消掉黑锥与白筒"两个零件怼在一起"）、**短舱进气口黑盘**（圆柱端盖默认是白色实心面，远看像"棍子头上套白头"）、**短舱进气唇外移**。
- `glassMat`：0.9 透明 + emissive 0.75 → **opacity 0.97 / emissive 0.30 / color 0x0d2032**。上一版近景读成"罩了一层青绿塑料膜"，机身隔着玻璃若隐若现。
- 座舱罩尺寸：`SphereGeometry(0.088L)` + scale(1,0.86,1.95) → **`0.062L` + scale(1,0.70,1.78)**，z 0.20L → 0.215L。上一版等于把一个 2.3 m 的蛋盖在 2.2 m 高的机身上，整段机身被玻璃吞掉。
- `finishLaunch()` toast：「已进入轨道 · 已换乘轨道船 · 按 M 打开星系航线」。

### 4. 轨道镜头（`arrive` 缓动 + 滚轮下限）

- 新增 `const arrive = {on,t0,dur,yaw0,dist0,dist1}`，`updateCamera()` 在 `__wbCamLock` 之后按缓动改 `cam.yaw/pitch/dist`。
- `warpToLocked()`：2600 ms 环绕，`dist0 = max(48, dist*0.66)`、`dist1 = max(62, dist*0.86)`。
- `finishLaunch()`：`cam.dist = clamp(L*3.2, 40, 120)` + 2400 ms 抵达环绕。
- 滚轮缩放下限 45 → **26**（45 时飞船只有百来像素，"看自己的船"做不到）。

---

## 二、复审踩到的坑（下一轮别再走）

1. **地平线亮白霾带 ≠ 天球问题**。第一版只改天球 `horizon`，地平线仍有一圈纯白。根因是 `scene.fog.color` 没跟着变暗 —— 天空黑了、雾还亮，远处的海面和岛边缘整片发白。修法是把雾色按 `pow(clamp(p/0.86,0,1),1.2)` 插到 `(0.008,0.012,0.024)`。
   - **取证时同样要同步**：探针里手改 `uSpace` 而不改 `fog`，截出来的是"天黑了但雾还亮"的假象，会误判补丁无效（本轮踩过一次）。
2. **编号文字不能进可平铺贴图**。平铺贴图会被 UV 拉伸比任意糟蹋，文字必糊。文字属于"只出现一次"的标记，必须走 decal 面片。
3. **`cam.dist` 不是唯一变量**。轨道档追尾机位被主循环重写，`cam.dist` 收到 26 也只有百来像素；要看船体细节只能 `__wbCamLock = true` 后直接摆 `camera.position` + `lookAt`。
4. **圆柱端盖一定是白色实心面**。`CylinderGeometry` 默认 `openEnded=false`，进气口/喷口不加遮挡就露白。
5. **`?fly=1&land=1` 深链不代表已进地表**。取证脚本必须轮询 `surface().mode`，并用 `enterSurface()` + `fly(true)` 兜底。

---

## 三、取证结果

脚本：`scripts/r127b_sky.py`（`--port` 是 **CDP 调试端口**，用 9421+；服务端口固定 8010）。

```
sky set 0.5: 1
sky set 0.92: 1
orbit: {"frames":12,"len":13}
orbit-close cam: {"L":13,"py":2}
lock+warp: 我的图书馆
exceptions: []
```

| 截图 | 内容 | 读到的信息 |
|---|---|---|
| `docs/screenshots/r127b-sky-surface.png` | uSpace=0 | 地表原色天空（基线对照） |
| `docs/screenshots/r127b-sky-half.png` | uSpace=0.5 | 天顶深蓝 + 云带 + 星点出现，地平线灰蓝不再是纯白 |
| `docs/screenshots/r127b-sky-space.png` | uSpace=0.92 | 天顶全黑星空、地平线白霾带**已消除** |
| `docs/screenshots/r127b-orbit-close.png` | 轨道船近景 | 板缝 / 检修口 / 黄黑警示条 / 红识别带 / 深色座舱罩 / 短舱黑进气口 |
| `docs/screenshots/r127b-orbit-arrive.png` | 跃迁抵达 | 船与目标星球同框、事件流「曲速 跃迁至 我的图书馆」 |

---

## 四、验收命令

```powershell
cd D:\wasily-work\ai-workbench
& ".venv\Scripts\python.exe" scripts\r115_syntax.py            # 期望 bad blocks: 0
$env:TEMP='D:\wbshots\tmp'; $env:TMP='D:\wbshots\tmp'; $env:WB_SHOT_DIR='D:\wbshots'
& ".venv\Scripts\python.exe" scripts\r127b_sky.py --port 9431  # 期望 exceptions: []
```

人工看：
1. 地表 `T` 起飞 → 拉高 → 按 `Y` 出太空，全程天空应由蓝转黑连续变化，**地平线不应出现亮白圈**。
2. 出太空后滚轮往前推到不能再近，飞船应能看清板缝与机号。
3. 按 `M` 开航线 → 选目标 → `F` 跃迁，抵达时镜头应有 2.6 s 环绕。

---

## 五、R127c：外壳自检（用户第 7 点）

用户反复讲的是「世界点开后顶部有一大堆菜单，逻辑不正确；我要游戏那种方式，菜单/不同场景/自定义都在页面里改；世界里有个实体精灵，通过和它对话改自己的世界」。这一节是把这件事**拍下来核对**，不是新增功能。

脚本：`scripts/r127c_ui.py`（CDP 9432+，探测视口顶部 120 px 内所有可见按钮）。

```
topbar: {"vw":1280,"top":[{"t":"地表","x":1295,...},{"t":"驾驶舱","x":1346},{"t":"飞行","x":1409},{"t":"星图","x":1460}],"drawer":"block"}
exceptions: []
```

**结论**：顶栏只剩「标题 + 3 个状态徽标」，没有功能菜单（探测到的四个按钮 x=1295~1505 全部在 1280 视口之外，是抽屉里的元素，被 `translateX(100%)` 推出屏幕）。菜单确实在页面内右抽屉里。

但自检发现两个真实缺陷，已修：

1. **抽屉打开时把右下 HUD 整组压住**（精灵/航线/场景/工作台）。用户点开场景面板后，四个出口全被盖掉，等于"进得去出不来"。
   修法：抽屉开关时给 `body` 挂 `scene-open`，`.hudctl` 右移 `330px + 12px`（与 `routePanel` 的 `route-open` 同一套做法，≤720 px 时直接淡出）。顺带给抽屉补 `padding-bottom:26px`，最后一段「物品」不再贴底被裁。
2. **精灵在面板里没有"实体感"**。世界里它是一颗带环带与光晕的光质核（`SP.core/ring/halo/beam/foot`），对话框里却是「灵」字方块，读成两个不同角色。
   - 面板头部新增 `.spav` 光球（径向渐变 + 反向自转的环），气泡头像 `.sm .av` 改成同一颗球（我方仍用「我」字方块区分）。
   - 新增常驻一行 **「世界里的我」**，由 `spWorldLine(st, txt)` 渲染，和状态机共用同一份 `spSetState` 数据：
     `work` → 「正在动手 · 施工中 · 光柱已亮，你去世界里能看见我」／`wait` → 「在你面前等着，点头我就开工」／`done` → 「做完了，结果已经交给你」。

截图：`docs/screenshots/r127c-world-sky.png`（顶栏只有标题+徽标）、`r127c-scene-drawer.png`（场景抽屉，HUD 已让位）、`r127c-spirit-panel.png`（精灵头像 + 世界里的我）。

**仍未做到（下一轮）**：用户要的「精灵预演可以是视频展示」在当前环境不成立 —— 本机只有 SwiftShader，high 档 0.2–2 fps，实时录一段预演视频等于不可用；现在给的是「现状 → 预演」同机位双帧静图 + 文字计划卡 + 四阶段状态机，这是这个环境能做到的上限。

---

## 六、已知问题 / 下一轮

1. **机号 decal 在截图里仍读不清**（1.95 m 宽、字高 0.8 m，追尾机位侧面只占十几像素）。要么在 decal 用更大的字重，要么接受"近看才读得出"。→ 待判。
2. **进气口黑盘只做了短舱正面**，`noz` 端面在侧后方视角仍露出"空心管子"内壁。
3. **uSpace=0.92 时海面仍是亮青色**，与黑天形成硬边。真实流程里 p>0.86 就有暗幕盖住，所以只在探针直改 `uSpace` 时可见；若要更稳，应把 `sunDir` 强度一起压。
4. **无真正星系地图面板**：现在只有右侧航线列表，用户要的"星际穿梭访问其他星球"还差一张可点的星系图。
5. 存量画质问题未动：立面重复感（P0）、行人是灰纸片盒、树是"棒棒糖"、草是荧光绿碎片。
6. `pytest` 自 R112 后未跑；`scripts/acceptance_matrix.py`（26 项）、`scripts/r93_audit.py`（17 项）自 R105 起未跑。

---

## 七、回滚

```powershell
git revert --no-edit <R127b commit>
```

单点回滚（不整体 revert）：
- 天空：`buildSky` 里去掉 `uSpace`、`uTop0`、`uHz0` 三个 uniform 与 fragment 末段，`launchToOrbit` 删掉 `uSpace`/雾色插值 → 回到"硬切"。
- 船模：`buildShip` 的 `hullMat`/`hullMat2`/`hullMatW` 去掉 `map`，`hullColor` lerp 改回 `0xdbeafe`@0.30 → 回到 R127 的纯色版。
- 镜头：删掉 `arrive` 对象与 `updateCamera` 里的缓动分支，滚轮下限改回 45。
- 贴图：`shuttleMesh` 的 `skin` 材质去掉 `map` → 回到纯色穿梭机；`planeMesh()` 一直保留未用，可整体切回塞斯纳。
- R127c：删掉 `body.scene-open` 相关 CSS 与 `spBind` 里那行 `classList.toggle`；删掉 `#spWorld` 与 `spWorldLine` 调用即可，不影响状态机。
