# R67 · 这个星球现在几点 + 车为什么这么开

## 自检发现的问题

R66 把星球做成了真球，这一轮从"用户会怎么用"往回看，有四处站不住：

| # | 问题 | 证据 |
| --- | --- | --- |
| 1 | `emissiveMap` 挂的是 city lights，但没有任何遮罩 → **白天大陆也被点成灰白一片**，谁都能看出这不是地球 | `applyEarthTextures()` 里只有 `emissiveMap` + `emissiveIntensity: 0.55` |
| 2 | 太阳方向写死在 `keyLight.position.set(0.78,0.42,0.46)`，**用户无法改"现在几点"**；验收夜面只能靠运气 | 全文件只有一处设置太阳 |
| 3 | 地表载具的物理全是页面内常数：`8 * dt` 加速、`0.0016` 风阻、`30` 极速 —— **火星和地球开起来一模一样**，与"按真实物理复刻"直接冲突 | `stepCar(dt)` 原实现 |
| 4 | 海面高光仍然是"白斑"而不是"高光带"（R66 的 roughness 下限 46 偏低） | `D:\tmp-wb\r66-app5.png` |

## 做了什么

### 1. 夜面遮罩（昼夜线）

新增 `addNightSideMask(mat)`，用 `onBeforeCompile` 往标准材质的 fragment 里插一段，不改材质类型：

```glsl
vec3 wbN = normalize((vec4(normal, 0.0) * viewMatrix).xyz);   // 世界法线
float wbNdl = dot(wbN, normalize(uSunDir));
float wbNight = smoothstep(0.12, -0.22, wbNdl);               // 晨昏线两侧留过渡
totalEmissiveRadiance *= wbNight;
```

两个要点：

- **世界法线怎么来**：`normal` 在 fragment 里是观察空间的，用行向量乘 `viewMatrix`（GLSL 的行乘 = 转置乘 = view 的逆旋转）取回世界方向 —— 这是 three 自己 `inverseTransformDirection` 用的同一招，不用多传 varying。
- **`uSunDir` 必须共享引用**：`sh.uniforms.uSunDir = { value: SUN_DIR }`，而不是 `.clone()`。改太阳方位时只动这一个 `Vector3`，材质不用重建、uniform 每帧自动上传。

### 2. 上帝视角改时间

- `setSunAzimuth(deg, tilt)`：统一改太阳。`SUN_DIR` 与 `keyLight.position` 都从它派生，所以星球夜面、飞船受光会一起走。
- 场景面板新增「太阳」滑杆（0–360°，默认 31°，与原始光照方位一致，不改变 R66 的画面）。
- 深链 `?sun=<度>&tilt=<度>`：太阳是一个可以分享的状态（"这颗星现在是晚上"），也顺手给了无头验收一个确定性入口。
- 太阳滑杆**不进场景主题**：主题描述"这颗星长什么样"，太阳描述"现在几点"，两件事，混在一起会让"存到这颗星球"把时间也存进去。

### 3. 载具吃物理内核（不再写死 9.8）

`loadPlanetPhysics(t)` 在 `enterSurface()` 里调 `GET /api/physics/planets`，按行星外观做显式映射：

```
earth/ocean → earth    desert → mars    ice → moon    gas/volcanic → giant
```

`stepCar()` 改成：

```
gr    = g / 9.80665                       // 重力比
grip  = clamp(4·gr/(1+gr)², 0.12, 1)      // 在 1g 取最大值：低重力打滑、高重力拽不动
airK  = clamp(air / 1.225, 0.015, 2.5)    // 大气密度比（火星 0.016、巨行星 0.13）
maxV  = (30 + 14·boost) / airK^0.16       // 空气越薄，极速越高
加速、刹车 × grip   风阻 × airK   滚阻 × gr
```

`grip` 用 `4r/(1+r)²` 这条在 r=1 处取 1 的曲线，而不是线性放大 —— 线性会让"火星加速比地球快"（重力小 → 加速快），物理上是反的。

HUD 里多一行 `物理内核 · 重力 9.81 m/s² · 空气 1.225 kg/m³ · 地球`，用户随时能看出这辆车吃的是哪颗星的参数。接口失败时退回地球常数，进场不阻塞。

### 4. 海面高光调软

`invertToRoughness` 的下限 46 → **96**（roughness ≈0.38）。太阳是平行光（相当于无限小光源），roughness 太低会聚成一个白点；抬到 0.38 后是一片能看出球面曲率的高光区。测试改成"存在下限且落在 40–140"，不锁死具体数值，方便后续调参。

## 验收证据

| 文件 | 说明 |
| --- | --- |
| `docs/screenshots/r67-day-desktop.png` | 1440×900 默认昼面：真地球 + 海面高光区 + 右侧晨昏线 |
| `docs/screenshots/r67-night-desktop.png` | 1440×900 `?sun=225`：**夜面城市灯亮起**，右侧一道受光新月 |
| `docs/screenshots/r67-drive-physics.png` | 1440×900 `?drive=1`：地表驾驶，HUD 显示「物理内核 · 重力 9.81 · 空气 1.225 · 地球」 |
| `docs/screenshots/r67-night-mobile.png` | 500×900 同一夜面：星球占上半屏、操作栏单行、详情卡贴底 |
| `tests/test_r67_daynight_and_car_physics.py` | 5 条断言：遮罩注入点/晨昏过渡/世界法线写法、材质接线、太阳深链与滑杆、内核参数接线与 grip 曲线 |
| `tests/test_r66_globe_lod.py` | 更新 roughness 断言（不锁死数值） |

相关测试 18 条全绿（R48 + R49 + R66 + R67）。

## 仍然是缺口（下一轮候选）

1. **行星尺度参照**：星球之间没有比例尺/轨道线，"1.6 万 km" 只能读数字。
2. **跨节点链交换**：`entity` 只有本地建链/撤链，"见到才存在"还没跨节点握手。
3. **`engine_url` 契约**：每个 3D 人/车/花/鸟应对外提供引擎入口，现在只有 `/api/entity/*` 的观察接口。
4. **地表物理仍是街机向**：现在只吃了 g 和空气密度，没有坡道、没有悬挂、没有轮胎摩擦圆（用户明确说过"不要玩具级"，这一块是下一块硬骨头）。
5. **昼夜线只作用于地球贴图**：程序化星球（火星/冰封）还没有夜景灯与地形阴影，需要同样的遮罩 + 行星级自发光。
