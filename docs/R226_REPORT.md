# R226 报告 · 跟船机位改成「追尾跟转」+ 机身侧倾

**用户原话**（R224 遗留待定项）：「跟船机位不随船头转，飞大角度时飞船会侧着飞 —— 这个要处理」。

**结论**：已改。机位方位角现在默认追着船尾走（`h + π`，时间常数 0.35 s），船头恒朝屏幕上方；转向的反馈交给世界旋转 + 机身侧倾（±17°）。拖拽立即释放成自由视角，`H` 归位重新接管。`scripts/r226_cam.py` **14/14 PASS**，R224 的转向方向测试回归仍 **7/7 PASS**（把机位释放成固定后再验世界坐标约定）。

---

## 1. 原来为什么「侧着飞」

`updateCamera()` 只跟船**位置**，不跟船**朝向**：

```js
const target = tmpV.set(ship.x, 4, ship.z);
const cx = target.x + Math.sin(cam.yaw) * Math.cos(cam.pitch) * back;   // cam.yaw 恒为初值
```

`cam.yaw` 只在两处被赋值：`resetCamera()`（归位）、拖拽。所以「船转了、机位不动」⇒ 玩家看到的是飞船在画面里横过来 —— 这就是「侧着飞」。R224 里我只是确认了转向符号没错（`A` → `h` 增大 = 机头向左偏），那个「向左偏」的判据本身就是在固定机位下才成立的观感，机位不跟随时它会一直偏下去（实测偏到 −457 px）。

## 2. 改法：追尾机位（chase cam）

```js
if (camFollow.on && !arrive.on) {
  const want = ship.heading + Math.PI;
  let d = want - cam.yaw;
  d = Math.atan2(Math.sin(d), Math.cos(d));          // 归一，否则跨 ±π 会绕一整圈
  cam.yaw += d * (1 - Math.exp(-dt / camFollow.tau)); // 指数趋近，tau = 0.35 s
}
```

三个必要细节，都是踩过的坑：

1. **最小角差**：直接 `want - cam.yaw` 在航向跨过 ±π 时差值是 ±2π 量级，机位会绕一圈而不是就近跟上。
2. **指数趋近而不是逐帧赋值**：逐帧 `cam.yaw = want` 会让机位和船头硬粘，转弯看上去是「世界瞬移一下」；`1 − e^(−dt/tau)` 才是与帧率无关的平滑跟随（第一版写了 `1 − 0.02^(dt/tau)`，实测时间常数只有 0.09 s，偏硬）。
3. **让位给抵达环绕**：载入/跃迁后有 2.6 s 的 `arrive` 环绕，它自己也写 `cam.yaw`。两边同时写会打架，所以 `arrive.on` 期间追尾让位 —— 取证脚本第一版就在这 2.6 s 里量了稳态，读到 `err = −0.11 rad`，对着代码才查出来是环绕动画的中间态，等它走完是 `−0.0001 rad`。

**拖拽 = 玩家要看，立刻放手**：`pointerdown` 后位移超过 3 px 就把 `camFollow.on = false` 并提示「自由视角（H 回到追船）」。否则松手后机位又慢慢飘回船尾，手感是「镜头跟你抢方向盘」。自由视角下继续转向**不会**被悄悄抢回（取证 ⑩）。

## 3. 补回「转弯看得见」：机身侧倾

机位追尾后，船头恒朝屏幕上方 ⇒ 转弯在画面里只剩「世界在转」，机身一点姿态都没有，观感像镜头在替玩家转方向盘。于是按转向角速度给机身一个侧倾：

- 模型局部 `+Z` 是机头；绕 `Z` 转 `θ>0` 会把 `+X` 抬起，而相机沿 `+Z` 看 ⇒ `+X` 在屏幕左侧，所以「左倾」要负角；`turn>0` = 左转 ⇒ `want = −0.55·turn`，限幅 ±0.30 rad（≈17°），时间常数 0.22 s。
- 侧倾必须在偏航**之后**作用，所以 `shipGroup.rotation.order = 'YXZ'`（默认 `XYZ` 会先侧倾再偏航，轴就歪了）。
- 实测：左转 700 ms 时 `roll = −0.285 rad（−16°，贴限幅）`，松手 1.3 s 后 `−0.002`（回正）。

## 4. 取证（`scripts/r226_cam.py`，14 项，API ∩ 页面双通道）

| # | 判据 | 实测 |
|---|---|---|
| ① | 抵达环绕走完后机位方位 = 船尾方向 | `err −0.0001 rad` |
| ② | `A` 仍使 `h` 增大（R224 坐标约定不变） | `h 0.000 → 1.551` |
| ③ | 机位跟着航向转（不是船自己转、相机不动） | `ΔcamYaw +1.530` vs `Δh +1.551`，差 0.021 |
| ④ | 转向后机位收敛回船尾 | `err +0.020 rad` |
| ⑤ | 左转 66° 后船头尖仍在屏幕正中 | `x −6.6 px`（旧行为 −457 px） |
| ⑥ | 船头尖投影在船体**上方**（机位确在船尾后方） | `y −93.2 px` |
| ⑦ | 转向反馈由世界旋转承担 | 同一目标天体 `x −84 → +880 px` |
| ⑧ | 右转同理 | `Δh −3.06`，`err −0.021`，`x +6.9 px` |
| ⑨ | 左转时机身左倾、松手回正 | `roll −0.285 rad（−16°）` → `−0.002` |
| ⑩ | 拖拽释放自由视角；自由视角下转向不被抢回 | `on=false`，`err +1.15 / +2.32 rad` |
| ⑪ | `H` 归位后重新接管 | `on=true`，`err 0.0000` |
| ⑫⑬ | **A/B 对照**（同航向 `h=1.15`、同距离 110） | 固定机位 `x −456.9 px`（侧着飞）；追尾 `x −4.3 px, y −191.9 px`（船头朝上）|
| ⑭ | 无 JS 报错 | `[]` |

回归：`scripts/r224_ui.py` **7/7 PASS**。它验的是「世界坐标约定（哪边是左）」，不是机位行为，所以脚本里显式 `setCamFollow(false)` 释放成固定机位再量 —— 否则「船头偏到左侧」这条判据在追尾机位下必然读成 0。同时给该脚本加了 `WB_BASE` 环境变量覆盖（原来硬编码 8034）。

## 5. 留着的取舍

- 追尾是**方位角跟随**，`cam.pitch`（俯仰）与 `cam.dist`（距离）仍归玩家（拖拽/滚轮），不受航向影响 —— 空中翻滚时画面不跟着翻，避免晕。
- 侧倾只给到 ±17°，是「有姿态、但不夸张」的量；真要战斗机那种大坡度得把限幅放开，观感会变成街机，没做。
- 自由视角与追尾之间没有自动回位（只有 `H`），这是有意的：自动回位等于玩家一动就被抢镜头。

## 6. 截图

| 文件 | 内容 |
|---|---|
| `docs/screenshots/r226-a-chase-init.png` | 追尾机位初始态（抵达环绕走完后，机位正对船尾） |
| `docs/screenshots/r226-h-fixed-cam-sideways.png` | **旧行为对照**：固定机位 + 机头偏 66° ⇒ 飞船横过来（鼻锥朝屏幕左侧） |
| `docs/screenshots/r226-i-chase-same-heading.png` | **新行为**：同一航向下追尾跟转 ⇒ 从船尾正视，机头朝屏幕上方 |
| `docs/screenshots/r226-f-bank-left.png` | 左转中特写（距离 110）：机身左倾 −16°，画面里能看出转弯姿态 |
| `docs/screenshots/r226-g-bank-released.png` | 松手后机身回正 |
| `docs/screenshots/r226-d-free-look.png` | 拖拽后的自由视角（机位不再跟船尾） |
| `docs/screenshots/r226-selftest.txt` | 14 项自检逐条结果 |

## 7. 复跑

```powershell
cd D:\wasily-work\ai-workbench
$env:WORKBENCH_WORKSPACE='D:\wbshots\r226ws'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8036
# 另开一个终端
$env:PYTHONPATH='D:\wasily-work\ai-workbench'; $env:PYTHONIOENCODING='utf-8'
$env:WB_BASE='http://127.0.0.1:8036'; $env:WB_SHOT_DIR='D:\wbshots'
.\.venv\Scripts\python.exe scripts\r226_cam.py     # 14/14
.\.venv\Scripts\python.exe scripts\r224_ui.py      # 7/7 回归（脚本内已释放成固定机位）
```
