# R128b 报告：精灵施工"看得见"＋星系图随镜头旋转

日期：2026-12-25　范围：`hud/universe3d.html`（单文件内联）+ `scripts/r128b_watch.py`

## 一、本轮自检发现的问题（工程师视角）

| # | 问题 | 证据 | 处置 |
|---|---|---|---|
| 1 | 跟拍分支写在 `else if` 链里，一帧只命中 1 次，之后相机又被后面的分支写回玩家 | 探针 `__followHit` 全程 = 1，`dist.follow=true` 但画面不动 | 把 `SP.follow && SP.watch` 提到 `surface.mode==='ground'` 分支最前，`return` 掉后续所有机位 |
| 2 | 跟拍距离用 `h*2+22`=102 m、俯角 0.62，只能看见屋顶，施工现场挤出画面 | 3 张 80~102 m 截图全是俯视屋顶 | 分两档：施工中 30 m 看人、完工后 `h*1.35+26` 看整栋 |
| 3 | 取景中心是楼的**落点**，精灵一直钉在 `SP_HOME` 门口（74 米外），画面里根本没有"它在干" | `fsdbg.tgt=[-52,-46]`、`post=null` | 新增 `SP.post`：施工时精灵走到工地边角（楼基座外 6 m），取景中心改为"精灵↔楼"中点 |
| 4 | `spPickCam` 的遮挡只查 `surface.buildings`，**精灵自己盖的楼不算**，于是"机位正对工地"却整面立面糊死镜头 | 近景帧被一栋深灰密格窗楼填满 | `spPickCam` 合并 `SP.blds` 到遮挡集 |
| 5 | 结果标记是荧光翠绿 `0x15803d`，在蓝黑主色系里最跳 | 截图 | 换品牌蓝 `0x2f6bff` |
| 6 | 四阶段 430 ms/段，用户来不及点「去看它干活」 | — | 1100 ms/段、阶段间 600 ms |

## 二、美工视角

- 顶栏仍只有标题 + 3 个状态徽标（R127c 已收口，本轮未回退）。
- 「去看它干活」按钮、`#spMini` 施工胶囊、`#spTgt` 工地方位箭头三者配色统一取蓝黑主色，与 CTA 一致。
- 已知未解决：工地所在位置在密楼夹缝里（`(-52,-46)` 四周被楼包围），跟拍镜头无论怎么挑方位都会被楼填满 —— 这是**选址产物**问题，不是镜头问题，见第四节。

## 三、取证

脚本：`scripts/r128b_watch.py --port 9478`

```
fsdbg: {"st":"idle","tg2":true,"fp":[-22,38.7,-39.2],"ty":16.2,
        "tgt":[-52,-46],"mid":[-45,-43.6],"post":[-38,-41.2]}
dist:  {"follow":true,"cam":[26.1,127.9,-31],"hits":1,...}
exceptions: []
```

- `__uni3d.followShot(w, forceWork)`：**新加的取证钩子**。SwiftShader 一帧 2–3 s、合成器还滞后好几帧，
  `Page.captureScreenshot` 拍到的永远是点击前那一帧（这就是前 30 多次"跟拍没生效"的真凶）。
  `followShot` 直接按跟拍机位渲一帧并 `toDataURL` 回传，取证不看合成器脸色；`forceWork` 参数把
  "施工中近景档"钉死，因为这一帧要渲 3 s，渲完施工早结束了。
- 截图：`docs/screenshots/r128b-watch-plan.png`（预演卡 + 按钮）、`r128b-site.png`（工地独立取图）、
  `r128-map-rot.png`（星系图旋转回归）。

## 四、未解决（下一轮第一件事）

1. **选址落进密楼夹缝**：`(-52,-46)` 周围 20 m 内全是既有楼，任何机位都拍不到精灵。根因是
   `spSite()` 的 `busy()` 只查当前已加载区块的 `surface.buildings`；流式加载的邻区楼不在其中。
   修法：把 `busy/shadowDeg` 改成查"路网格 + 全城已生成楼（含邻区）"，或直接按 120 m 路网取
   "距任何楼 ≥ 1.5×hw+8" 的地块。
2. 星系图仍无行星轨道线（`targets` 只有 `x/z/r`，缺轨道参数）。
3. 机号 decal 在追尾机位读不清；`noz` 端面侧后方露空心管。
4. 存量画质：立面重复感（楼层色差带 + 脏污 + 按楼 hash 平移 worldUV）、行人纸片盒、树"棒棒糖"、
   草荧光绿、蓝色路牌空白板。
5. 天空穹顶个别角度露白色斜三角接缝。

## 五、验收命令

```powershell
cd D:\wasily-work\ai-workbench
$env:TEMP='D:\wbshots\tmp'; $env:TMP='D:\wbshots\tmp'; $env:WB_SHOT_DIR='D:\wbshots'
& .venv\Scripts\python.exe -m uvicorn app.main:app --port 8010
# 另开一个窗口
& .venv\Scripts\python.exe scripts\r128b_watch.py --port 9446
# 期望：dist.follow=true；follow-shot 写出 ~50–80KB JPEG；exceptions: []
```
