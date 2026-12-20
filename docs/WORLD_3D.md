# 三维世界（第一人称漫游 + 图书馆阅读）

页面：`/hud/world3d.html` · 脚本：`/hud/js/world3d.js` · 渲染：本地 `three.min.js`（`/static/vendor/`，UMD 全局 `THREE`）

工作台「世界」视图右上角的 **进入三维世界** 按钮即入口（新窗口打开）。该页是纯静态页，不调用后端 API、不需要 token。

## 一、操作方式（CS / 迷你世界一类）

| 动作 | 默认键 | 说明 |
| --- | --- | --- |
| 前进 / 后退 / 左移 / 右移 | `W` `S` `A` `D` | 相对视角移动，速度按地面/空中加速度渐进 |
| 跳跃 | `Space` | 起跳初速 7.0、重力 22，落到脚下最高可站面 |
| 蹲下 | `C` | 眼高 1.62 → 1.02，移速降到 2.1，不可跳跃 |
| 冲刺 | `Shift` | 移速 4.3 → 7.2 |
| 拿起 / 交互 | `E` | 准星命中 3.4m 内的书即可拿起 |
| 放回 | `F` | 手持书放回原位（回到书架层位） |
| 打开阅读 | 鼠标左键 | 手持书时打开双页阅读器 |
| 翻页 | `←` `→` 或 `A` `D` | 阅读器内翻页，带纸张翻转动效与翻页声 |
| 切换视角 | `V` | 第一人称 ↔ 第三人称（视觉上能看到自己的身体），也可在系统设置里勾选 |
| 合上 / 游戏菜单 | `Esc` | 阅读中合上书；漫游中呼出**游戏菜单**（继续游戏 / 系统设置 / 返回工作台） |

进入页面后先点 **进入世界**，浏览器会请求指针锁（Pointer Lock）。

`Esc` 按 CS 式两级菜单工作，全程可用键位设置里的 `settings` 键替代：

| 当前位置 | 按 `Esc` | 结果 |
| --- | --- | --- |
| 漫游中 | Esc | 释放鼠标 → 游戏菜单（游戏暂停） |
| 游戏菜单 | Esc | 直接返回游戏（重新请求指针锁） |
| 系统设置 | Esc | 回到游戏菜单（上一级），不回游戏 |
| 阅读器中 | Esc | 先合上书，回到漫游 |

菜单状态由 `menuState`（`none` / `menu` / `settings`）统一驱动 `setMenu()`，`paused` 与 `active()` 的判断同步；页面加载后初始为 `none`，不会自己弹菜单。

**输入可用性（走不动的主要来源）**：

- `active() = (locked || softActive || forceActive) && !paused && !reading`。`softActive` 在点「进入世界」时置真，之后一直保持——浏览器因 Esc 退出锁或拒绝重新上锁时，WASD 依然能走，只有转视角需要指针锁。
- `resumeGame()` 会立即尝试上锁，并在 320ms / 1100ms 静默重试两次（Chrome 对 Esc 退出后的重新上锁有冷却期），1.7s 后仍未锁上就提示「点一下画面继续转视角」。
- `pointerlockchange` 里有 `unlockGuard` 守卫：我们自己调用 `exitPointerLock()`（出菜单、打开书）后 1.2s 内到达的解锁事件不再弹菜单，否则「继续游戏」会被延迟事件立刻弹回菜单，表现就是按键没反应。

设置面板按现代游戏习惯分四个页签：**画面**（预设 / 渲染精细度 / 视野 / 阴影）、**操作**（灵敏度 / 反转 Y / 第三人称）、**音频**（音量）、**键位**（两列并排，11 项）。整块面板一屏放得下，**没有任何滚动条**：`.tabpane.on` 统一 330px 最小高度，四个页签切换时面板高度不变，`overflow` 保持 visible。

键位全部可改：游戏菜单 → 系统设置 → 键位页签 → 逐项点按后按下新键即可重绑，写入 `localStorage.wb_world_settings`。

### 第一 / 第三人称

- 相机 yaw=0 看 -z，前进方向 = `(-sin yaw, -cos yaw)`，右方向 = `(cos yaw, -sin yaw)`；输入换算为
  `wx = ix·cos + iz·sin`、`wz = -ix·sin + iz·cos`（早期写成 `ix·cos - iz·sin` / `ix·sin + iz·cos`，
  在朝 ±z 时恰好看不出问题，一进图书馆面向 ±x 就前后左右全反，已修）。
- 第三人称：相机沿视线反方向后退 3.4m（蹲下 2.4m），过肩右偏 0.42m、抬高 0.12m；后退路径上按 0.15m 步长做
  `colliders` 点检测（`blockedAt`），遇墙自动收近，最低 0.7m，因此贴墙时不穿墙也不糊住整个画面。
- 第三人称会显示身体（躯干圆柱 + 肩板 + 头部 + 双腿 + 面罩光条，蹲下整体压缩到 0.82），手里的书挂到 `avatarBook`，
  第一人称则回到相机前的 `heldGroup`。
- 交互射线 `eyeRay()` 始终从玩家眼位沿视线发出，所以第三人称下 `E` 拿书照样命中，不会被自己的身体或脑后墙挡住。

## 二、世界内容

- 120×120 地面 + 网格光带 + 24×24 广场，广场有灯柱、长椅、集装箱、中央方尖碑与 `AI WORKBENCH` 招牌。
- **图书馆**（`0, 12`，18×14×4.6，门洞 3.0m，有屋顶）：
  - 书架：左墙 4 组（3.1m 长 × 2.6m 高 × 4 层）、右墙 4 组同规格、后墙通长一排（11m × 2.9m × 5 层）、厅中两座背靠背矮架（2.4m × 1.9m × 3 层）；每层按 0.34m 间距排满，合计约 **360 本**，共 49 个层位。
  - 书架结构：背板 + 两侧立板 + 踢脚 + 顶冠 + 每米一道竖向中立板，正面敞开；`axis` 参数让同一套 `shelfUnit()` 既造沿 z 排的靠墙架，也造沿 x 排的后墙通长架。
  - 书：书脊 8 种配色、高度按 0.82–1.0 随机浮动；BoxGeometry 顶面单独用书页白材质，近看有纸张切口。
  - 阅读区：阅读台 2.6×1.1 + 两把椅子 + 摊开的书 + 摞书 + 暖光台灯；室内 4 盏暖光。
- **议事厅**（`-16, 6`）与 **工坊**（`16, 6`）：9×8×3.8，均有门洞、屋顶与室内家具，可走进去。
- 六本书的真实正文：合规清单·玩具出口、MES 数据模型、会议纪要 12-20、报价规则说明、世界账本白皮书、节点接口约定。

碰撞体为 AABB 数组（`colliders`），`box()` 造盒子时自动登记；玩家分轴推离，台阶容差 0.35m，所以门口台阶可以直接走上去。书架整组额外加了挡人盒，避免钻进书里。

## 三、翻书（真实感）

- 正文字数按 170 字/页切分；书翻开时第 1 页在**右侧**（recto），左侧是环衬空白，和真书一致。
- 翻页用 `requestAnimationFrame` 手工补间（`rotateY` 0→-180°，560ms，ease-in-out），不依赖 CSS transition——某些合成器环境会直接跳到终点，实测会"瞬翻"。
- 翻页时叠加一层纸面明暗遮罩（`sin(π·p)`），并有双峰包络的纸质翻页声（WebAudio 带通噪声 + 双峰增益）。

### 鼠标拖动翻页 + 手部动作

- 在页面**下半部分**按下左键即可抓住纸页：右半页向左拖 = 往后翻，左半页向右拖 = 往前翻（上半页留给选正文，不抓）。
- 纸页跟手实时转：`p = 位移 / (0.52 × 书宽)`，`leafAt(leaf, dir, p)` 直接把 `rotateY` 设到 `-180·p`，明暗遮罩同步 `sin(π·p)·0.45`；松手时 `p ≥ 0.3` 就接着补间到 1 并落页，否则回弹到 0 并 `renderSpread(false)` 还原。
- 拖动时先把**翻过去后该露出的那页**用 `prerenderUnder(dir)` 垫在下面，所以纸页抬起来就能看到新页，不会出现空白块；拖动中 `#book` 关闭文字选区（`user-select:none` + `pointerdown.preventDefault()`）。
- 手部动作是一个跟着鼠标走的 SVG 手（`#hand`，`pointer-events:none`）：进入阅读器淡入，抓住纸页时旋转 -14°、放大 1.1 并加阴影，松手复原；`#reader.on #book` 隐藏系统光标，交互时只剩这只手。
- 键盘 `←` `→` / `A` `D`、底部「上一页 / 下一页」走同一套 `buildLeaf → prerenderUnder → animateLeaf → commitLeaf`，拖动与按钮共用状态机，`reader.busy` 互斥。

## 四、声音（全部实时合成，无音频素材）

`Audio` 对象基于 WebAudio：`step(run)` 脚步（带通噪声 900/1200Hz）、`jump()` 240→420Hz、`land()` 380Hz 低通噪声、`pick()` 三角波双音、`drop()` 420→200Hz、`page(dir)` 翻页、`click()` 界面点击。音量由设置里的 0–1 滑杆控制。

## 五、画质 / 分辨率

- 渲染像素 = `devicePixelRatio × renderScale`，上限 2（防高 DPI 手机爆显存）。
- `renderScale` 0.5–2.0 滑杆，实时显示当前实际渲染像素数；三档预设：**流畅** 0.6（关阴影）/ **标准** 1.0 / **精细** 1.6。
- FOV 60–110、灵敏度 0.3–2.5、阴影开关、Y 轴反转、音量，均即时生效并持久化。

## 六、验收与调试

页面暴露 `window.__WBWORLD__`：

```js
__WBWORLD__.start()                        // 跳过开始页进入世界
__WBWORLD__.teleport(x, z, yawDeg, pitchDeg)
__WBWORLD__.openBookAt(i)                  // 直接拿第 i 本并打开
__WBWORLD__.turn(1)                        // 翻一页（返回 Promise）
__WBWORLD__.state()                        // pos/yaw/eye/held/reading/fps/hint...
__WBWORLD__.force(true)                    // 无头环境拿不到指针锁时解除输入门控
__WBWORLD__.probe()                        // 准星射线命中情况
```

无头验收命令（`%TEMP%\` 下脚本，Chrome 需 `--enable-unsafe-swiftshader`）：

```powershell
node "$env:TEMP\shot_world3d.mjs" "C:\Program Files\Google\Chrome\Application\chrome.exe" 9505 out1.png out2.png out3.png out4.png
node "$env:TEMP\check_controls.mjs" "C:\Program Files\Google\Chrome\Application\chrome.exe" 9515   # 走/蹲/跳/拿/读/放
node "$env:TEMP\check_jump.mjs"     "C:\Program Files\Google\Chrome\Application\chrome.exe" 9525   # 跳跃抛物线落地
```

实测（headless + swiftshader，软件渲染约 20fps；真实 GPU 会更高）：

- 前进/冲刺位移随按键发生；蹲下 `eye=1.02`；跳跃 y 轨迹 `0.85 → 0.91（顶点）→ 0.68 → 0.22 → 0`，正常落地。
- 准星对准书架提示「按 E 拿起《…》」，`E` 后 `held` 有值，左键 `reading=true`，`Esc` 合上，`F` 后 `held=null`。
- 翻页中段 `getComputedStyle(.leaf).transform` 为中间值（`m11≈-0.68`），确认是补间而非瞬跳。

## 七、已知限制

- 移动端触屏摇杆未做（当前仅键鼠）。
- 取书 / 还书尚未写入世界账本事件（账本已有 `ai_organize` 等事件类型）。
- 无头软渲染 20fps 是 CPU 光栅化结果，非真机帧率。
