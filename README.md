# AI Workbench

本地优先的个人 AI 工作台 + 开放世界引擎 + 数据/效果资产授权交易基础设施。不是再做一个聊天工具。

核心链路：采集 → 入库 → 索引 → 混合检索 → 带引用 AI 回答 → 世界引擎 → 资产登记 → 许可 → 交易 → 支付 → 分账 → 发票 → 证据包 → 合规总览。

## 快速开始

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
python -c "from app.db import apply_migrations; print(apply_migrations())"
python -m app.main
# http://127.0.0.1:8000/static/app.html
```

## 技术栈

- 后端：Python 3.11 + FastAPI + SQLite + FTS5
- 任务：asyncio 队列 / outbox worker
- 前端：单页 HTML + Three.js + 原生 JS（无 React/Vue/Webpack）
- 加密：Ed25519 / AES-GCM / RSA2
- 多端：PWA + Service Worker + 局域网 token

## Python 版本

- 本地开发：3.12 可用（已实测，依赖均有 3.12 轮子）
- CI：3.11（固定，保证可复现）
- 生产部署：**统一 3.11**，禁止 3.13（PyMuPDF / pytesseract 轮子不全）

`scripts/doctor.py` 会拦截 < 3.11 并在 ≥ 3.13 时给出警告。

## 数据目录

默认 `~/.ai-workbench`：`index/metadata.db`、`blobs/`、`inbox/{captures,drops}/`、`engine/{worlds,effects}/`、`exports/`、`backups/`、`keys/`、`logs/`、`eval/`。

## 文档索引

- docs/PROJECT_MASTER.md — 项目总纲与边界
- docs/HANDOFF_TO_DOUBAO_FULL.md — 开发交接包
- docs/REMAINING_v2.md — 未完成项
- docs/API_INDEX.md — API 索引
- docs/ERROR_CODES.md — 错误码
- docs/PERMISSIONS.md — 权限点
- docs/ENV_REFERENCE.md — 环境变量
- docs/MIGRATIONS_ORDER.md — 迁移顺序
- docs/GO_LIVE_CHECKLIST.md — 上线清单
- docs/QUICKSTART.md — 快速开始
- docs/STATUS_REPORT.md — 当前实现状态
- docs/REPO_MANIFEST.md — 仓库清单

## 免责

技术存证（哈希、签名、时间戳）不替代法律凭证；涉及交易、发票、公证的业务须由持牌机构与律师复核。
