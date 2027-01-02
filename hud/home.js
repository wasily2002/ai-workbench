/* 首页逻辑（R174）。外链是为了让 HTML 里不出现内联脚本的尖括号，页面更稳。 */
const token = () => localStorage.getItem('wb_token') || '';
const $ = (id) => document.getElementById(id);
const j = (u, o) => fetch(u, Object.assign({headers: {Authorization: 'Bearer ' + token()}}, o || {}))
  .then(r => r.ok ? r.json() : null).catch(() => null);
const toast = (t) => { const e = $('toast'); e.textContent = t; e.classList.add('on');
  clearTimeout(e._t); e._t = setTimeout(() => e.classList.remove('on'), 1800); };

const MODE_TXT = {github: 'GitHub Pages', local: '本机工作台', custom: '自定义站点', off: '未启用'};

/* 豆包式输入框：挂在 #ask，回答落到 #thread */
let askApi = null;
if (window.WBComposer) {
  askApi = WBComposer.mount($('ask'), {
    thread: $('thread'),
    placeholder: '给 AI 说点什么…  例：把这周的记录整理成周报；/建模 一句话建个接待台',
    onToast: toast,
  });
}

/* 空对话时的推荐问法，豆包首屏那几个胶囊的做法：点一下直接发。
   有了一句对话就收起来，别一直挂着占地方。 */
(function () {
  const ask = $('ask');
  const thread = $('thread');
  if (!ask || !thread || !askApi) return;
  const PROMPTS = [
    '工作台里现在有哪些功能，各是干什么的？',
    '这周我都干了什么？整理成周报',
    '把这个月的发票和对账情况说清楚',
  ];
  const box = document.createElement('div');
  box.className = 'qchips';
  box.innerHTML = PROMPTS.map((p, i) =>
    '<button data-i="' + i + '">' + p.replace(/[<>]/g, '') + '</button>').join('');
  ask.parentNode.insertBefore(box, ask.nextSibling);
  box.querySelectorAll('button').forEach((b) => {
    b.onclick = () => { askApi.set(PROMPTS[+b.dataset.i]); askApi.focus(); askApi.send(); };
  });
  const sync = () => { box.style.display = thread.children.length ? 'none' : 'flex'; };
  const mo = new MutationObserver(sync);
  mo.observe(thread, {childList: true});
  sync();
})();

/* 「放进来的窗口」：世界里开浮窗 → 点「放进工作台」→ 这里出卡片 */
function paintDocked() {
  const box = $('docked');
  if (!box) return;
  const rows = (window.WBWin ? WBWin.dock() : []);
  if (!rows.length) {
    box.innerHTML = '<div class="muted" style="font-size:12px;padding:4px 0">' +
      '还没有放进来的窗口。在 3D 世界里点那块主页屏，浮窗右上角有「放进工作台」。</div>';
    return;
  }
  box.innerHTML = rows.map((r, i) => {
    const u = r.url || '';
    const label = u.charAt(0) === '/' ? '本站' : (u.split('/')[2] || '外部');
    return '<a class="entry" data-i="' + i + '" href="#" title="' + (u || '') + '">' +
      '<i class="ic">窗</i><span class="tx"><b>' + (r.title || '窗口') + '</b><span>' + label +
      '</span></span></a>';
  }).join('') + '<button class="btn" id="dockClear" style="margin-top:6px">清空列表</button>';

  box.querySelectorAll('.entry').forEach((a) => {
    a.onclick = (e) => {
      e.preventDefault();
      const r = rows[+a.dataset.i];
      if (!r) return;
      if (window.WBWin) WBWin.open({title: r.title, url: r.url});
      else window.open(r.url, '_blank', 'noopener');
    };
  });
  const c = $('dockClear');
  if (c) c.onclick = () => { localStorage.removeItem('wb_docked'); paintDocked(); };
}
paintDocked();
const dockAdd = $('dockAdd');
if (dockAdd) {
  dockAdd.onclick = () => {
    if (!window.WBWin) return;
    WBWin.open({title: '工作台主页', url: $('siteOpen').href || '/hud/home.html'});
  };
}
addEventListener('storage', (e) => { if (e.key === 'wb_docked') paintDocked(); });

(async () => {
  const s = await j('/api/site/home');
  const mode = (s && s.mode) || 'github';
  const url = (s && s.url) || '';
  $('siteUrl').textContent = url || '（未设置）';
  $('siteOpen').href = url || '#';
  $('siteOwner').textContent = '来源：' + (MODE_TXT[mode] || mode) + (s && s.updated_at ? ' · 更新于 ' + s.updated_at : '');
  $('stSite').textContent = MODE_TXT[mode] || mode;
  const dot = $('siteDot');
  if (mode === 'off' || !url) {
    dot.className = 'dot warn';
    $('siteHint').textContent = '还没设置主页。去「设置」里选 GitHub Pages、本机工作台，或填一个自定义地址。';
  } else if (url.charAt(0) === '/') {
    dot.className = 'dot ok';
    $('siteFrame').src = url;
    $('siteHint').textContent = '预览的是本机工作台页面（同源，可直接预览）。';
  } else {
    dot.className = 'dot ok';
    $('siteFrame').src = url;
    $('siteHint').textContent = '预览走的是对方站点的 X-Frame-Options：被拒绝时这里会空白，点「打开」在新窗口看。';
  }

  const e = await j('/api/model3d/engine');
  if (e) {
    $('stEngine').textContent = e.usable ? '规则秒回 + 本机 AI' : '仅规则（本机模型不可用）';
    $('stModel').textContent = e.model || '—';
    $('stPill').textContent = e.usable ? '正常' : '降级';
    $('stPill').className = 'pill' + (e.usable ? ' on' : '');
  } else {
    $('stEngine').textContent = '接口无响应';
  }
  $('stPort').textContent = location.port || '80';
  $('stUser').textContent = token() ? '已登录' : '未登录（本地信任）';
})();
