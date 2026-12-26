# R135：行人走姿收口（腿交替 / 抬脚 / 鞋 / 头身比）+ 取证链两个新口

R134 报告里列的「已知限制第一条：行人两条腿同步起伏，近景偏滑步」，本轮解决。

---

## 一、改了什么

### 1. 两条腿拆成两个 InstancedMesh，按相位交替

- 原来：腿是一块几何（两条 0.135 的盒子合并），一次 `setMatrixAt` 写一个矩阵 —— **两条腿永远同步**，
  上下一起 bob，近景就是「在地上滑行」。
- 现在：`legLGeo` / `legRGeo` 各自一条腿（+ 鞋），`walkPeds` 的 `put()` 里各写一个矩阵：

  ```
  左腿：位置 + forward * swing       抬升 max(0, swing) * 0.34
  右腿：位置 - forward * swing       抬升 max(0, -swing) * 0.34
  ```

  `forward = (sin yaw, 0, cos yaw)`（局部 +z 经 yaw 旋转），`swing = sin(clock*5.2 + i) * 0.13`。
  步幅 0.13 m、抬脚 4.4 cm —— 和真人走路的量级同一档。
  过街时同样摆，**站在路缘等红灯时 swing 传 0**（站着不许滑步）。

### 2. 补上「鞋」，把腿顶到躯干

- 腿原来只有 0.88 高、躯干底在 0.94 —— 中间 **0.06 m 的缝**，近景读成「两根柱子悬在身体下面」。
- 腿高改 0.945（顶到 0.94 的躯干底），并在脚底加一块 `0.168 × 0.078 × 0.262`（前伸 0.04）的鞋。
- 鞋跟鞋一起摆：迈到前面的那条腿，鞋也跟着前伸 —— 这是「在迈步」最直接的读数。

### 3. 头身比：8.4 头身 → 7.1 头身

- r=0.10（Ø0.20 / 身高 1.68）= 8.4 头身。8 m 外没问题，5 m 近景读成「细杆顶小球」。
- 真人 7~7.5 头身，取 Ø0.235（r=0.1175），中心抬到 1.5625 保持总高 1.68。
- R105 的「深发色压白球」结论保持不变，只是放大 17%。

### 4. 取证口（页面侧）

- `__uni3d.pedAt()`：返回前 8 个行人的世界坐标 + `alongZ / dir / crossing / wait`。
- `__uni3d.pedShot(x, z, alongZ, dist, w)`：**垂直于行进方向**的侧面平视机位，直渲一张 dataURL。
  行人没有独立 mesh，`spShotAt` 的机位由 `spPickCam` 按遮挡自主挑，经常拍到正面 —— 正面两条腿被躯干完全遮住，等于拍不到证据。

---

## 二、试过但回退的

**把手臂也拆成两个 InstancedMesh 绕肩摆动**（静态双臂确实是「滑步感」的另一半）。回退原因：

- 躯干几何的实例色走 `setColorAt(palette[i])`；臂要「同色暗一档」就得自己算 `palette × 0.8` 再 `setColorAt`。
- 实拍结果：臂在近景里读成一块**比躯干更亮**的斜板（`instanceColor` 没按预期生效时退回白色），
  比不动更假。已在 `buildPeds` 留注释说明。
- 结论：近景的「在走路」目前由**腿交替 + 抬脚 + 鞋**承担，这是可靠的那一半；摆臂要做得对，
  得让臂与躯干共用同一套几何/实例色体系（例如整身换 SkinnedMesh），不是这一轮的范围。

---

## 三、踩到的坑（重要）

| # | 坑 | 正解 |
|---|---|---|
| 1 | 用 Edit 给 `__uni3d` 加 `pedAt` 时，把 `surface: () => ({ ... })` 的闭合 `})` 一起吃掉了，`pedAt` 落进了 `surface()` 返回的对象里；**`jscheck` 依然 `blocks: 1 / bad blocks: 0` 通过**（语法合法），但运行期 `window.__uni3d.surface` 是 undefined，页面进不去 | 改完 `__uni3d` 这种大对象后，除了语法自检，必须**实测一次 `__uni3d.surface()`**；闭合符号被吞是「语法合法、语义全错」 |
| 2 | SwiftShader 下 headless 反复在「进 ground 后 1~3 s」断 CDP（`no close frame received or sent`），连 `--phase portrait` 都跑不完，一度误判为自己改崩 | 本机有 Intel Iris Xe + MX450，headless **可以用真 GPU**：`--use-gl=angle --use-angle=d3d11 --enable-gpu-rasterization --ignore-gpu-blocklist`。启用后同一轮取证一次跑完（脚本加 `--gpu`）。仍是概率性，失败重试 2 次即可 |
| 3 | 行人过街时朝向会转 90°，侧面机位（沿 z 的行人从 +x 拍）就变成**正面**，两条腿被躯干吃掉，看起来像「腿没生效」 | `pedAt()` 暴露 `crossing / wait`，取证只挑「沿街直走、没在过街、没在等灯」的人 |
| 4 | 一次「腿重叠」的截图其实是**相位正好过零点**（两腿在交叉瞬间重合），不是没摆 | 取证拍两张不同相位；`ped-a`（重叠）= 交叉瞬间，`ped-b`（分开）= 迈步中，两张合起来才是交替证据 |
| 5 | 有 9 个残留 headless chrome 进程占掉 12 GB 内存（空闲只剩 3.8 GB） | `Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" | Where CommandLine -match 'remote-debugging-port\\|--headless'` 清理；`Get-Process chrome` 拿不到 CommandLine |

---

## 四、验收

- `jscheck`：`blocks: 1 / sizes: [626389] / bad blocks: 0`
- 取证（`scripts/r133_spirit.py --phase ped --gpu`，tier=high，1280×800）：
  - `docs/screenshots/r135-ped-a.png`：5 m 侧面，两腿在交叉瞬间（一条腿的鞋正从后面越过）
  - `docs/screenshots/r135-ped-b.png`：5 m 侧面，两腿明显前后分开、前腿鞋前伸抬离地面
  - `docs/screenshots/r135-ped-far.png`：9 m，两条腿的分缝仍可辨
- `exceptions: []`

---

## 五、已知限制 / 下一步

1. 手臂仍是静态（见第二节回退原因）。
2. 井盖 / 垃圾桶 / 消防栓仍是低面数圆柱，近景（<3 m）能看出棱。
3. 路人头上没有头发/帽子区分，460 个实例共用同一个深色球。
4. SwiftShader 下仍会随机崩，取证请用 `--gpu`；`--gpu` 在没有可用 GPU 的机器上要退回 `--use-angle=swiftshader`。
