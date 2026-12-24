# R102 报告：招牌受光 / 裙房退台 / 叶簇卡片 / 天际线与首层立面

日期：2026-12-24 · 基线提交 `2f5b6e3`（R101）

本轮只做「一眼看出是 CG」的强信号，不做风格化解释。四项主改动 + 两个被查出并修掉的真 bug。

---

## 1 改动表

| # | 改动 | 判据（为什么） | 落点 |
|---|------|----------------|------|
| 1 | 招牌从 `MeshBasicMaterial` 改为 `MeshStandardMaterial` | Basic 材质不受光照，白天在背光面也是一条亮黄胶带 —— 近景最刺眼的假信号 | `shops`/`signs` 段 |
| 2 | 裙房退台（h > 45 m 的楼，3.8 m 之上加 12–20 m 裙房，平面 +3.2 m） | 原来 3.8 m 商铺带之上直接是塔楼，缺 2–3 层商业体量的过渡 | `buildCity` 末尾 |
| 3 | 树冠改交叉叶簇卡片（3 面片 + 程序画叶簇 alpha 贴图） | 二十面体无论怎么扰动顶点，外轮廓仍是一条连续曲线 → 人眼判定「球」 | `leafCardTexture` / `leafCardGeometry` |
| 4 | 天际线：`pow(u,1.5)→pow(u,2.4)` + 塔楼概率 + 中心增益 + 高度封顶 315 m | 原分布中位数 ~40 m、极少超 90 m，航拍是「一盘高度相近的方盒」 | `buildCity` 楼高 |
| 5 | 城区轮廓：方位角双正弦调制有效半径 + 中心区绿地概率下调 | 城市不是边长整齐的正方形；CBD 地面几乎不该有草 | `cells` 筛选、`cityBlockType` |
| 6 | 首层立面贴图：墙裙 0.9 m + 玻璃橱窗 2.3 m + 招牌底板 0.6 m，每 4 m 一开间、42% 概率是门 | 原首层是一条 3.8 m 混凝土实墙，街景里最假的一层 | `shopFrontTexture` |

---

## 2 三个被查出的真 bug

### 2.1 新增 InstancedMesh 复用 `worldUV` 材质 → three 渲染期崩

按「塔楼拆底段 + 上段」的思路新增了一个 `taper` InstancedMesh（共用 `bodyMat`），页面报：

```
TypeError: Cannot read properties of null (reading 'isInterleavedBufferAttribute')
  at WebGLBindingStates.setup → renderBufferDirect → WebGLRenderer.render
```

`frame()` 每帧抛错，画面停在半成品（HUD 全 `—`）。

排查过程（都是可复用的手法）：

1. 写 `expr102_badmesh.js` 遍历 `surfScene()` 的 235 个 mesh，逐个检查 `geometry.attributes` 是否有 null / 缺 `position` —— **结果 0 个坏 mesh**。
2. 再遍历整个 `scene`（87 个）—— 同样 0 个。
3. 换独立 `BoxGeometry` 而不是共用 `bodyGeo` —— 仍崩。
4. 把 `taper` 整段回退 —— 立刻恢复。

**结论**：在本项目的 three 版本下，对「已经被 `PBRKit.worldUV` 注入过 shader 的材质」再挂第二个 InstancedMesh（且两者 `instanceColor` 存在性不同），会走到一条坏路径。**这不影响现有 25 个 InstancedMesh（它们各自独立材质）。**

**替代实现**：不改 mesh 数量，改楼体平面 —— `h > 110 m` 的塔平面缩到 `0.88×`，`h > 220 m` 缩到 `0.80×`（二次收分）。零新增对象，视觉上塔楼细高比也降了一档。

### 2.2 `worldUV` 的纵向坐标取世界 y → 水平面被压成一列像素

把路面材质从 `PBRKit.surface()` 改成手写材质 + `worldUV` 后，路面出现**纵向拉丝条纹**：

`vWbUV = vec2(wbH * 0.18, wbWp.y * 0.18)` —— 路面是水平面，`wbWp.y` 处处相同，于是纵向 UV 恒为一个值，整条路退化成一行像素。

**规则：`worldUV` 只适用于竖直立面（楼体、裙房、商铺带）。水平面（路面、屋顶、地面）必须走几何自带的 `metersUV` + `texture.repeat`。**

已加注释钉在原地（`buildCity` 的 `roadMat` 段）。

### 2.3 `worldUV` 缺「UV 零点」→ 首层立面只采样到招牌段

商铺带高 3.8 m，坐在 `base ≈ 1.7 m` 的地形上。原 `worldUV` 用绝对 `wbWp.y * (1/3.8)`，于是采样从 `v = 0.45` 起，**橱窗整段被挤出采样范围，只剩招牌底板那一条深褐**（第一版截图里商铺带就是一条深棕实带）。

修法：给 `pbr.js` 的 `worldUV` 补上 `from` 参数 —— shader 里先减去零点：

```glsl
float wbY = wbWp.y - <from>;
vWbUV = vec2(wbH * horizontal, wbY * vertical);
```

`from` 传 `surface.cityY`（城市地面高度）。`bodyMat` 传 `from: 0`，行为不变。

---

## 3 一个贴图颜色 bug

`Asphalt012_color.jpg` 里有**红褐色的沥青修补缝**。白天近景看是一片锈红裂纹（座舱档放大裁剪 `crop102_road.png` 确认）。

- 第一版修法：改用同套贴图的 `rough` 灰度层当反照率 → 路面变成水泥白（rough 图本身很亮），更差。
- 最终修法：**ready 后做一次像素级去红** —— `r > g*1.08` 的像素把 `r` 压回 `g*1.05`，保留颗粒、去掉色相污染。贴图 1024²，一次性 ~50 ms。

---

## 4 判图（`docs/screenshots/r102-*.png`，1600×900）

| 档位 | 结论 |
|------|------|
| `r102-street.png` | 招牌黄胶带消失；左右两岸都是「深色橱窗带 + 褐色招牌 + 浅色墙裙」；路面深灰有颗粒、白虚线清晰；行道树是碎轮廓叶片而非绿球 |
| `r102-cockpit.png` | 街面首层有橱窗格与门、招牌不再发亮；路面无红纹、无拉丝；中线为亮白虚线 |
| `r102-fly.png` | 中心出现一批 120–300 m 塔楼群、外圈低矮，天际线成立；中心地面硬化、外围绿地 |
| `r102-globe.png` | 星图档无回归 |

**仍假的地方（不掩饰）**：

1. 几根 250 m 以上的塔仍是 17 m 宽的「纸板」（真实 300 m 塔平面 40–60 m）。正确修法是**平面随高度放大**而不是缩小。
2. 城市与地形的交界仍是方形路网边缘（路网 `PlaneGeometry` 是整条 2.4 km，无法按半径截断）。
3. 人行道砖约 1 m 一块（真实 30 cm），近景尺度偏大。
4. 街面没有停放车辆、没有行人可见（`人 22/70` 全在视线外）。
5. `?env=1` 环境反射仍只有在真机上才能验。
6. 裙房与商铺带之间没有雨棚/檐口过渡。

---

## 5 回归

| 项 | 结果 |
|----|------|
| `pytest -q` | **894 passed / 199.15 s** |
| `scripts/acceptance_matrix.py` | **26/26 PASS** |
| `scripts/r93_audit.py`（desktop+mobile，index/group/copilot） | **17/17 干净，0 处问题** |
| 四档截图 | `r102-{street,cockpit,fly,globe}.png` |

论文：v3.6 → **v3.7**（新增 §6.29 五小节）。

---

## 6 R103 建议（按视觉收益排序）

1. **塔楼平面随高度放大**（`hw *= 1 + min(0.6, (h-60)/300)`）—— 一次改一个乘子，解决「纸板塔」。
2. **路网按半径截断**：把 2.4 km 长条改成 `cityR` 内的段落（每段 ≤ 120 m），边缘就不再是方形硬边。
3. **停放车辆 + 街边行人**：人行道上每 40 m 一辆停着的车、每 25 m 一个行人实例，街景立刻「有人用」。
4. **人行道砖缩到 0.35 m**（`PavingStones070` 的 `tileMeters` 3.2 → 1.1）。
5. **裙房雨棚**：裙房底 3.8 m 处加一圈 1.6 m 出挑檐口（一个 InstancedMesh 的薄板）。
6. **AO**：楼与地交界仍只有一条硬边；低档用已有的接触阴影暗片扩到 shadow 档。
