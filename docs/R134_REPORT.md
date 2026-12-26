# R134 · 街面存量画质收口：市政路牌、行人腿、近景取证口

日期：2026-12-26
文件：`hud/universe3d.html`（`buildStreetProps` / `buildPeds` / `spShotAt` / `__uni3d.surface`）
截图：`docs/screenshots/r134-sign.png`（牌面近景 6 m）、`docs/screenshots/r134-sign-far.png`（18 m）

## 1. 这轮修的是什么（都是「一眼看出是假的」）

R133 的街景帧里最扎眼的三处不是楼，是小物件：

| 问题 | 之前 | 现在 |
| --- | --- | --- |
| 市政路牌 | 牌面是纯色 Box（`BoxGeometry(0.05,0.52,0.72)` + `0x2a6fb8`），3 m 外就是一块**空白蓝板** | 牌面改 1.15×0.72 m 平面 + canvas 贴图：白框 + 直行箭头 + 「致远大道 / ZHIYUAN AVE.」 |
| 牌面朝向 | `yaw` 恒为 0，牌面永远朝 ±x。沿 x 走的那些街，牌子侧对车道，只能看见 5 cm 板边 | `yaw = axis === 0 ? 0 : Math.PI/2`，每块牌子正面朝来车 |
| 牌面被杆劈开 | 牌面中心正好落在杆轴上，正面看杆把路名切成两半 | 牌面沿法线前移 0.05 m，贴到杆侧（真实指路牌就是这么装的） |
| 行人腿 | 一块 0.32 m 宽的整板，8 m 外读成「穿了条裙子」 | 拆成两条 0.135 m 的腿，中间留 0.038 的缝 |

## 2. 顺带补的两个工程口

- **`spShotAt` 最小距离 18 m → 3 m**：原来这个取证口只能拍楼，路牌 / 井盖 / 消防栓这类 2~3 m 的构件根本拍不到，所以它们错了很久也没被发现。原有调用方传的都 ≥18 m，行为不变。
- **`__uni3d.surface()` 暴露 `signAt`**：`buildStreetProps` 把前 12 块路牌的位置记进 `surface.signAt`，快照里带出来。起因是取证要靠遍历场景找牌，结果连续两轮拍到的是**路面标线**和**草地块**（都是 `PlaneGeometry`），见坑 3。

## 3. 坑（错因 → 做法）

| # | 错因 | 做法 |
| --- | --- | --- |
| 1 | `InstancedMesh` 不支持材质数组，`BoxGeometry` 六面各给贴图这条路走不通 | 牌面从 Box 改 `PlaneGeometry` + `side: DoubleSide`（真实牌板也只有 3 mm） |
| 2 | 牌面法线要朝杆的侧向，几何必须自己转 | `signGeo.rotateY(Math.PI/2)`，与杆的朝向对齐后再 `translate` |
| 3 | 场景里 `PlaneGeometry` 很多（路面标线、草地块），按「宽 ≥1.10 + 竖直面」过滤仍误命中草地 | 别猜：构建时记 `signAt`，取证直接读坐标 |
| 4 | `__uni3d.surface()` 返回的是**快照对象**，不是 `surface` 本身 —— 我一度以为 `buildStreetProps` 没执行（`propCount` 读成 `undefined`） | 要取证的新字段必须加进快照里 |
| 5 | 拍牌面用了实例矩阵的平移当目标点，那是**杆底**，画面里牌被裁在顶部 | 目标点取 `p.y + 2.30`（牌面中心） |
| 6 | headless Chrome 连跑会断 CDP（`no close frame received`） | ① 先杀残留 `chrome.exe --remote-debugging-port`；② 加 `--disable-dev-shm-usage --renderer-process-limit=1 --js-flags=--max-old-space-size=512`；③ WebSocket 关心跳 `ping_interval=None`；④ 取证按 `--phase portrait / tail / face / sign` 分段跑 |
| 7 | `D:\wbshots` 下积了 196 个 `cdp-*` 临时 profile 目录 | 每轮跑前清一次（`Remove-Item D:\wbshots\cdp-* -Recurse`），清理本身要一两分钟 |
| 8 | 断言会 `SystemExit` 的分段脚本，改完判据记得同步改（牌面从 0.86 改 1.15 后脚本报 `no-sign`） | 判据跟着几何参数走，别写死旧尺寸 |

## 4. 验收

- `jscheck`：`blocks: 1 / sizes: [622468] / bad blocks: 0`
- 近景（6 m）：白框、箭头、「致远大道」、英文副标都读得出，杆不再穿板
- 中景（18 m）：牌面呈蓝底白框，与周边灰路面分开
- 取证 `exceptions: []`

## 5. 已知限制 / 下一步

- 行人两条腿的**交替摆动**没做（现在整腿组同步小幅起伏）——远处看不出，近景仍偏「滑步」。要做就得把腿拆成左右两个 InstancedMesh 并按相位写矩阵。
- 牌名只有一套（「致远大道」）。真要商用，牌名应从世界数据集里的街道名来，并按方向给不同箭头。
- 井盖 / 垃圾桶 / 消防栓仍是低面数圆柱，近景（<3 m）能看出棱。
- 精灵形象（R133 GUIDE）用户尚未反馈，是否继续在这版上改仍未定。
