# AI Workbench v2 · 文档

本目录是 VitePress 的内容源，同时可被任意 Markdown 阅读器直接阅读。

| 文件 | 内容 |
| --- | --- |
| `index.md` | 首页：定位与六层架构 |
| `guide/getting-started.md` | 安装、迁移、启动、CLI 五件套 |
| `guide/architecture.md` | 模块地图与关键调用链 |
| `guide/deployment.md` | 部署形态（单机 / 内网 / 反代）与脚本 |
| `guide/faq.md` | 高频问题与排障 |
| `api/overview.md` | REST 约定、错误码、鉴权 |
| `universe/federation.md` | 世界与事件链 |
| `universe/dht.md` | DHT 路由与中继失败 |
| `universe/fork.md` | Fork 语义与目录排序 |
| `clients/extension.md` | MV3 扩展 |
| `clients/cli.md` | `wb` 命令 |
| `clients/mcp.md` | MCP 工具与开关 |

## 本地预览

环境没有 npm 时，直接打开 `site/index.html`（本仓库提供的静态讲解页，内容与本文档同源）。

有 Node 18+ 时：

```bash
cd site
npm i -D vitepress
npm run docs:dev      # 或 npm run docs:build
```

> 说明：本机（Windows，无 npm 联网）只验证了静态 `index.html` 可在浏览器正常渲染；
> VitePress 构建未在本机执行，配置按 v1 默认约定编写。
