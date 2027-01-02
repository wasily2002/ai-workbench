# R262 报告：副驾页与首页对话统一（收掉 R260 的两个尾巴）

用户拍板「需要统一」，指的是 R260 报告里挂着的两件：

1. `hud/copilot.html` 里还留着一份**自己的** Markdown 渲染器（`inline / codeBlock / tableHtml / md`），
   与 R260 抽出来的 `hud/md.js`（`window.WBMD`）是同一套代码的两份拷贝；
2. 副驾的助手消息仍是「AI 头像 + 边框卡片气泡」，跟首页刚改成的豆包式（无气泡、整行正文）不一致。

## 一、渲染器只留一份

- 删掉 `copilot.html` 内联的那一整段（`function inline/codeBlock/tableHtml/md` 与
  `BLOCK / isTableRow / isTableSep / cellsOf` 常量，共 82 行），原位置只留一行转调：

```js
const md = (s) => window.WBMD.render(s);
```

- 页面在主体脚本前加 `<script src="/hud/md.js"></script>`，与 `hud/home.html` 用的是同一个文件。
- 删完核过一遍引用：`inline(` / `tableHtml(` / `codeBlock(` / `cellsOf` 在副驾里已无 JS 调用点，
  6 处 `md(...)` 调用全部走转调，页面加载 **console 零报错**、消息正常渲染。
- 顺带确认全 `hud/` 目录再没有第二份 `function md(` / `function tableHtml(`（只剩 `md.js` 里那份）。

## 二、助手侧按豆包式排版

CSS（`hud/copilot.html`）：

```css
.msg .ava{display:none}                        /* 「我 / AI」方块头像整体撤掉 */
.msg.assistant{gap:0;margin-bottom:22px}
.msg.assistant .bubble{flex:1;max-width:none;padding:0;border:0;background:transparent;
  color:#e6eefc;font:400 13.5px/1.78 "Noto Sans SC",sans-serif}
.msg.user .bubble{font:400 13.5px/1.72 "Noto Sans SC",sans-serif}
```

DOM：`msgEl()` 与流式占位 `streamTurn()` 里都不再生成 `<div class="ava">`；
用户侧保持右对齐气泡（`rgba(30,64,175,.2)`），助手侧变成**透明、无边框、占满栏宽**的正文区。

保留的东西一律没动：工具卡（`.tool`）、认知芯片（`.cg`）、引用区（`.refs`）、
Meta 行（模型 · 耗时 · 记忆条数）、悬停才出现的操作条（复制 / 👍 / 👎 / 重新生成）、
代码块与表格样式、三维视图自绘窗（`.mdlwin`）。

## 三、实测（Playwright，1440×900）

打开 `/hud/copilot.html` 并点开第一条历史会话（R37 改名测试）：

| 断言 | 结果 |
|---|---|
| 助手气泡背景 / 边框 / 内边距 | `rgba(0,0,0,0)` / `0px` / `0px` |
| 助手正文字号行高 | `13.5px / 24.03px`（=1.78） |
| 助手区宽度 | 716 px（整栏，不是 86% 的卡片） |
| 可见的「我/AI」头像 | 0 个 |
| 用户气泡 | 仍是 `rgba(30,64,175,.2)`，右边缘贴 1210 |
| 正文 `**` 裸星号 | `false`（Markdown 已渲染） |
| `window.WBMD` | `object`（加载成功） |
| console / pageerror | 0 |

截图：`docs/screenshots/r262-b-thread.png`（历史会话）、`r262-a-fresh.png`（新对话首屏）。

## 四、测试

- 新增 `tests/test_r262_copilot_unify.py`（3 passed）：副驾必须加载 `/hud/md.js` 且 `md()` 转调
  `WBMD.render`、自己那份 `function md(src)` / `tableHtml(` 不许回来；`.msg.assistant .bubble`
  必须是 `transparent + border:0 + padding:0 + 13.5px/1.78`；消息 DOM 里不许再出现 `class="ava"`；
  用户侧仍是带背景的气泡。
- 回归：`pytest -q -k "r260 or r262 or mail or chain"` → **96 passed / 950 deselected**。

## 五、仍在等用户表态的（本轮没动）

- `.xls`（97-2003）老格式：venv 没有 `xlrd`，现在只给「老格式，下载后用 Excel 打开」的提示。
- 合规面板 8/9：缺 `filing_no / filing_date`，得先拿到属地网信办的真实备案号再回填上链。
- `hud/index.html`（驾驶舱 2D）、`hud/micro.html`、`hud/entity.html` 三个已撤下页面是否物理删除。
- `D:\wb-backup` 下 r252 / r253 / r257-oldC 约 1.5 GB 备份是否清理。
