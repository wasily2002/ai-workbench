# 场景主题（R50）：贴一张图 / 说一句话，把地表换成那套样子

用户原话：「场景是否可以修改，修改方式可以是多种多样的，可以在网络上一张图贴进去，然后通过平台带的 AI 完善。」

结论：现在有三种改法，都落在同一份**场景主题**上，主题按世界（`world_id`）存库，同一颗星球谁进来都是这套。

## 1. 三种改法

| 方式 | 入口 | 做了什么 |
| --- | --- | --- |
| 选预设 | 地表 HUD「场景」→ 预设行（6 套） | 直接套一套预设，可再手调、再存 |
| 贴一张图 | 「场景」→ 图片 URL 或选本机图 → 生成 | 服务端下载/解码 → 提上/中/下三段色与明度、饱和度、对比度 → 换算成整套主题，顺带把参考图存下来 |
| 说一句话 | 「场景」→ 输入框 → AI 完善 | 关键词规则先把「夜 / 黄昏 / 雾 / 雪 / 沙漠 / 加密楼群 / 冷 / 暖 / 亮 / 暗」落到参数上；本机 GGUF 模型只负责起名和写一句解读 |

手动区还有四个滑杆：雾、楼高、楼密、云；四个色块：天、地平线、地面、路面。

点「应用（预览）」只改本次画面；「存到这颗星球」才写库并设为该世界的生效主题；「恢复默认」清掉生效主题、回到这颗星球自带观感。

## 2. 一张图是怎么变成一套场景的

`app/scene_theme.py::analyze_image()`：

1. 图缩到 48×48（像素级细节对程序化地形没用，只用低频色块）；
2. 上段（0–30%）→ 天空，中段（30–52%）→ 地平线，下段（55–100%）→ 地面；
3. 全图求平均明度 `luma`、标准差 `contrast`、平均饱和度 `sat`；
4. `theme_from_palette()` 换算：
   - 天空：按 `luma` 提亮、按 `sat` 补饱和（照片的天空段含云，直接拿来会发灰）；
   - 地面：中档用图片地面色，低档 ×0.62、高档混一点雪色；
   - 路面：地面色去饱和后压向 `#22262a`，保证沥青色属于这张图；
   - 时段：`luma ≥ 0.58` 白天、`≥ 0.40` 晨/昏、`≥ 0.26` 黄昏、否则夜；
   - 雾：`1.55 − contrast×4`（对比越低越像阴天），夜间 +0.35；
   - 楼密/楼高：对比与饱和越高越密越高。

这一步**确定**：同一张图永远得到同一套主题（`test_palette_is_deterministic_and_time_of_day` 钉住），否则「上次那套好看」不可复现。

## 3. 一句话完善：规则必生效，模型只负责说人话

`refine()` 先跑关键词表（`_RULES`），例如：

- 「夜里一点，雾再重些」→ `hour=night`、`sunI 0.45`、地面 ×0.55、`fog ×1.6`；
- 「下雪的冬天」→ 地面混白 0.78、路面变灰、地平线提冷；
- 「楼再密一点，市中心那种」→ `bldgN +0.35`、`bldgH +0.35`、`sprawl +0.25`。

然后（可选）调 `app.ai_local.chat()`，只让它输出「不超过 14 字的场景名 ｜ 一句话画面描述」。
模型没装/太慢/输出不合法时，主题本身**一点都不受影响**，`meta.degraded` 如实告诉前端「这句话没识别出可执行项」。
之所以不让模型直接吐 JSON：1.5B 量化模型吐 JSON 的失败率太高，一次格式错就把整个场景搞坏，不可验收。

## 4. 前端怎么把它变成画面

`hud/universe3d.html`：

- `themeLook(kind)`：把主题合并成和 `SURFACE_KINDS` 同构的 look（三档地面色铺成四档色阶）；
- `surface.look`：天空穹顶（`buildSky`）和地形顶点色（`terrainShade`）都从这里取色
  —— 这两个函数拿不到局部变量，之前只改局部的 `look` 会让「天空还是白天的蓝、地面还是默认的绿」；
- 雾：`tier.fog × 主题 fog`（含下潜过程中按高度衰减那一份）；
- 楼群：`tier.buildings × bldgN`、楼高 `× bldgH`、郊区蔓延 `× sprawl`；云层 `× cloud`；
- 换主题走 `applySceneTheme()`：**整场重建**（几何/材质 dispose，贴图不 dispose，避免把轨道视图的缓存贴图一起销毁），
  重建前记下位置/朝向/高度/是否在车上，重建后还原，并按当前 mode 摆好「地表 / 球体」的可见性；
- 进场顺序：`Promise.all([ensureHeightfield(), loadSceneTheme(world_id)])`，主题先到再建场景，不会先建一遍再闪色。

## 5. 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/scene/themes?world_id=` | 该世界的主题列表 + `active_id` + 6 套预设 |
| GET | `/api/scene/themes/presets` | 只有预设 |
| GET | `/api/scene/themes/active?world_id=` | 当前生效主题（没有就是 `null`） |
| POST | `/api/scene/themes/active` | `{world_id, theme_id}`，`theme_id=null` 清除 |
| POST | `/api/scene/themes` | `{world_id, theme, source}` 保存（同名覆盖） |
| POST | `/api/scene/themes/from_image` | `{world_id, image_url \| image_b64, prompt?, use_ai?}` |
| POST | `/api/scene/themes/refine` | `{theme, prompt, use_ai?}`，只预览不落库 |
| GET | `/api/scene/themes/{id}/image` | 参考图（原图回显） |
| DELETE | `/api/scene/themes/{id}` | 删除（连参考图文件一起） |

数据表：`scene_themes`（083）+ `scene_theme_active`；参考图落盘在 `~/.ai-workbench/scene_themes/`。

图片上限 8 MB；`image_url` 只接受 `http(s)`（`file://` 直接 400，避免把服务器当任意文件读取器）。

## 6. 验收

- `tests/test_r50_scene_theme.py`（7）：确定性、明度分档、越界夹取、关键词生效、未知提示如实降级、HTTP 全链路、坏图 400。
- `tests/test_r50_scene_ui.py`（5）：面板元素齐全、主题进 `surface.look` 且被天空/地形读取、进场先取主题、重建保留位置并摆好可见性、雾/楼/云受主题驱动。
- 截图：`docs/screenshots/r50-scene-night.png`（预设「赛博夜」）、`docs/screenshots/r50-scene-from-image.png`（Unsplash 城市黄昏图 → 主题，面板回显参考图与提取说明）。

## 7. 已知短板

- 只换「观感」（色/雾/光/楼密），不换几何：贴一张「海边的城」，不会真的出现海（海要水体边界与地形高程，属于数据层）。
- 图生主题不区分图里「天 / 地」是否真的天地（一张纯人像也会被强行分成三段色），只会得到一套「偏那个色调」的场景。
- 没有跨世界复制主题的按钮（接口层已经按 name 覆盖，缺一个 UI）。
- 夜间没有路灯/窗光联动：主题里的 `hour=night` 只压环境光，路灯还是原来那套常亮。
