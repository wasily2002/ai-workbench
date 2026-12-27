/* 全站统一导航（R35）
 *
 * 之前 14 个页面各写一条 <nav>：入口集合不一样（有的缺副驾、有的缺进化）、
 * 当前项样式三种写法（active / on / 无）、有的页面连导航都没有。
 * 这段脚本负责吐出一条固定顺序的导航，页面里只留 <nav id="hudNav"></nav>。
 *
 * 视觉跟工作台一致：深蓝底、#2f6bff 主色、无阴影无渐变。
 */
(() => {
  'use strict';

  const CORE = [
    ['index.html', '驾驶舱'],
    ['universe.html', '星图'],
    ['universe3d.html', '星图 3D'],
    ['planet.html', '我的星球'],
    ['world.html', '图书馆'],
    ['copilot.html', '副驾'],
    ['group.html', '群聊'],
    ['indoor.html', '室内'],
    ['micro.html', '微观'],
    ['model3d.html', '建模'],
    ['entity.html', '意识体'],
    ['files.html', '文件'],
    ['evolve.html', '进化'],
  ];
  const MORE = [
    ['/static/app.html', '工作台'],
    ['plugins.html', '插件'],
    ['market.html', '市场'],
    ['control.html', 'PC 控制'],
  ];

  const here = (location.pathname.split('/').pop() || 'index.html').toLowerCase();
  const isOn = (href) => href.indexOf('/') < 0 && href.toLowerCase() === here;

  const CSS = `
#hudNav{position:fixed;top:0;left:0;right:0;display:flex;align-items:center;gap:2px;
  background:#070d1b;border-bottom:1px solid rgba(96,165,250,.22);padding:0 14px;height:44px;
  font-family:"Noto Sans SC",system-ui,-apple-system,sans-serif;font-size:13px;
  z-index:400;overflow:visible;flex-wrap:nowrap}
#hudNav a{color:#93a4c4;text-decoration:none;padding:0 10px;line-height:42px;
  border-bottom:2px solid transparent;white-space:nowrap}
#hudNav a:hover{color:#dbe6ff}
#hudNav a.on{color:#eaf1ff;border-bottom-color:#2f6bff}
#hudNav .brand{color:#eaf1ff;font-weight:600;letter-spacing:.3px;margin-right:10px;
  padding:0;border:0;line-height:42px}
#hudNav .brand em{font-style:normal;color:#2f6bff}
#hudNav .more{position:relative;margin-left:2px}
#hudNav .more>span{color:#93a4c4;padding:0 10px;line-height:42px;cursor:default;white-space:nowrap}
#hudNav .more>span:hover{color:#dbe6ff}
#hudNav .menu{display:none;position:absolute;left:0;top:100%;min-width:132px;
  background:#0b1526;border:1px solid rgba(96,165,250,.26);z-index:470;padding:4px 0}
#hudNav .more:hover .menu{display:block}
#hudNav .menu a{display:block;line-height:32px;border:0;padding:0 14px}
#hudNav .menu a.on{background:rgba(47,107,255,.16);color:#eaf1ff}
#hudNav .spacer{flex:1}
#hudNav .tip{color:#5f7396;font-size:12px;padding-right:4px}
body.hudnav-pad{padding-top:44px !important}
html.hudnav-shrink body{height:calc(100vh - 44px) !important;box-sizing:border-box}
@media (max-width:1180px){#hudNav .tip{display:none}}
`;

  // ---- R93：外壳公共层只在这里引一次 -------------------------------------------------
  // shell.css 放"行为"（44px 可点区域、焦点环、溢出工具类、登录过期条），
  // 皮肤仍在各页。走 nav.js 注入而不是逐页加 <link>，是为了不出现"某页忘了引"。
  (function shell() {
    if (!document.querySelector('link[data-wb-shell]')) {
      const l = document.createElement('link');
      l.rel = 'stylesheet';
      l.href = 'shell.css';
      l.dataset.wbShell = '1';
      document.head.appendChild(l);
    }
  })();

  // ---- R93：登录态过期不再静默 ------------------------------------------------------
  // 以前坏 token 时页面照常渲染，数字全 0、列表全空，看起来像"数据丢了"。
  // 现在：任何接口回 401 就在顶部钉一条"登录已过期 + 重新登录"，只钉一条。
  const LOGIN_URL = '/login.html';
  function authBad(msg) {
    if (document.getElementById('wbAuthBar')) return;
    const bar = document.createElement('div');
    bar.id = 'wbAuthBar';
    bar.innerHTML = `<span>${msg || '登录已过期，请重新登录'}</span>` +
      `<a href="${LOGIN_URL}">去登录</a>`;
    document.body.appendChild(bar);
    document.body.classList.add('wb-auth-bad');
  }
  if (typeof window.fetch === 'function' && !window.__wbFetchPatched) {
    window.__wbFetchPatched = true;
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
      return orig(input, init).then((res) => {
        if (res && res.status === 401) authBad();
        return res;
      }, (err) => { throw err; });
    };
  }
  if (!localStorage.getItem('wb_token')) {
    // 注意：HUD 的**读**接口在本地单用户模式下是放行的（本地信任模型），坏 token 也回 200、
    // 只是数据为空。所以"等 401 再报错"根本等不到——必须主动问一次 /api/auth/me，
    // 这是唯一会真的判 401 的端点。一次请求，10 ms 内回。
    authBad('尚未登录，页面数据为空');
  } else {
    fetch('/api/auth/me', { headers: { Authorization: 'Bearer ' + localStorage.getItem('wb_token') } })
      .catch(() => {})
      .then((r) => { if (r && r.status === 401) return r.json().catch(() => ({})); return null; })
      .then((j) => { if (j) authBad('登录已过期，请重新登录'); })
      .catch(() => {});
  }
  window.wbAuthBad = authBad;

  // 全屏页（canvas / overflow:hidden）不能给 body 加内边距，改为把贴顶的固定层整体下移
  function shiftTopLayers() {
    const H = 44;
    let shifted = 0;
    for (const el of document.body.querySelectorAll('header,.topbar,.top,.layer,#hud,.hud')) {
      const st = getComputedStyle(el);
      if (st.position !== 'fixed' && st.position !== 'absolute') continue;
      if (parseFloat(st.top || '0') !== 0) continue;
      el.style.top = H + 'px';
      shifted += 1;
    }
    return shifted;
  }

  function build() {
    const el = document.getElementById('hudNav');
    if (!el || el.dataset.ready === '1') return;
    el.dataset.ready = '1';

    // 窄屏（手机/竖屏平板）放不下 11 个入口：只在前排留 3 个最常用，
    // 其余全部折进「更多」。以前是直接溢出屏幕被裁掉——群聊、副驾在手机上根本点不到。
    const narrow = window.innerWidth <= 900;
    el.dataset.narrow = narrow ? '1' : '0';
    const front = narrow ? CORE.slice(0, 3) : CORE;
    const rest = narrow ? CORE.slice(3) : [];

    const style = document.createElement('style');
    style.textContent = CSS;
    document.head.appendChild(style);

    const link = (href, text) =>
      `<a href="${href}" class="${isOn(href) ? 'on' : ''}">${text}</a>`;

    el.innerHTML =
      `<a class="brand" href="/hud/index.html">AI <em>工作台</em></a>` +
      front.map(([h, t]) => link(h, t)).join('') +
      `<span class="more"><span>更多 ▾</span><div class="menu">` +
      rest.map(([h, t]) => link(h, t)).join('') +
      MORE.map(([h, t]) => link(h, t)).join('') + `</div></span>` +
      `<span class="spacer"></span><span class="tip">工作台 — 宇宙 — 世界</span>`;

    // 先移走贴顶层，再决定要不要给 body 让位：
    // ① 有贴顶固定层的全屏页（星图 3D / 世界 3D / 星球）→ 只下移那些层，画面不被压；
    // ② 其余页面（含 overflow:hidden 的流式满高页，如图书馆）→ 让出 44px，必要时连高度一起减。
    const shifted = shiftTopLayers();
    if (!shifted) {
      document.body.classList.add('hudnav-pad');
      const bs = getComputedStyle(document.body);
      const fixedHeight = /^(100%|100vh)$/.test((document.body.style.height || '').trim());
      if (bs.overflow === 'hidden' || fixedHeight) {
        document.documentElement.classList.add('hudnav-shrink');
      }
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', build, { once: true });
  } else {
    build();
  }

  // 转屏/拉窗跨过 900px 时重建一次，否则会停留在另一种布局
  let rt = 0;
  window.addEventListener('resize', () => {
    const el = document.getElementById('hudNav');
    if (!el) return;
    const wasNarrow = el.dataset.narrow === '1';
    if (wasNarrow === (window.innerWidth <= 900)) return;
    clearTimeout(rt);
    rt = setTimeout(() => {
      el.dataset.ready = '0';
      el.innerHTML = '';
      document.body.classList.remove('hudnav-pad');
      document.documentElement.classList.remove('hudnav-shrink');
      build();
    }, 150);
  });
})();
