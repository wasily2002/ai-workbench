# R244：把 CNC 加工仿真从工作台里整体删掉

一句话：**工作台里凡是「CNC 材料 / 工艺 / 机床 / 刀路 / 切削」这一套，连同页面和后端一起删了**；老链接不再 404，而是被 307 送到首页。

## 删了什么、为什么是删而不是再挂一条说明条

| 对象 | 处理 | 理由 |
| --- | --- | --- |
| `hud/machining.html`、`hud/machining.js` | 删除 | 加工仿真页：选材料 → 出工序链 → 切削演示。它和致远时代官网报价页的「加工仿真」页签是同一件事，工作台里再摆一份就是两套设备库、两套费率 |
| `app/machining.py`（23 KB） | 删除 | 工艺库、材料-工艺兼容表、工序参数、刀路点列生成 —— 全是 CNC 专属 |
| `app/machining_api.py` | 删除 | `/api/machining/catalog · plan · check · path` 四条接口随之撤掉，路由不再挂载 |
| `scripts/r175_check.py`、`r175_shot.py`、`t_r175carve.py` | 删除 | 只服务于上面这套接口的旧取证脚本，留着就是一堆必挂的脚本 |
| `/hud/machining.html` 这条路径 | **保留一条 307 跳首页** | 文件删了以后老书签会撞 404。留一条路由比留一整个页面便宜，也不会让人从「为什么 404」开始排查 |
| `hud/js/retired.js` 里的「加工仿真」条目 | 移除 | 那一页已经不在了，说明条无处可贴；R242 的六页撤下口径改成五页 |
| `tests/test_hud_shell.py` | 改口径 + 加断言 | 把 `machining` 从 `RETIRED` 移出（它不再是「撤下但保留」），新增一条「文件不存在 + 老链接 307 + 两条接口 404」的用例 |

**保留没动的**：`hud/nav.js` 里 R242 那句注释（记录当时为什么撤下，是历史不是功能）；`app/model3d.py` 里「板类加工件」的建模注释（对话建模造的是一个带孔位的板件，是通用的三维物件，不带工艺/费率/机床语义）。

## 改后的实际表现（8054 实测）

- `GET /hud/machining.html` → **307**，`Location: /hud/home.html`；跟随后 **200**（落在首页）。
- `GET /api/machining/catalog` → **404**；`GET /api/machining/plan` → **404**。
- 左侧菜单文本（展开「更多入口」后全文抓取）里没有「加工」「仿真」这些字：
  `我的世界 | 首页 | 文件 | 邮件 | 设置 | 世界(我的星球/世界游戏/门牌号链/世界图书馆/群聊/室内) | 创作(对话建模/AI 副驾/AI 学习/网页收藏) | 系统(插件市场/已装插件/PC 控制/工作台概览)`。
- 全仓再扫 `machining` / `加工仿真`，只剩三类：`app/main.py`（跳转路由）、`hud/js/retired.js` 与 `hud/nav.js`（历史注释）、`tests` 与旧取证脚本（记录这次删除本身）。

## 测试

- 新增 `test_machining_is_gone_not_just_retired`：页面文件不存在、老链接 307 到首页、两个 CNC 接口 404 —— 三件一起钉住，防止以后有人把页面「顺手恢复」。
- `tests/test_hud_shell.py` 26 passed。
- 回归（`chain or mail or addr or site or hud or nav or plugin or tenant or group or model3d or viewer`）：**159 passed / 2 failed**，两条失败仍是 `test_r52_group_chat::test_at_ai_runs_real_tool`、`test_r94_group_reply::test_at_all_with_open_question_speaks_once`（本机模型输出内容断言，与本轮无关）。

## 取证材料

- `scripts/r244_audit.py`：文件存在性、全仓残留扫描、307/404 状态、菜单全文、首页截图。
- `docs/screenshots/r244-a-home-nav.png`：改后首页与左侧菜单。

## 一个留给你拍板的

`app/crm_api.py`（商机：询盘 → **加工/外贸报价单 xlsx** → 跟进）还留在仓库里，页面 `hud/crm.html` 是「撤下 + 说明条」状态、菜单里没有。它算不算你说的「CNC 相关」？要删我可以下一轮连后端一起删；不删它就一直是「留着但进不去」的状态。
