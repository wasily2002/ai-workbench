# 讲解站（site/）

两条路，任选其一：

## 1. 零依赖（本机已验证）

直接用浏览器打开 `site/index.html`，或服务在跑时访问 `http://127.0.0.1:8000/site/`。
这一页是纯静态 HTML（蓝黑主题、Noto Sans SC），内容与 `site/docs/` 同源，覆盖架构、上手、租户计费、
宇宙联邦、五端入口、PC 控制安全边界与 FAQ。

## 2. VitePress（需 npm）

```bash
cd site
npm i -D vitepress
npm run docs:dev      # 本地预览
npm run docs:build    # 产物在 site/.vitepress/dist
```

配置在 `.vitepress/config.ts`，内容源在 `docs/`（`srcDir` 已指向 `./docs`）。

> 状态说明：本机无 npm 联网环境，VitePress 构建**未执行验证**；静态页 `index.html` 已用无头浏览器验过渲染。
> 首次在有 Node 的机器上构建时，如遇默认主题版本差异，按 `npm i -D vitepress@latest` 重装即可。

## 目录

```text
site/
├─ index.html                  # 静态讲解页（可直接打开）
├─ docs/                       # VitePress 内容源
│  ├─ index.md
│  ├─ guide/{getting-started,architecture,deployment,faq}.md
│  ├─ api/overview.md
│  ├─ universe/{federation,dht,fork}.md
│  └─ clients/{extension,cli,mcp}.md
├─ .vitepress/config.ts
├─ package.json
└─ LICENSE                     # Apache-2.0
```
