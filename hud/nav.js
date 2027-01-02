/* 全站统一导航（R174）—— 左侧竖向菜单 + 底部状态栏
 *
 * 页面里只留 <nav id="hudNav"></nav>，其余由本脚本注入：
 *   左侧：首页 / 文件 / 收件箱 / 设置 + 更多（旧入口全折进去）
 *   底部：状态栏，每项 hover 出 tooltip、点击展开面板
 *
 * 全站生效靠的是「每个页面都已经引了 nav.js」这件事，所以任何新页面只要引一次，
 * 菜单与底栏就自动有，不需要逐页复制 DOM。
 */
(() => {
  'use strict';

  // R251：页面里"谁在跑 3D"的统一暂停闸门。
  // 浮窗（win.js）里开着 3D 页时，宿主页再各跑一套渲染循环，老机器直接掉到 5fps。
  // 约定：3D 页在自己的渲染循环里读 `window.__hudPaused()`，为真就只排下一帧、不做活儿。
  let _paused = false;
  addEventListener('hud-pause', (e) => {
    _paused = !!(e && e.detail && e.detail.on);
    document.documentElement.dataset.hudPaused = _paused ? '1' : '0';
  });
  window.__hudPaused = () => _paused;

  // R174b：菜单链接一律用 /hud/ 绝对前缀。根路径 `/` 现在就是首页（世界统一入口），
  // 用相对 href 时浏览器会把 'home.html' 解析成 /home.html —— 首页点菜单全 404。
  const HUD = '/hud/';
  // R237：第一项改成「我的世界」——默认落点就是自己的世界（`/` 也直接跳这里），
  // 首页（卡片版）退到第二项，想找提问区/工作台主页卡再点。
  const MAIN = [
    ['universe3d.html?enter=1', '我的世界', 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18'],
    ['home.html', '首页', 'M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z'],
    ['files.html', '文件', 'M3 6h6l2 2h10v11H3z'],
    ['mail.html', '邮件', 'M3 5h18v10H3zM3 15l3 4h12l3-4'],
    ['settings.html', '设置', 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM4 12h2m12 0h2M12 4v2m0 12v2'],
  ];
  // R242：入口按「真的会用的」重排 —— 用户点名删掉商机/星图/驾驶舱/微观/加工仿真/意识体，
  // 并把两项名字改成一眼能懂的（进化→AI 学习、我的游戏→世界游戏）。
  // 星图不再单列：它就是「我的世界」里切出来的那一个场景（universe3d 的星图 tab）。
  // 每条后面那句是给鼠标悬停看的说明，解决「点进去不知道这页是干嘛的」。
  const GROUPS = [
    ['世界', [
      ['planet.html', '我的星球', '你名下那颗星球的档案：地形、建筑、文件占用'],
      ['games.html', '世界游戏', '只在你自己的世界里跑的游戏，别人看不到'],
      ['chain3d.html', '门牌号链', '把外发邮件算成交易、出块后在 3D 里落方块的存证链'],
      ['world.html', '世界图书馆', '世界里的文件柜与存在图，按世界隔离'],
      ['indoor.html', '室内', '按 seed 建一栋楼，在楼层里走动导航'],
    ]],
    ['沟通', [
      ['mailchat.html', '邮箱对话', '往来邮件就是对话：AI 直接回信，全程留在邮件里可查可转发'],
      ['group.html', '群聊', '工作台内的多人对话与任务协作'],
    ]],
    ['创作', [
      ['model3d.html', '对话建模', '说一句话生成可旋转的三维模型，继续说就能改'],
      ['copilot.html', 'AI 副驾', '本机模型对话：写东西、建模、把结果放进世界'],
      ['evolve.html', 'AI 学习', '把你教它的说法收成样本，训练后越用越准'],
      ['inbox.html', '网页收藏', '把网页/链接存进工作台的抓取暂存区'],
    ]],
    ['经营', [
      ['finance.html', '财务', '钱在哪：现金头寸、发票与红冲、税率试算、汇率、对账与合规'],
      ['pay.html', '收银台', '群钱包充值订单与未成年人门禁，沙箱下单页'],
    ]],
    ['系统', [
      ['status.html', '运行状态', '服务在不在、后台任务、外部通道真假、在线人数、二次验证'],
      ['market.html', '插件市场', '按 registry 验签安装插件：sha256 + Ed25519'],
      ['plugins.html', '已装插件', '看已装插件、权限与沙箱实测结果'],
      ['control.html', 'PC 控制', '浏览本机文件、跑白名单命令（高风险，默认关）'],
      ['admin.html', '审批与举报', '高风险操作的审批单、举报工单；本机操作者在这里拍板'],
    ]],
  ];

  // 带 query 的入口（universe3d.html?enter=1）只按文件名判断高亮
  const here = (location.pathname.split('/').pop() || 'home.html').toLowerCase();
  const isOn = (href) => href.indexOf('/') < 0 && href.split('?')[0].toLowerCase() === here;

  const CSS = `
:root{--wb-side-w:208px;--wb-rail-w:56px;--wb-bar-h:44px;--wb-ink:#93a4c4;--wb-ink-hi:#eaf1ff;--wb-blue:#2f6bff;}
#hudNav{position:fixed;top:0;left:0;bottom:0;width:var(--wb-side-w);z-index:400;
  display:flex;flex-direction:column;background:#070d1b;border-right:1px solid rgba(96,165,250,.20);
  font-family:"Noto Sans SC",system-ui,-apple-system,sans-serif;font-size:13px;
  padding-bottom:26px;/* R237：底栏也是 fixed，菜单底沿跟它同高时会被压住 20px —— 先给底栏让出高度 */
  transition:width .16s ease}
#hudNav .brand{display:flex;align-items:center;gap:8px;height:var(--wb-bar-h);padding:0 14px;
  color:var(--wb-ink-hi);font-weight:600;letter-spacing:.3px;text-decoration:none;white-space:nowrap}
#hudNav .brand em{font-style:normal;color:var(--wb-blue)}
#hudNav .brand .logo{width:18px;height:18px;flex:0 0 18px;border-radius:5px;
  background:linear-gradient(135deg,#2f6bff,#7ee0a0)}
#hudNav .sec{padding:8px 10px 4px;color:#5b6d8c;font-size:11px;letter-spacing:.6px}
#hudNav a.item{display:flex;align-items:center;gap:10px;height:38px;margin:1px 8px;padding:0 10px;
  border-radius:8px;color:var(--wb-ink);text-decoration:none;white-space:nowrap;overflow:hidden}
#hudNav a.item svg{flex:0 0 18px;width:18px;height:18px;stroke:currentColor;fill:none;
  stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
#hudNav a.item:hover{background:rgba(96,165,250,.10);color:var(--wb-ink-hi)}
#hudNav a.item.on{background:rgba(47,107,255,.18);color:#fff}
#hudNav a.item.on svg{stroke:#8ab4ff}
#hudNav .grow{flex:1;overflow:auto}
#hudNav .morebox{margin:2px 8px 6px;border-top:1px solid rgba(96,165,250,.14);padding-top:2px;
  max-height:calc(100vh - 320px);overflow:auto}
/* R259 曾把分组标题压到 10px（按「标签是路的标签、不该跟菜单项抢视线」的通用规则）。
   R264 用户明确改口：分组标题要**比项大**——「世界」必须比下面的「我的星球」显眼，
   分组名才是这一片的分类，项是它下面的具体页面。所以这里反过来：标签 15px/600 更亮，
   项保持 12.5px 略暗。别再把这条改回去。 */
#hudNav .morebox>b{display:block;color:#c3d5f2;font-size:15px;font-weight:600;
  letter-spacing:.4px;padding:12px 8px 5px;line-height:1.2}
#hudNav .morebox .grp{display:grid;grid-template-columns:1fr 1fr;gap:1px 2px}
#hudNav .morebox a{display:block;height:27px;line-height:27px;padding:0 8px;border-radius:6px;
  color:#93a9c9;text-decoration:none;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;font-size:12.5px}
#hudNav .morebox a:hover{background:rgba(96,165,250,.08);color:var(--wb-ink-hi)}
#hudNav .morebox a.on{color:#cfe0ff}
#hudNav .fold{margin:10px 8px 2px;height:28px;border:1px solid rgba(96,165,250,.22);
  border-radius:7px;background:transparent;color:#7f92b2;font-size:12px;cursor:pointer;
  font-family:inherit}
#hudNav .fold:hover{color:var(--wb-ink-hi);border-color:rgba(96,165,250,.4)}
#hudNav[data-fold='1'] .morebox{display:none}
/* 收起态：只留图标，鼠标移上去自己展开 */
#hudNav[data-rail='1']{width:var(--wb-rail-w)}
#hudNav[data-rail='1'] .brand span.t,#hudNav[data-rail='1'] .sec,
#hudNav[data-rail='1'] .item span,#hudNav[data-rail='1'] .morebox,
#hudNav[data-rail='1'] .fold{display:none}
#hudNav[data-rail='1'] .item{justify-content:center;padding:0}
#hudNav[data-rail='1']:hover{width:var(--wb-side-w)}
#hudNav[data-rail='1']:hover .brand span.t,#hudNav[data-rail='1']:hover .sec,
#hudNav[data-rail='1']:hover .item span,#hudNav[data-rail='1']:hover .morebox,
#hudNav[data-rail='1']:hover .fold{display:block}
#hudNav[data-rail='1']:hover .item{justify-content:flex-start;padding:0 10px}

/* 页面让位：左侧栏宽度 */
body.hudnav-pad{padding-left:var(--wb-side-w) !important;transition:padding-left .16s ease}
body.hudnav-rail{padding-left:var(--wb-rail-w) !important}
html.hudnav-shrink body{width:auto !important}
html.hudnav-shrink body.hudnav-pad{width:calc(100% - var(--wb-side-w)) !important}
html.hudnav-shrink body.hudnav-rail{width:calc(100% - var(--wb-rail-w)) !important}

/* 底栏 */
#wbStatus{position:fixed;left:0;right:0;bottom:0;height:26px;z-index:399;display:flex;
  align-items:center;gap:2px;padding:0 8px 0 calc(var(--wb-side-w) + 8px);
  background:#060a14;border-top:1px solid rgba(96,165,250,.16);color:#7f92b2;
  font-family:"Noto Sans SC",system-ui,sans-serif;font-size:11.5px;
  transition:padding-left .16s ease}
body.hudnav-rail #wbStatus{padding-left:calc(var(--wb-rail-w) + 8px)}
#wbStatus .st{display:flex;align-items:center;gap:5px;height:20px;padding:0 8px;border-radius:5px;
  cursor:pointer;white-space:nowrap}
#wbStatus .st:hover{background:rgba(96,165,250,.12);color:#dbe6ff}
#wbStatus .st .dot{width:6px;height:6px;border-radius:50%;background:#4b5f80}
#wbStatus .st .dot.ok{background:#3ddc97}
#wbStatus .st .dot.warn{background:#ffb020}
#wbStatus .st .dot.bad{background:#ff5c5c}
#wbStatus .sp{flex:1}
#wbStatus .panel{position:fixed;bottom:26px;left:calc(var(--wb-side-w) + 8px);min-width:260px;
  max-width:420px;max-height:60vh;overflow:auto;background:#0b1526;
  border:1px solid rgba(96,165,250,.26);border-radius:8px;padding:10px 12px;display:none;
  color:#c8d6ee;font-size:12px;line-height:1.7;box-shadow:0 12px 32px rgba(0,0,0,.45)}
#wbStatus .panel.on{display:block}
#wbStatus .panel h4{margin:0 0 6px;font-size:12px;color:#eaf1ff;font-weight:600}
#wbStatus .panel .kv{display:flex;justify-content:space-between;gap:14px}
#wbStatus .panel .kv b{font-weight:400;color:#8fa4c8}
#wbStatus .panel code{background:rgba(96,165,250,.10);padding:1px 5px;border-radius:4px;
  font-family:ui-monospace,Consolas,monospace;font-size:11px}
@media (max-width:900px){
  :root{--wb-side-w:var(--wb-rail-w)}
  #hudNav .brand span.t,#hudNav .sec,#hudNav .item span,#hudNav .morebox,#hudNav .fold{display:none}
  #hudNav .item{justify-content:center;padding:0}
}
`;

  (function shell() {
    if (!document.querySelector('link[data-wb-shell]')) {
      const l = document.createElement('link');
      l.rel = 'stylesheet';
      l.href = HUD + 'shell.css';
      l.dataset.wbShell = '1';
      document.head.appendChild(l);
    }
  })();

  // R221：被工作台浮窗（iframe）装进来的页面不再造一份侧栏/底栏。
  // 否则「在工作台里打开邮件」会得到「工作台 → 浮窗 → 又一层工作台导航」，看上去像把整个
  // 工作台塞进了窗口，还白占掉一圈宽度。嵌入模式下只露页面内容本身。
  const EMBEDDED = (() => { try { return window.top !== window.self; } catch (e) { return true; } })();

  // R221：「一切都在工作台里显示」——把 win.js 跟着 nav.js 一起加载。
  // 以前只有 home.html / universe3d.html 引了它，别的页面点外链就直接弹新浏览器标签，
  // 用户看到的是浏览器自己的窗口和地址栏。现在全站都带上 WBWin，外链与新窗口一律进工作台浮窗。
  (function loadWin() {
    if (window.WBWin) return;
    // R238：浮窗里的页面（iframe）不能自己再开一层窗（R221 的「别套两层导航」），
    // 但也不能把站外链接甩给浏览器 —— 那段以前是空白：iframe 里 nav.js 直接 return，
    // 于是浮窗里点邮件里的链接照样弹一个新浏览器标签。现在转交父页面的 WBWin。
    if (EMBEDDED) {
      const topWin = (() => { try { return window.top; } catch (e) { return null; } })();
      if (!topWin) return;
      // 父页的 win.js 是 defer 加载的，这里不能一上来就判空 —— 到点击那一刻再取。
      const boss = () => { try { return topWin.WBWin || null; } catch (e) { return null; } };
      const label = (a) => ((a.getAttribute('title') || a.textContent || '页面')
        .replace(/\s+/g, ' ').trim().slice(0, 28) || '页面');
      document.addEventListener('click', (e) => {
        const a = e.target && e.target.closest ? e.target.closest('a') : null;
        if (!a) return;
        const href = a.getAttribute('href') || '';
        if (!href || href === '#' || /^(javascript|mailto|tel):/i.test(href)) return;
        let abs;
        try { abs = new URL(href, location.href).href; } catch (err) { return; }
        if (!/^https?:/i.test(abs)) return;
        const blank = (a.getAttribute('target') || '').toLowerCase() === '_blank';
        const cross = abs.indexOf(location.origin + '/') !== 0;
        if (!blank && !cross) return;          // 站内链接就在浮窗里走，不惊动父页面
        const W = boss();
        if (!W) return;                        // 父页面没有 WBWin：交给浏览器默认行为，不会更糟
        e.preventDefault();
        e.stopPropagation();
        try { W.openUrl(abs, label(a)); } catch (err) { location.href = abs; }
      }, true);
      const nativeOpenInFrame = window.open;
      window.open = function (url) {
        const W = boss();
        if (!url || !W) return nativeOpenInFrame.apply(window, arguments);
        try { W.openUrl(url, '页面'); return null; }
        catch (err) { return nativeOpenInFrame.apply(window, arguments); }
      };
      return;
    }
    const s = document.createElement('script');
    s.src = HUD + 'win.js';
    s.defer = true;
    document.head.appendChild(s);
  })();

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
  window.wbAuthBad = authBad;

  const token = () => localStorage.getItem('wb_token') || '';
  const H = (() => {
    // R174b：没 token 不再弹那条红带。本地工作台是「本地信任」模式 ——
    // /api/auth/me 确实回 401，但 site / model3d / inbox 这些接口都照常读，
    // 一条「尚未登录，页面数据为空」压在最顶上，既不是事实，也把首屏挤掉了。
    // 现在只处理「本来有 token、结果过期」这一种真异常；未登录状态在底栏「用户」里说明。
    const tk = token();
    if (!tk) return;
    fetch('/api/auth/me', { headers: { Authorization: 'Bearer ' + tk } })
      .then((r) => (r.status === 401 ? authBad('登录已过期，请重新登录') : null))
      .catch(() => {});
  })();

  // 贴左边/顶边的固定层要跟着让位，否则全屏 3D 页会被侧栏压住
  function shiftEdgeLayers() {
    let n = 0;
    for (const el of document.body.querySelectorAll('header,.topbar,.top,.layer,#hud,.hud,nav')) {
      if (el.id === 'hudNav' || el.closest('#hudNav')) continue;
      const st = getComputedStyle(el);
      if (st.position !== 'fixed' && st.position !== 'absolute') continue;
      if (parseFloat(st.left || '0') === 0) { el.style.left = 'var(--wb-side-w)'; n += 1; }
    }
    return n;
  }

  const svg = (d) => `<svg viewBox="0 0 24 24"><path d="${d}"/></svg>`;

  function build() {
    // 嵌入模式：把自带 nav 收掉，让页面内容铺满浮窗（R221）
    if (EMBEDDED) {
      const host = document.getElementById('hudNav');
      if (host) host.remove();
      const top = document.querySelector('.top');
      if (top) top.remove();
      document.documentElement.dataset.wbEmbed = '1';
      const st2 = document.createElement('style');
      st2.textContent = 'html[data-wb-embed="1"] body{padding-left:0 !important;padding-bottom:0 !important}';
      document.head.appendChild(st2);
      return;
    }
    const el = document.getElementById('hudNav');
    if (!el || el.dataset.ready === '1') return;
    el.dataset.ready = '1';
    el.dataset.fold = localStorage.getItem('wb_more_folded') === '1' ? '1' : '0';
    el.dataset.rail = localStorage.getItem('wb_rail') === '1' ? '1' : '0';

    const style = document.createElement('style');
    style.textContent = CSS;
    document.head.appendChild(style);

    el.innerHTML =
      `<a class="brand" href="/hud/home.html" title="AI 工作台 · 首页"><i class="logo"></i>` +
      `<span class="t">AI <em>工作台</em></span></a>` +
      `<div class="sec">导航</div>` +
      MAIN.map(([h, t, d]) =>
        `<a class="item ${isOn(h) ? 'on' : ''}" href="${HUD}${h}" title="${t}"` +
        (h.indexOf('universe3d') === 0 ? ' data-wb3d="1"' : '') +
        `>${svg(d)}<span>${t}</span></a>`
      ).join('') +
      // R237：分组后整块只有 ~340px 高，不再需要靠 flex 把它顶到底部 ——
      // 顶到底部会在「设置」和「更多入口」之间留出一大段空档，看着像掉了一块。
      `<button class="fold" id="wbFold">更多入口</button>` +
      `<div class="morebox">` +
      GROUPS.map(([g, items]) =>
        `<b>${g}</b><div class="grp">` + items.map(([h, t, d]) =>
          `<a href="${h.charAt(0) === '/' ? h : HUD + h}" class="${isOn(h) ? 'on' : ''}" ` +
          `title="${d ? d : t}">${t}</a>`).join('') + `</div>`).join('') +
      `</div>` +
      `<div class="grow"></div>`;

    // 让位
    if (!shiftEdgeLayers()) {
      document.body.classList.add('hudnav-pad');
      const bs = getComputedStyle(document.body);
      if (bs.overflow === 'hidden' || /^(100%|100vh)$/.test((document.body.style.height || '').trim())) {
        document.documentElement.classList.add('hudnav-shrink');
      }
    }
    if (el.dataset.rail === '1') {
      document.body.classList.remove('hudnav-pad');
      document.body.classList.add('hudnav-rail');
    }

    const fold = document.getElementById('wbFold');
    fold.onclick = () => {
      const on = el.dataset.fold === '1';
      el.dataset.fold = on ? '0' : '1';
      localStorage.setItem('wb_more_folded', on ? '0' : '1');
      fold.textContent = on ? '收起入口' : '更多入口';
    };
    fold.textContent = el.dataset.fold === '1' ? '收起入口' : '更多入口';

    buildStatus();
  }

  // ---------------------------------------------------------------- 底部状态栏
  const PANELS = {};
  function buildStatus() {
    if (document.getElementById('wbStatus')) return;
    const bar = document.createElement('div');
    bar.id = 'wbStatus';
    bar.innerHTML =
      `<span class="st" data-p="engine" title="点击查看 AI 引擎：规则编译器与本机模型的真实状态">` +
      `<i class="dot"></i><span>引擎</span></span>` +
      `<span class="st" data-p="store" title="点击查看存储：模型库、世界增量、上传文件的落盘位置与占用">` +
      `<i class="dot ok"></i><span>存储</span></span>` +
      `<span class="st" data-p="ver" title="点击查看版本：当前前后端版本号与最近一次提交">` +
      `<i class="dot ok"></i><span>版本</span></span>` +
      `<span class="st" data-p="net" title="点击查看服务：当前端口、启动方式与孤儿端口提示">` +
      `<i class="dot"></i><span>服务</span></span>` +
      `<span class="sp"></span>` +
      `<span class="st" data-p="user" title="点击查看当前登录身份与令牌状态">` +
      `<i class="dot ok"></i><span>${token() ? '已登录' : '本机操作者'}</span></span>` +
      `<div class="panel" id="wbStPanel"></div>`;
    document.body.appendChild(bar);
    document.body.style.paddingBottom = '28px';

    const panel = bar.querySelector('#wbStPanel');
    const close = () => panel.classList.remove('on');
    bar.querySelectorAll('.st').forEach((s) => {
      s.onclick = async () => {
        const p = s.dataset.p;
        if (panel.classList.contains('on') && panel.dataset.p === p) return close();
        panel.dataset.p = p;
        panel.innerHTML = '<h4>读取中…</h4>';
        panel.classList.add('on');
        panel.innerHTML = await (PANELS[p] || (async () => '<h4>无此面板</h4>'))();
      };
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('#wbStatus')) close();
    }, true);
  }

  const kv = (k, v) => `<div class="kv"><b>${k}</b><span>${v}</span></div>`;
  const jfetch = (u) => fetch(u, { headers: { Authorization: 'Bearer ' + token() } })
    .then((r) => (r.ok ? r.json() : null)).catch(() => null);

  PANELS.engine = async () => {
    const j = await jfetch('/api/model3d/engine');
    if (!j) return '<h4>AI 引擎</h4>接口无响应';
    const dot = j.usable ? 'ok' : 'warn';
    return `<h4>AI 引擎 <i class="dot ${dot}" style="display:inline-block;vertical-align:middle"></i></h4>` +
      kv('规则编译', '可用 · 0 ms') +
      kv('本机权重', j.model || '未选') +
      kv('可用权重', (j.models || 0) + ' 个') +
      kv('已加载', j.loaded ? '是' : '否') +
      kv('运行时', j.runtime || '—') +
      (j.error ? kv('错误', j.error) : '') +
      `<div style="margin-top:6px;color:#7f92b2">规则先跑、秒回；只有认不出构件时才问本机模型（2–4 s）。</div>`;
  };
  PANELS.store = async () => {
    const j = await jfetch('/api/hud/dirs');
    const rows = j && (j.dirs || j.items) ? (j.dirs || j.items) : [];
    return '<h4>存储</h4>' +
      (rows.length ? rows.map((d) => kv(d.name || d.path, (d.exists === false ? '不存在' : '在位') +
        (d.files != null ? ' · ' + d.files + ' 个文件' : ''))).join('')
        : kv('模型库', 'D:\\wasily_models') + kv('截图', 'docs/screenshots')) +
      `<div style="margin-top:6px;color:#7f92b2">建模模型与对话存在浏览器 localStorage，不占服务端空间。</div>`;
  };
  PANELS.ver = async () => {
    const j = await jfetch('/api/hud/version');
    return '<h4>版本</h4>' +
      kv('前端', (j && (j.frontend || j.hud)) || 'R174') +
      kv('后端', (j && (j.backend || j.app)) || '—') +
      kv('导航', '左侧四项 + 更多入口') +
      kv('底栏', '悬停提示 · 点击展开');
  };
  PANELS.net = async () => {
    const o = location.origin;
    return '<h4>服务</h4>' +
      kv('当前地址', `<code>${o}</code>`) +
      kv('端口', location.port || '80') +
      kv('页面', location.pathname) +
      `<div style="margin-top:6px;color:#7f92b2">若新接口报 404、代码却明明写好了，
       多半是旧进程的孤儿 socket 在吃请求：换端口重启，别用 <code>--reload</code>。</div>`;
  };
  PANELS.user = async () => {
    const j = await jfetch('/api/auth/me');
    return '<h4>登录身份</h4>' +
      kv('用户', (j && (j.username || j.email || j.user)) || '本地单用户') +
      kv('令牌', token() ? '已持有' : '无') +
      kv('模式', '本地信任（读接口放行）');
  };

  // R221：被工作台浮窗（iframe）装进来的页面不再造一份侧栏/底栏（见 build() 顶部）。

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', build, { once: true });
  } else {
    build();
  }

  let rt = 0;
  window.addEventListener('resize', () => {
    clearTimeout(rt);
    rt = setTimeout(() => {
      const el = document.getElementById('hudNav');
      if (el && el.dataset.ready === '1' && !document.body.classList.contains('hudnav-pad')
          && !document.body.classList.contains('hudnav-rail')) build();
    }, 200);
  });
})();
