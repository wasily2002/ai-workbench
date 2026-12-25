# R128c 报告：精灵选址落进别人楼里（R128b 遗留第一项）＋跟拍改成真正的第三人称

日期：2026-12-25　范围：`hud/universe3d.html`

## 一、自检发现的问题

| # | 问题 | 证据 | 处置 |
|---|---|---|---|
| 1 | 选址只查 `surface.buildings`，**流式卫星地块 `surface.areaBuildings` 与精灵自建 `SP.blds` 都不在其中** —— 扫描说"空地"，实际那里有栋 100 m 楼 | R128b 精灵落在 `(-52,-46)`，跟拍整面立面糊死 | 新增 `spAllBlds()` 统一三份楼集，`busy/shadowDeg/wallDepth` 全改用它 |
| 2 | 满区兜底直接给 `(-24 - blds*14, home.z)`，**没过 `busy()`** | 一栋楼盖在附近时，兜底点正落在楼里 | 兜底改为沿 -x 每 9 m 扫 48 格，取第一个真空地 |
| 3 | 没有"净空"判据：压不到楼的天井也能选上，站进去没人看得见 | R128b 的 `-52/-46` 就是夹缝 | 新增 `openScore`：8 方位 × 26 m 用 `spBlocked` 探一遍，被挡方向 ≥4 直接淘汰，其余按 0.7 权重计分 |
| 4 | 精灵站位 `SP.post = 落点 ± (hw+6)` 没校验撞楼 —— "它站在别人楼里面" | 同上 | 加避楼循环（撞楼就往自家方向再推 7 m，最多 6 次） |
| 5 | 取景中心取"精灵↔楼"的**中点**，那个点常落在新楼体内，视线直接穿进楼 | 截图 c2：满屏立面 | 施工档取景中心 = 精灵本人；完工档才看整栋 |
| 6 | 跟拍用 `spPickCam` 的俯角（0.62~1.45），对 1.6 m 的精灵就是航拍，人只有十几像素 | 截图 c1/c2 | 新增 `spFollowCam()`：第三人称，水平 14 m、机位只比人高 1.6 / 5 / 10 m |
| 7 | 机位撞行道树：树冠带（离地 3.2~7.5 m）糊满画面；树干正杵在精灵身上 | 截图 c3（满屏树叶）、c4（树干居中） | `spFollowCam` 从 `surface.treeMeshes[0]` 取近处树位：冠带 +6 罚分、机位贴树 2.4 m 内 +8、树干挡视线 +20 |

## 二、连带的 UI/文案

选址理由（面板预演卡上那句）新增第四条：**「四周 n/8 个方向 26 m 内没有楼挡，站在这里谁都看得见」** ——
用户要的是"它讲为什么放这儿"，夹缝地现在是可量、可解释地排除掉的，不再靠运气。

## 三、取证

`scripts/r128b_watch.py --port 9484`（脚本本身没改，靠 `__uni3d.followShot(w, forceWork)`）

```
blocks: 1 sizes: [586576]   bad blocks: 0
work:  state=work  watch={x:-60,z:-46,h:40}
fsdbg: {"st":"done","tg2":true,"fp":[-43.4,12.2,-54.9],"ty":10.6,
        "tgt":[-60,-46],"post":[-46,-41.2]}
exceptions: []
```

- 精灵站位从 `(-38,-41)`（贴在新楼里）改到 `(-46,-41.2)`（新楼外 6 m）。
- 机位 `(-43.4,12.2,-54.9)`，14 m 平视，画面里同时有精灵、新楼立面、街面商铺，树干与树冠都不在视野中间。
- 截图：`docs/screenshots/r128c-follow.png`（跟拍现场）、`r128c-site.png`（工地独立取图）。

## 四、未解决

1. 星系图仍无行星轨道线（`targets` 只有 `x/z/r`，缺轨道参数）。
2. 立面重复感（新楼是密格窗一整片，R122 的"楼层色差带 + 脏污 + 按楼 hash 平移 worldUV"只在主城楼生效，精灵新建的楼没接）。
3. 行人纸片盒、树"棒棒糖"、草荧光绿碎片、蓝色路牌空白板。
4. 天空穹顶个别角度露白色斜三角接缝。
5. `pytest` 自 R112 未跑；`scripts/acceptance_matrix.py`（26 项）自 R105 未跑。

## 五、验收

```powershell
cd D:\wasily-work\ai-workbench
$env:TEMP='D:\wbshots\tmp'; $env:TMP='D:\wbshots\tmp'; $env:WB_SHOT_DIR='D:\wbshots'
& .venv\Scripts\python.exe -m uvicorn app.main:app --port 8010
& .venv\Scripts\python.exe scripts\r128b_watch.py --port 9446
# 期望：fsdbg.tg2=true、fp 与 post 相距 ~14 m、fp.y ≈ 地面+1.6~10、exceptions: []
```
