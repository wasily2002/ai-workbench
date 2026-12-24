# R115 报告：世界页「游戏外壳 + 精灵可撤销」与一批逻辑缺陷修复

> 本轮仍按你给的五条推进：工程师视角审业务逻辑、美工视角审画质、给问题与方案、自主决策改代码与 UI、全局统一。
> 需求原话锚点：「世界点开后顶部有一大堆菜单，我要的是和游戏里一样的方式」「精灵可以和我说他打算怎么做……最后交给我结果」「车……可以自己做，也可以选择系统默认，也可以是别人送」。

## 一、这一轮自己查出的问题（工程师视角）

| # | 问题（可复现） | 严重度 | 处理 |
|---|---|---|---|
| 1 | 顶栏还挂着「精灵 / 场景 / 工作台」三个按钮，本质还是"页面顶部的菜单条" | 体验结构 | 顶栏只留世界名 + 运行状态徽标；三个入口挪到右下角竖排方钮（图标在上、文字在下） |
| 2 | **一句两件事会吞掉一件**：「盖一栋楼……再给我一辆红色的车」——解析里 `楼` 与 `车` 互相排除，结果只落了车 | 业务正确性（重） | 去掉互斥；物品改按形状词（箱/柜/柱/球/物品）判定 |
| 3 | **颜色跨句串味**：同一句里有「蓝色的楼…红色的车」，楼被刷成红色（实测 `#8d3b34`） | 业务正确性（重） | 按句读 + 并列连词切段，颜色/尺寸/来源只取本段 |
| 4 | **精灵会卡死在"执行中"**：某一步抛异常（`surface.detail` 还没建好时挂载失败）→ 状态永远回不到待命，后续对话全被"我正在执行上一条"挡住 | 稳定性（重） | ① 挂载统一走 `spAttach/spDetach`，`detail` 未就绪时先挂 `scene`；② 每步包 try/catch，失败就明说并收回待命 |
| 5 | **撤销缺失**：只能清空整个世界（恢复默认），说错一句等于全丢 | 核心能力缺口 | `spUndo()`：数值回上一读数、增量物摘 mesh 并回收数据集；对话说「撤销」、面板「撤回一步」都能用 |
| 6 | 撤销楼时女儿墙/屋顶机组/接地阴影留在原地（成"浮空栏杆"） | 视觉/数据一致 | 整栋楼收进一个 `Group`，撤销只摘一个节点；`surface.buildings` 里对应 AABB 同时移除 |
| 7 | 结果帧只拍"最后一件"：先盖楼后给车，结果图只剩车 | 交付可信度 | 取体量最大那件为主角、镜头 +10%；多件时在每件顶上打指示柱 |
| 8 | 结果帧机位会钻进楼里（改过两版都撞墙，半屏一堵墙） | 视觉 | 改为「站在精灵这侧、沿街走廊后退」，不再穿楼 |

## 二、美工视角（本轮改了什么、没改什么）

- **新增**：结果帧指示柱（物件顶上，撤拍即清）；玩家新建建筑按 `(高,占地,基色)` 哈希在 **glass / stone / brick / metal 四套立面**里选一套，并对贴图开 4× 各向异性——同一栋楼每次重放仍同一套，但楼与楼之间不再是"同款复制"。
- **已知不达标（不粉饰）**：
  - 全城楼的立面贴图仍是同一张 1024²（本轮只给"精灵新建的楼"做了变体，存量城市还没做）；
  - 树冠还是 `leafCardGeometry(3)` 卡片簇，近景仍是绿色团块（两级 LOD 未做）；
  - 指示柱的绿色仍会偏白（ACES + 曝光 0.9 下饱和绿被推亮，已加 `toneMapped:false`，需要真机 GPU 复核）；
  - 街景路面颗粒重是 SwiftShader 噪点，不是贴图问题，真机待验。

## 三、改了哪些文件

| 文件 | 变更 |
|---|---|
| `hud/universe3d.html` | 新增 `.hudctl` 右下角按钮组（沿用 `#btnSpirit/#btnScene/#btnBack` 的 id，取证脚本无需改）；顶栏只留徽标；`spSet` 记 `prev`；新增 `spUndo/spMeshDispose/SP_UNDO_BASE`；`spAddBuilding` 收进 Group 并记 `bEntry`；`spBldMat` 四套立面 + 各向异性；`spParse` 分句作用域 + 去掉楼/车互斥；`spExecute` 结果帧取最大件、指示柱、每步 try/catch；`spMarkAdd/spMarkClear`；`spShotAt` 机位改到街道走廊并抬高到 `d*0.22`；`spChips` 增「撤销上一步」；面板「撤回一步」；`window.__wbSpirit.undo()` |
| `scripts/r112_spirit_shot.py` | 连撤两次并打印回执；打印精灵对话正文（用于定位"哪一步没落成"） |
| `scripts/r115_syntax.py` | 新增：抽出页面内联脚本交 `node --check`，防止改坏 45 万字符的脚本 |
| `docs/screenshots/r115-*.png` | 街景（新外壳）、规划卡、执行态、结果帧、撤销后 |

## 四、验收（可复制执行）

```powershell
cd D:\wasily-work\ai-workbench; $env:COGNITION_WEB='0'; $env:TEMP='D:\wtmp112'; $env:TMP=$env:TEMP
& ".venv\Scripts\python.exe" -m pytest -p no:cacheprovider -q tests\test_r66_globe_lod.py
& ".venv\Scripts\python.exe" scripts\r115_syntax.py
$env:WB_SHOT_DIR='C:\wbshots\shots'
& ".venv\Scripts\python.exe" scripts\r112_spirit_shot.py 10035 street "在街对面盖一栋楼，高 60 米，蓝色，自己做，再给我一辆红色的车"
```

预期：
- `6 passed`；`bad blocks: 0`；
- 对话回执两行（建筑 60 m 落在 x=-24.0、车落在 x=3.6）；
- `data` 里 `blds=[{h:60,w:16,color:'#3b5f8d',from:'self'}]`（蓝，不再被车染红）、`cars=[{color:'#c0392b'}]`；
- `undo.msgs` 两条：先撤车、再撤楼，撤完 `blds/items/cars` 全 0，状态回「待命」。

## 五、已知限制与下一轮候选

1. 存量城市立面仍是单套贴图（做 3–4 套按楼 id 复用，需拆两个 InstancedMesh，成本中等）；
2. 树冠两级 LOD（近景分枝卡、远景伞片）；
3. 街道层门洞进深 / 雨棚 / 店招灯箱；
4. 世界数据集仍只在 `localStorage`，未落后端、未签名（用户提过"区块链底座"）；
5. 密度滑杆只能降不能升（实例容量在 build 时固定）；
6. 结果帧指示柱配色需真机复核（当前偏白）；
7. 全量 pytest 自 R112 后未再跑；`acceptance_matrix.py` / `r93_audit.py` 自 R105 起未跑。

## 六、本轮踩到的工程坑（留给下一轮）

- **磁盘**：C 盘一度 0 字节，PowerShell 工具直接起不来（`create task output directory failed: 磁盘空间不足`），只能先删临时目录把 C 拉回 ~1 GB，D 盘只剩 60–90 MB。Chrome 取证单次要吃 ~300 MB，必须跑完 `Stop-Process chrome` 并删 `cdb-sp-*` profile。
- 磁盘满时 `Edit` 可能把目标文件截成 0；每次改完核对 `(Get-Item hud\universe3d.html).Length`（本轮 ~580 KB）。
- `PowerShell` 的 `.Replace()` 对含换行的长串在本文件上会静默不生效（CRLF 差异），改多行必须走 `Edit` 工具。
