# R164 · 世界里的写实人形角色（可换装 / 换物种 / 做动作 / 对话）

用户给了两张真人参考（白跆拳道服过肩侧踢、机场街拍白 T + 牛仔短裤 + 深蓝棒球帽 + 墨镜 + 蓝斜挎包），
口径一句话：**「要将这个人物在里边是实现，要可以实现所有人了的动物，可以换衣服。可以和我对话，做动作」**。
本轮在世界页（`hud/universe3d.html`）从零落一套独立于 GUIDE 机器人的 `HUM` 系统，并把「像不像人」这一项
用几何/站位/阴影逐条压过一遍。

## 一、这一轮真正修掉的东西（都是先截到图、再定位、再改数）

| # | 现象（截图证据） | 根因 | 修法 |
|---|---|---|---|
| 1 | 切到猫，头顶是光的，接口却报 `animalEars:true` | `humHeadgear` 按**构建那一刻**的 `spec.kind` 建耳，初始是 human 就一组都没建，之后 visible=true 也还是空组 | 四物种（cat/rabbit/bear/dog）各建一组 `earSets`，`humApply` 按 kind 显隐 |
| 2 | 兽耳飘在头顶上方 4 cm，且比头浅一色，像两片贴纸 | 锥心给了 `r+0.072`（球面在 x=±0.058 处只有 0.0999 高）；耳用 `M.fur`（×0.70）而头是 `M.head`（×0.54） | 锥心 `r+0.036`、高 0.105，耳根埋进头壳；耳/尾改吃 `M.head`，与头同色 |
| 3 | 胸以上一大块裸皮、T 恤像一条围嘴（`p-body` 旧版） | `humLimbGeo` 是 **top 锚定**（几何下移 h/2），衣服位置全按"中心"写的，整体低了一档 | 全部按"顶边＝position.y"重排：T 恤 1.365→0.80、短裤髋壳 1.02→0.76、大腿片 0.86→0.56、gi 1.405→0.80 |
| 4 | 肩上是两团白枕头、袖子和躯干之间有缝 | 躯干是圆柱、筒口一刀平，没有肩斜 | 每个肩关节加一片扁球"袖山"（M.top 同材质），把袖筒和躯干连成斜肩线 |
| 5 | 圆领里是一块直径 0.27 m 的米色平板（`p-face` 的"托盘"） | 圆台自带平顶盖 | 胸廓改矮、顶上补一片压扁球面 `chestCap`，领口内看到的是锁骨曲面 |
| 6 | 衣服筒口露出一圈白盘 + 锯齿 | 开口圆柱没开口时露顶盖；开了口又要收边 | `humLimbGeo(..., open)` 支持开口 + 服装材质改 `DoubleSide` + 0.140B 的圆领环收掉筒口 |
| 7 | **脚看不见**：小腿以下凭空消失，人像浮在路面上 | `humStep` 用 `groundY()`（地形层），城区铺装还高 0.23~0.38 m —— 整个人陷进沥青 0.3 m | 改用 `standY(x,z)`（站的那一层），脚踝以下立刻出来 |
| 8 | 踩在浅色铺装上没有任何落地读数 | 接地阴影是 r=0.30、opacity 0.24 的硬边圆片；白鞋压在浅灰砖上完全融合 | 换车辆同款柔化 `contactTex` 椭圆（0.92×1.16、0.46）；鞋加大底 `M.soleRub`（0x23262b、0.024 厚） |
| 9 | `height_ok` 因为换物种后虚高到 1.848 | `Box3.setFromObject` 把 `visible:false` 的耳/尾也框进去 | `bbox()` 自己遍历，只统计视觉上真的在的网格 |

## 二、新增/保留的能力（都在 `window.__wbHuman` 上可直接调）

- `spec()` / `set(patch)`：一次改身高、体型、肤色、发色、上衣/下装款式与颜色、帽、墨镜、包、物种（human/cat/dog/bear/rabbit）、毛色。
- `act(name)` / 中文动作名：`idle / walk / run / wave / kick / bow / phone / sit`（踢腿 = 过肩侧踢 `thRx -2.45`）。
- `goTo(x,z)`、`at(x,z,yaw)`、`pos()`、`joints()`、`flags()`、`bbox()`、`meshCount()`。
- `say(text)` / 点角色：头顶 3D 气泡 + 面板对话，走的是精灵世界同一套 `spHandle` 解析，能真的改世界数据集。
- `portrait(d, ang, hgt, w)`：独立相机渲一帧回 dataURL，取证/特写用（世界视角里人只有几十像素）。

## 三、判据（`scripts/r164_human.py`，9/9 通过）

`RESULT {"ok": true, "checks": {"height_ok": true, "feet_on_ground": true, "kick_leg_raised": true,
"kick_knee_straight": true, "wave_arm_up": true, "cat_ears_tail": true, "recolor_pixels": 6.9,
"recolor_works": true, "dialogue_reply": true}}`

- bbox 高 1.687（身高 1.68，7.3 头身）；`bbox.min.y` 与站位面高差 < 0.06；
- 踢腿 `thRx -2.39`（腿抬 137°）、`knR 0.05`（支撑腿直）；挥手 `shRz 2.119`；
- 换装像素差 6.9（远高于阈值 3，证明真的换了材质）；换猫后耳/吻部/尾全在；
- 对话回帖 2 行、末行是精灵的落地计划。

## 四、截图

`docs/screenshots/r164-{front,side,gi-kick-side,talk}.png` 世界视角；
`r164-p-{face,body,side,gi,kick,wave,walk,sit,phone,bow,cat,cat-body,dog}.png` 特写；
`r164-wear-{a,b}.png` 换装前后。共 17 张，机位参数都在脚本里。

## 五、还没做的（下一轮的入口）

1. 布料没有褶皱与贴图，肩袖还是"几个分件拼出来的"——要上布纹法线/顶点 AO 才谈得上"像人"。
2. 头是光滑蛋形，五官靠贴片；要下颌线/颧骨就得换 LatheGeometry 或低模人头 asset。
3. 换装只有接口，没有衣柜 UI；"所有人"目前是参数化（身高/体型/配色）而不是任意人脸。
4. 拟人动物是"人头兽面 + 人身体"，不是四足。
5. 与 GUIDE 机器人（SP）并存：SP 继续做改世界的活，HUM 代表"我在这里"，这一分工还没向用户确认。
