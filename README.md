# AI Workbench

[![ci](https://github.com/wasily2002/ai-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/wasily2002/ai-workbench/actions/workflows/ci.yml)

**本地优先的 AI 知识工作台 + 开放世界引擎 + 数据/效果资产授权交易基础设施。**

不是再做一个聊天工具：所有回答都有出处，所有资产可登记许可，所有交易可出证据包。

> 状态：v0.5 插件生态（P1–P5）。125 个自动化测试全绿，schema_versions=61，GitHub CI 通过。

---

## 一、这个项目解决什么问题

个人和小团队的知识资产散落在文档、网页剪藏、ChatGPT 对话、本地文件里，检索靠关键词、回答靠复制粘贴，既不可追溯也无法计费。AI Workbench 把这条链路做成一件事：

**采集 → 入库 → 分块索引 → 混合检索 → 带引用的 AI 回答 → 世界（知识库）共享 → 资产登记 → 许可 → 交易 → 支付 → 分账 → 发票 → 证据包 → 合规总览**


## 二、插件生态（v5.0）

- **四类插件**：`sim`（世界行为）/ `view`（视角）/ `asset`（资源）/ `tool`（AI·MCP 工具）；服务端是世界状态权威，客户端只做表现。
- **规范**：`docs/PLUGIN_SPEC.md`；模板 `workbench-plugin-template/`；校验 `python -m cli.wb_plugin validate <dir>`。
- **沙箱**：sim 在独立进程跑 `on_tick`，5s 超时被杀并写 `plugin_events`；view/asset 的 `client.js` 在 Web Worker 中加载，仅 `wb.api`（白名单）与三个 UI slot。
- **权限**：默认 `read:world + emit:events`；`write:files / write:world / net:outbound / pc:control` 需显式授权 + 审计。
- **视角**：`hud/js/viewmodes/` 统一 `enter/update/exit/onInput`，支持 `fps | third | topdown | vr`（WebXR，本地 vendored three）。
- **市场**：`workbench-registry/registry.json` + `hud/market.html`，sha256 + Ed25519 验签后安装；已验证清单 `docs/VERIFIED_PLUGINS.md`。
- **回执**：`docs/RECEIPT_5_0.md`（P1）、`docs/RECEIPT_P2.md`、`docs/RECEIPT_P3.md`、`docs/RECEIPT_P4.md`、`docs/RECEIPT_P5.md`。

贡献流程见 `CONTRIBUTING.md`。许可：核心（插件运行时、HUD、CLI、模板、registry、文档、测试）为 **Apache License 2.0**；支付/发票/订单/退款/结算/配额/跨境等商业模块见 `LICENSE-PROPRIETARY.md`。

## 三、核心能力

| 模块 | 能力 | 实现状态 |
| --- | --- | --- |
| 文件摄取 | 拖拽上传/按路径导入/目录扫描，保留原文件名与版本，单文件 ≤50MB | 已实现 |
| 检索 | FTS5 全文检索 + 分块定位（heading_path / 字符区间），**R201 起叠加分块向量做混合召回**（RRF 融合，每条命中带 `matched_by=fts/vec/both`，索引不可用时自动退回纯 FTS） | 已实现 |
| AI 问答 | 基于检索命中的答案生成，返回 `sources` 与 `ai_label`，可核验出处 | 已实现 |
| 收件箱 | URL 抓取入队、客户端捕获（client_capture_id）去重 | 已实现 |
| 世界引擎 | 世界的创建/星标/发布/Fork/加入/事件链，public/private 可见性 | 已实现 |
| 世界图书馆 | 每租户一个默认世界=自己的星球=图书馆；导入即自动入库，世界内目录/搜索/问答/移出，Fork 复制文件引用 | 已实现 |
| 星图 3D | Three.js 本地渲染的 3D 星域：WASD 惯性飞行/加力/刹车、拖拽视角、扫描、曲速、锁定交互；任务+成就+资源、敌方无人机与船体、星门式星体/空间站/碎片 | 已实现 |
| 飞行存档与多人 | ship_state 表按 (world,user) 存档位置/能量/船体/任务，6s 自动保存 + 离开保存；/ws/worlds/{id} 转发同房间 ship 帧，实时看到其它飞船 | 已实现 |
| 联邦 | 节点注册、DHT 式发现、世界清单哈希校验、跨节点拉取 | 已实现 |
| 工单与 SLA | 四级优先级、响应/解决时限、计时与超时升级、SLA 汇总看板 | 已实现 |
| 多租户 | 租户隔离、成员角色、租户上下文切换、`X-User-Id` 受控透传 | 已实现 |
| 计费配额 | 提问量/存储/算力/token 四项配额、套餐、绑卡（mock）、周期续订 | 已实现 |
| 合规 | 订单→快照→证据包，双哈希（内容 + 包）校验，合规看板 | 已实现 |
| 多端 | PWA + Service Worker、HUD 驾驶舱、Chrome 扩展、CLI、桌面启动器 | 已实现 |
| 可观测 | `/api/health`（迁移版本、任务数、降级原因、配额告警）、讲解站 | 已实现 |

## 四、架构

```
┌──────────────── 表现层 ────────────────┐
│ 工作台 SPA（9 视图） · HUD 驾驶舱 · 讲解站 · PWA · Chrome 扩展 · CLI │
└───────────────────┬────────────────────┘
                    │ HTTP / JSON（X-LAN-Token 或 Bearer）
┌───────────────────┴────────────────────┐
│ FastAPI 应用层：auth · files · search · ask · inbox · worlds · federation │
│                 tickets(SLA) · billing · compliance · admin            │
├────────────────────────────────────────┤
│ 服务层：分块器 · 检索器 · 答案合成 · 世界引擎 · 许可/交易 · 证据包 · 调度 │
├────────────────────────────────────────┤
│ 存储层：SQLite（WAL）+ FTS5 + blobs 内容寻址 + outbox 事件表            │
└────────────────────────────────────────┘
```

- **本地优先**：默认单机运行，数据落在 `~/.ai-workbench`，不依赖任何外部云服务。
- **可迁移**：59 个版本化迁移，启动时幂等应用，升级不断数据。
- **可审计**：事件链 + 哈希存证，任何回答都能回到分块与原始文件。

## 五、技术栈

- 后端：Python 3.12（CI 固定 3.11）+ FastAPI + SQLite（WAL/FTS5）
- 任务：asyncio 队列 + outbox worker，进程内任务存活数上报
- 前端：单页 HTML + 原生 JS + Three.js（HUD 星图），无 React/Vue/构建链
- 加密与签名：Ed25519 / AES-GCM / RSA2
- 多端：PWA + Service Worker（离线壳）+ 局域网 Token

## 六、快速开始

```powershell
git clone https://github.com/wasily2002/ai-workbench.git
cd ai-workbench
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
python -c "from app.db import apply_migrations; print(apply_migrations())"
python -m app.main
# 工作台  http://127.0.0.1:8000/static/app.html
# 健康检查 http://127.0.0.1:8000/api/health
```

首次进入点「首次使用：创建账号」即可注册并自动登录（自动创建 `t_xxxxxxxx` 租户）。

**桌面入口**：`scripts/launch.ps1` 会先做健康检查、按需迁移并后台起服务，再用 Chromium 的 `--app=` 模式弹出无地址栏的独立窗口（独立 profile 在 `%LOCALAPPDATA%\AIWorkbench\browser`）。桌面快捷方式指向该脚本，可像本地软件一样双击使用。

## 六、鉴权

| 方式 | 用法 | 适用 |
| --- | --- | --- |
| 会话登录 | `POST /api/auth/login` → `{token,user_id,username}`，页面存 localStorage | 工作台 |
| 局域网 Token | 请求头 `X-LAN-Token: <WORKBENCH_API_TOKEN>` | 同网段其它设备 |
| 服务 Token | `Authorization: Bearer <WORKBENCH_API_TOKEN>` | 脚本/CLI |
| 开发模式 | `WORKBENCH_API_TOKEN` 为空时全放行 | 仅本机调试 |

## 七、目录结构

```
app/        后端：API 路由、服务、迁移、任务
web/        工作台 SPA、HUD、登录/重置页、图标、Service Worker
hud/        星图与驾驶舱前端
site/       VitePress 讲解站（架构、API、上手指南）
cli/        命令行客户端        daemon/  常驻采集        extension/ chrome-ext/  浏览器扩展
tests/      85 个 pytest 用例   eval/    检索与回答评测
docs/       项目总纲、API 索引、错误码、权限点、上线清单、验收回执
deploy/     部署脚本与反代示例   scripts/ 启动器、迁移、体检、打包
```

## 八、界面预览

工作台 9 个视图（截图目录 `docs/screenshots/`）：

| 首页 | 文件 |
| --- | --- |
| ![首页](docs/screenshots/app-home.png) | ![文件](docs/screenshots/app-files.png) |

| 搜索与 AI 问答 | 收件箱 |
| --- | --- |
| ![搜索](docs/screenshots/app-search.png) | ![收件箱](docs/screenshots/app-inbox.png) |

| 世界 | 工单与 SLA |
| --- | --- |
| ![世界](docs/screenshots/app-worlds.png) | ![工单](docs/screenshots/app-tickets.png) |

| 合规 | 用量与计费 |
| --- | --- |
| ![合规](docs/screenshots/app-compliance.png) | ![计费](docs/screenshots/app-billing.png) |

HUD 驾驶舱与星图：`docs/screenshots/hud-index.png`、`docs/screenshots/hud-universe.png`、`docs/screenshots/hud-control.png`。

世界图书馆（自己的星球）：`docs/screenshots/hud-world.png`、`docs/screenshots/hud-universe-library.png`。

3D 星图（游戏化）：`docs/screenshots/hud-universe-3d.png`。

## 九、已知边界

- 技术存证（哈希、签名、时间戳）**不替代法律凭证**；涉及交易、发票、公证的业务须由持牌机构与律师复核。
- 证据包校验只保证"内容未被篡改"，不保证内容本身的合法性。
- 计费与支付当前为 mock 通道，未接真实支付网关。
- 桌面入口为 Chromium 应用窗口，任务栏图标仍是浏览器图标；如需独立 exe 需 PyInstaller + pywebview 打包。

## 十、路线图

- [ ] 真实支付渠道与对账
- [ ] 检索重排与嵌入向量混合（当前为 BM25/FTS5 + 规则重排）
- [ ] 独立桌面安装包（自带运行时与图标）
- [ ] 多节点联邦的真实网络传输（当前本地回环验证）

## 十一、许可

核心（`app/` 除商业模块、`hud/`、`cli/`、`tests/`、`docs/`、`workbench-plugin-template/`、`workbench-registry/`）采用 **Apache License 2.0**，可自由使用、修改、分发与商用，保留版权与许可声明即可。

商业模块（支付 / 发票 / 订单 / 退款 / 结算 / 配额 / 跨境，见 `LICENSE-PROPRIETARY.md`）保留专有权利，商用授权请联系仓库所有者。

