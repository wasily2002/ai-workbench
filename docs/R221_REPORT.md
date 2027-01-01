# R221 · 一切都在工作台里显示（不弹浏览器窗口、不留地址栏）

## 用户原话与判读

> 「不要显示浏览器外观都要在工作台里边显示」

判读成两条可验收的要求：

1. **不弹浏览器**：以前点 `target="_blank"` 链接或 `window.open()`，会开出浏览器自己的标签/窗口，
   露出浏览器地址栏和标签条 —— 这些「浏览器外观」全部不要，统一在工作台内部浮窗里显示。
2. **不显示地址栏**：浮窗底栏原本打印了 URL（`.fb .u`），那本身就是浏览器地址栏的样子，去掉。

## 实现

### 1. 浮窗能力铺到全站（`hud/nav.js`）

以前只有 `home.html` / `universe3d.html` 引了 `win.js`，别的页面根本没有 `WBWin`。
现在 `nav.js`（每个 HUD 页都引）额外注入 `win.js`，一处改动覆盖全部 22 个页面：

```js
(function loadWin() {
  if (EMBEDDED || window.WBWin) return;      // 浮窗里不再套浮窗
  const s = document.createElement('script'); s.src = HUD + 'win.js'; s.defer = true;
  document.head.appendChild(s);
})();
```

### 2. 接管两类来源（`hud/win.js`）

- **点击捕获**（capture 阶段）：`<a target="_blank">` 或**跨源绝对链接**的点击 → `preventDefault()`，
  改在浮窗里开；站内同页链接（`/hud/xxx.html`、`#`、`mailto:`、`tel:`）一律不动，站内导航照旧。
- **`window.open` 垫片**：非空、非 `about:blank` 的 URL 一律转成浮窗，返回 `null`，不再有第二个浏览器窗口。

### 3. 浮窗不再像浏览器

- 删掉底栏的 URL 元素（`.fb .u`），底栏只剩操作提示；跨源站点提示「外部站点若禁止内嵌会留白」。
- 新增 `WBWin.openUrl(url, title)`，外部链接默认开成 980×720 的大窗，比原来的 560×380 更像正经页面。

### 4. 浮窗里的页面不再套一层工作台（嵌入模式）

第一版截图暴露了问题：在工作台里打开「邮件」，浮窗里又出现一套侧栏 + 顶部「AI 工作台·文件」，
相当于把整个工作台塞进了窗口，还白占一圈宽度。现在 `nav.js` 检测 `window.top !== window.self`：

```js
if (EMBEDDED) {   // 收起 #hudNav 与 .top，补 html[data-wb-embed=1] body{padding-left:0}
  host.remove(); top.remove(); document.documentElement.dataset.wbEmbed = '1'; return;
}
```

## 取证（`scripts/r221_ui.py`，8/8 PASS）

| 检测点 | 读数 |
|---|---|
| 每个 HUD 页面都带 WBWin | index / mail / plugins / universe / home 全部「有」 |
| 真点击 `target=_blank`（驾驶舱 `/node/info`） | 浏览器页数 1→1（无新标签），浮窗数 1，`iframe.src` 正确 |
| 浮窗里没有地址栏 | `.fb .u` 不存在，底栏文案「双击标题栏最大化 · Esc 关闭本窗」 |
| `window.open('https://example.com/…')` | 浏览器页数 1→1，浮窗数 1→2，src 正确 |
| 站内菜单导航不受影响 | 点「文件」→ 仍在同一页跳到 `files.html`，浮窗数 0 |
| 嵌入模式收起侧栏 | 浮窗内 `#hudNav` 不存在，`body padding-left=0px`，`data-wb-embed=1` |
| Esc 关窗 | 1 → 0 |
| 无 JS 报错 | — |

## 限制（写在明面上）

- **外部站点可能拒绝内嵌**（`X-Frame-Options` / CSP `frame-ancestors`，如 163、QQ 邮箱、GitHub）。
  这类页面在浮窗里会留白——浏览器不允许任何页面绕过，代码层无法解决。浮窗底栏会给出这句提示。
  站内 `/hud/*`、`/node/*`、`/api/*`、`/static/*` 都不受影响。
- `window.open` 垫片只接管首次打开；页面若依赖返回的 window 句柄（本仓库没有这种用法）会拿到 `null`。
- 站内链接若显式写了 `target="_blank"`（如 `/hud/pay.html` 收银台、`/hud/pay.html?group=…`），
  现在也进浮窗，而不是新标签页；这符合「都在工作台里」的口径。

## 证据

- `docs/screenshots/r221-a-inside-window.png`（驾驶舱里点 `/node/info`，内容在浮窗中、无地址栏）
- `docs/screenshots/r221-b-nested-page.png`（浮窗里打开「邮件」，不再套一层工作台导航）
- `docs/screenshots/r221-selftest.txt`
