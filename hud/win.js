/* R174：可拖浮窗 + 「放进工作台」。
 *
 * 用户原话：「进入世界为统一入口（弹窗也可以拖动放入到工作台里）」。
 * 这里落地的是两件事：
 *   1) 任意页面（含 3D 世界）都能开一个可拖、可缩放、可最小化的浮窗，窗口里装 iframe；
 *   2) 窗口右上角「放进工作台」把这个窗口记进 localStorage，首页会把它渲染成一张卡片，
 *      点卡片直接再打开 —— 这就是"拖进工作台"的稳定落地形态（跨页面传 DOM 不成立，
 *      传地址与标题才成立）。
 *
 * 用法：
 *   WBWin.open({title:'工作台主页', url:'https://...'})
 *   WBWin.open({title:'收件箱', url:'/hud/inbox.html'})
 *   WBWin.dock()            // 当前列表
 *   WBWin.undock(i)         // 从工作台移除
 */
(function () {
  'use strict';
  if (window.WBWin) return;

  const KEY = 'wb_docked';
  const CSS = `
  .wbw{position:fixed;z-index:900;background:#0b1220;border:1px solid rgba(96,165,250,.30);
    border-radius:12px;box-shadow:0 24px 60px rgba(0,0,0,.55);display:flex;flex-direction:column;
    overflow:hidden;font-family:"Noto Sans SC",system-ui,sans-serif;min-width:260px;min-height:160px}
  .wbw .h{display:flex;align-items:center;gap:6px;height:34px;padding:0 8px;cursor:move;
    background:linear-gradient(180deg,#111c30,#0c1524);border-bottom:1px solid rgba(96,165,250,.18);
    user-select:none}
  .wbw .h b{flex:1;font-size:12px;font-weight:500;color:#eaf1ff;overflow:hidden;
    text-overflow:ellipsis;white-space:nowrap}
  .wbw .h button{width:22px;height:22px;border:0;border-radius:6px;background:transparent;
    color:#93a4c4;font:inherit;font-size:12px;cursor:pointer;display:flex;align-items:center;
    justify-content:center}
  .wbw .h button:hover{background:rgba(96,165,250,.18);color:#fff}
  .wbw .h .dock{width:auto;padding:0 8px;font-size:11px;gap:4px}
  .wbw .h .all{width:auto;padding:0 8px;font-size:11px;color:#ffb0b3;
    border:1px solid rgba(229,72,77,.32)}
  .wbw .h .all:hover{background:rgba(229,72,77,.22);color:#fff}
  .wbw .h .sp{flex:1}
  .wbw.max{border-radius:8px}
  .wbw iframe{flex:1;border:0;background:#fff;width:100%}
  /* R221：底栏不显示 URL。用户原话「不要显示浏览器外观，都要在工作台里边显示」——
     地址栏是浏览器的东西，工作台窗口里只留操作提示 */
  .wbw .fb{height:22px;display:flex;align-items:center;justify-content:flex-end;padding:0 8px;
    color:#6d7d99;font-size:10.5px;background:#0a1120;border-top:1px solid rgba(96,165,250,.14);gap:8px}
  .wbw .fb .tip{margin-left:auto;color:#55637d}
  .wbw.min{height:34px !important}
  .wbw.min iframe,.wbw.min .fb{display:none}
  .wbw .rz{position:absolute;right:0;bottom:0;width:16px;height:16px;cursor:nwse-resize}
  .wbw .rz:after{content:'';position:absolute;right:3px;bottom:3px;width:7px;height:7px;
    border-right:2px solid rgba(147,164,196,.6);border-bottom:2px solid rgba(147,164,196,.6)}
  `;

  function css() {
    if (document.getElementById('wbwCss')) return;
    const st = document.createElement('style');
    st.id = 'wbwCss'; st.textContent = CSS;
    document.head.appendChild(st);
  }

  let z = 900;
  let n = 0;
  let worldEl = null;      // R241：当前装着三维世界的那个浮层（同一时刻只留一个）
  // 打开着的窗口。用户要求「关闭的时候可以统一关闭」——所有窗口都在这个数组里，
  // 一次清空即可，不依赖浏览器标签页，所以也不会留下关不掉的残留。
  const wins = [];

  // R251：浮窗里跑着 3D 页时，让宿主页把渲染停下来（老机器两个 WebGL 上下文同吃 GPU 会掉到 5fps）。
  // 判定只看窗口里 iframe 的地址是不是 3D 页、且没被最小化；用 400ms 轮询兜住"最小化/关闭/全部关闭"
  // 这些不走 open/close 函数的路径，只有状态变化时才派发事件，不制造噪声。
  const GL_RE = /(universe3d|world3d|chain3d|model3d|indoor|planet)\.html/i;
  let glBusy = null;
  function syncGlBusy() {
    const busy = wins.some((el) => {
      if (el.classList.contains('min')) return false;
      const i = el.querySelector('iframe');
      return !!(i && GL_RE.test(i.src || ''));
    });
    if (busy === glBusy) return;
    glBusy = busy;
    try { dispatchEvent(new CustomEvent('hud-pause', {detail: {on: busy}})); } catch (e) { /* 老浏览器 */ }
  }
  setInterval(syncGlBusy, 400);

  function closeAll() {
    let c = 0;
    while (wins.length) { try { wins.pop().remove(); c += 1; } catch (e) { /* 已移除 */ } }
    if (c) toast('已关闭 ' + c + ' 个窗口');
    return c;
  }

  function toggleMax(el) {
    if (!el._rect) {
      el._rect = {l: el.style.left, t: el.style.top, w: el.style.width, h: el.style.height};
      el.classList.add('max');
      el.style.left = '8px'; el.style.top = '44px';
      el.style.width = (innerWidth - 16) + 'px';
      el.style.height = (innerHeight - 96) + 'px';
    } else {
      el.classList.remove('max');
      const r = el._rect; el._rect = null;
      el.style.left = r.l; el.style.top = r.t; el.style.width = r.w; el.style.height = r.h;
    }
  }

  // 统一关闭的键盘口子：Esc 关最上层，Ctrl+Shift+W 全关
  addEventListener('keydown', (e) => {
    if (!wins.length) return;
    const t = e.target;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable) &&
        e.code !== 'KeyW') return;   // 在输入框里按 Esc 是取消输入，不该关窗
    if (e.code === 'Escape') {
      const top = wins[wins.length - 1];
      if (top && !top.classList.contains('min')) { wins.pop(); top.remove(); e.preventDefault(); }
    } else if (e.ctrlKey && e.shiftKey && e.code === 'KeyW') {
      closeAll(); e.preventDefault();
    }
  });

  function toast(t) {
    let e = document.getElementById('wbwToast');
    if (!e) {
      e = document.createElement('div'); e.id = 'wbwToast';
      e.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);bottom:80px;z-index:1200;' +
        'background:#0d1526;border:1px solid rgba(96,165,250,.3);color:#eaf1ff;padding:7px 14px;' +
        'border-radius:9px;font:12px "Noto Sans SC",sans-serif;opacity:0;transition:.2s;pointer-events:none';
      document.body.appendChild(e);
    }
    e.textContent = t; e.style.opacity = '1';
    clearTimeout(e._t); e._t = setTimeout(() => e.style.opacity = '0', 1600);
  }

  function dock(entry) {
    let a = [];
    try { a = JSON.parse(localStorage.getItem(KEY) || '[]') || []; } catch (e) { a = []; }
    if (!a.some((x) => x.url === entry.url)) a.push(entry);
    localStorage.setItem(KEY, JSON.stringify(a.slice(-12)));
    return a;
  }
  function list() {
    try { return JSON.parse(localStorage.getItem(KEY) || '[]') || []; } catch (e) { return []; }
  }
  function undock(i) {
    const a = list(); a.splice(i, 1);
    localStorage.setItem(KEY, JSON.stringify(a));
    return a;
  }

  function open(opt) {
    opt = opt || {};
    css();
    n += 1;
    const w = Math.min(opt.w || 560, innerWidth - 40);
    const h = Math.min(opt.h || 380, innerHeight - 80);
    const x = opt.x != null ? opt.x : Math.max(16, innerWidth - w - 24 - (n - 1) * 26);
    const y = opt.y != null ? opt.y : Math.max(56, 90 + (n - 1) * 28);

    const el = document.createElement('div');
    el.className = 'wbw';
    el.style.cssText = 'left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;z-index:' + (++z);
    el.innerHTML =
      '<div class="h"><b></b><span class="sp"></span>' +
        '<button class="all" title="关闭全部窗口（Ctrl+Shift+W）">全部关闭</button>' +
        '<button class="dock" title="放进工作台首页">放进工作台</button>' +
        '<button data-a="max" title="最大化 / 还原（双击标题栏）">□</button>' +
        '<button data-a="min" title="最小化">—</button>' +
        '<button data-a="close" title="关闭（Esc）">×</button></div>' +
      (opt.url ? '<iframe referrerpolicy="no-referrer" loading="lazy"></iframe>' : '') +
      '<div class="fb"><span class="tip"></span></div>' +
      '<i class="rz"></i>';
    document.body.appendChild(el);
    wins.push(el);

    el.querySelector('.h b').textContent = opt.title || '窗口';
    el.querySelector('.fb .tip').textContent =
      opt.tip || '双击标题栏最大化 · Esc 关闭本窗 · Ctrl+Shift+W 全关';
    const ifr = el.querySelector('iframe');
    if (opt.url && ifr) ifr.src = opt.url;

    el.addEventListener('pointerdown', () => { el.style.zIndex = ++z; }, true);

    // 拖动
    const hd = el.querySelector('.h');
    let drag = null;
    hd.addEventListener('pointerdown', (e) => {
      if (e.target.closest('button')) return;
      drag = {x: e.clientX, y: e.clientY, l: parseFloat(el.style.left), t: parseFloat(el.style.top)};
      hd.setPointerCapture(e.pointerId);
    });
    hd.addEventListener('pointermove', (e) => {
      if (!drag) return;
      el.style.left = Math.max(0, Math.min(innerWidth - 80, drag.l + e.clientX - drag.x)) + 'px';
      el.style.top = Math.max(0, Math.min(innerHeight - 40, drag.t + e.clientY - drag.y)) + 'px';
    });
    hd.addEventListener('pointerup', () => { drag = null; });
    hd.addEventListener('dblclick', (e) => { if (!e.target.closest('button')) toggleMax(el); });

    // 缩放
    const rz = el.querySelector('.rz');
    let rs = null;
    rz.addEventListener('pointerdown', (e) => {
      rs = {x: e.clientX, y: e.clientY, w: el.offsetWidth, h: el.offsetHeight};
      rz.setPointerCapture(e.pointerId);
      e.stopPropagation();
    });
    rz.addEventListener('pointermove', (e) => {
      if (!rs) return;
      el.style.width = Math.max(260, rs.w + e.clientX - rs.x) + 'px';
      el.style.height = Math.max(160, rs.h + e.clientY - rs.y) + 'px';
    });
    rz.addEventListener('pointerup', () => { rs = null; });

    el.querySelector('[data-a="min"]').onclick = () => el.classList.toggle('min');
    el.querySelector('[data-a="max"]').onclick = () => toggleMax(el);
    el.querySelector('[data-a="close"]').onclick = () => {
      const i = wins.indexOf(el); if (i >= 0) wins.splice(i, 1);
      el.remove();
    };
    el.querySelector('.all').onclick = () => closeAll();
    el.querySelector('.dock').onclick = () => {
      dock({title: opt.title || '窗口', url: opt.url || '', ts: Date.now()});
      toast('已放进工作台首页：「' + (opt.title || '窗口') + '」');
    };

    // 窗口被别的途径移除时（closeAll / 页面卸载），从集合里摘掉
    el.addEventListener('webkitTransitionEnd', () => {});
    const mo = new MutationObserver(() => {
      if (!document.body.contains(el)) { const i = wins.indexOf(el); if (i >= 0) wins.splice(i, 1); mo.disconnect(); }
    });
    mo.observe(document.body, {childList: true});

    return el;
  }

  // ── R221：一切都在工作台里显示 ──────────────────────────────────────────
  // 用户原话：「不要显示浏览器外观，都要在工作台里边显示」。两类来源以前会弹出浏览器自己的
  // 窗口/标签页（露出地址栏、标签条），现在统一改成工作台内的浮窗：
  //   1) <a target="_blank">（邮件正文链接、客户来信、插件「看项目」、群聊图片…）
  //   2) window.open(...)（copilot 的网页来源、home 的兜底）
  // 站内同一页内的导航不受影响：只有 target=_blank、跨源绝对地址、以及 window.open 才被接管。
  function absUrl(u) {
    try {
      const x = new URL(u, location.href);
      return (x.protocol === 'http:' || x.protocol === 'https:') ? x.href : null;
    } catch (e) { return null; }
  }

  function titleFor(a, url) {
    const t = (a.getAttribute('title') || a.textContent || '').replace(/\s+/g, ' ').trim();
    if (t) return t.slice(0, 28);
    try { const p = new URL(url).pathname.split('/').pop(); return p || '页面'; } catch (e) { return '页面'; }
  }

  function openUrl(url, title) {
    const abs = absUrl(url);
    if (!abs) return null;
    const cross = abs.indexOf(location.origin + '/') !== 0;
    return open({
      title: title || '页面', url: abs,
      w: Math.min(980, innerWidth - 80), h: Math.min(720, innerHeight - 60),
      tip: cross ? '外部站点若禁止内嵌会留白 · Esc 关闭本窗' : '双击标题栏最大化 · Esc 关闭本窗',
    });
  }

  // ── R241：3D 世界「在工作台里进」────────────────────────────────────────
  // 用户原话：「点击进入三维世界不要弹出浏览器窗口」。
  // 三维世界是主场景，不是小卡片：整页跳走会把工作台顶掉，宿主（桌面客户端）
  // 有时还会把它当外链甩给系统浏览器。这里改成在**工作台内容区**开一层贴满的浮层 ——
  // 左侧站导航照旧可见，3D 在浮层里跑，按 Esc 关掉就回到原来的页面。
  function openWorld(url, title) {
    const abs = absUrl(url || '/hud/universe3d.html');
    if (!abs) return null;
    // 已经开着一个世界就别再叠一层：升到最前并把地址换掉（再点菜单/按钮 = 回到世界）
    if (worldEl && document.body.contains(worldEl)) {
      worldEl.style.zIndex = ++z;
      const f = worldEl.querySelector('iframe');
      if (f && f.getAttribute('src') !== abs) f.src = abs;
      worldEl.querySelector('.h b').textContent = title || '三维世界';
      return worldEl;
    }
    const sideW = 208;                        // 与 --wb-side-w 对齐
    const left = sideW + 8;
    const top = 8;                            // 贴着内容区顶沿，盖住页面自己的标题行
    const w = Math.max(520, innerWidth - left - 10);
    const h = Math.max(320, innerHeight - top - 34);   // 34 = 底栏 26 + 间隙
    const el = open({
      title: title || '三维世界', url: abs, x: left, y: top, w, h,
      tip: '世界在工作台里跑 · 双击标题栏铺满 · Esc 退出世界',
    });
    if (el) {
      el.classList.add('max');
      // open() 对新窗有 innerHeight-80 的默认夹取，世界要贴满内容区，这里按算好的尺寸再写一次
      el.style.width = w + 'px';
      el.style.height = h + 'px';
    }
    worldEl = el;
    return el;
  }

  addEventListener('click', (e) => {
    const a = e.target && e.target.closest ? e.target.closest('a') : null;
    if (!a) return;
    const href = a.getAttribute('href') || '';
    if (!href || href === '#' || /^(javascript|mailto|tel):/i.test(href)) return;
    const abs = absUrl(href);
    if (!abs) return;
    // R241：标了 data-wb3d 的入口（「进入 3D 世界」「我的世界」菜单）一律铺在工作台内容区，
    // 不整页跳走，也不落到宿主浏览器里开新窗口。
    if (a.hasAttribute('data-wb3d')) {
      e.preventDefault();
      e.stopPropagation();
      openWorld(abs, titleFor(a, abs));
      return;
    }
    const blank = (a.getAttribute('target') || '').toLowerCase() === '_blank';
    const cross = abs.indexOf(location.origin + '/') !== 0;
    if (!blank && !cross) return;                 // 站内链接：本来就在工作台里，不接管
    e.preventDefault();
    e.stopPropagation();
    openUrl(abs, titleFor(a, abs));
  }, true);

  const nativeOpen = window.open;
  window.open = function (url) {
    if (!url || url === 'about:blank' || url === '') return nativeOpen.apply(window, arguments);
    const w = openUrl(url, '页面');
    if (w) return null;                            // 已经在工作台里开了，没有新浏览器窗口
    return nativeOpen.apply(window, arguments);
  };

  window.WBWin = {open, openUrl, openWorld, closeAll, dock: list, undock, addDock: dock,
    toast, count: () => wins.length};
})();
