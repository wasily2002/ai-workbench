/* 设置页逻辑（R174）。外部文件而不是内联，避免 HTML 被内联脚本里的尖括号截断。 */
const token = () => localStorage.getItem('wb_token') || '';
const $ = (id) => document.getElementById(id);
const j = (u, o) => fetch(u, Object.assign({headers: {Authorization: 'Bearer ' + token()}}, o || {}))
  .then(r => r.ok ? r.json() : null).catch(() => null);
const toast = (t) => {
  const e = $('toast'); e.textContent = t; e.classList.add('on');
  clearTimeout(e._t); e._t = setTimeout(() => e.classList.remove('on'), 1800);
};

const PRESET = {
  github: 'https://wasily2002.github.io/ai-workbench/',
  local: '/static/app.html',
  custom: ''
};
let mode = 'github';

function paint(m) {
  mode = m;
  document.querySelectorAll('#seg button').forEach(b => b.classList.toggle('on', b.dataset.m === m));
  $('url').disabled = (m === 'off');
  $('probe').disabled = (m === 'off');
  if (m !== 'custom' && PRESET[m]) $('url').value = PRESET[m];
  if (m === 'off') $('url').value = '';
  $('dot').className = 'dot' + (m === 'off' ? ' warn' : ' ok');
}

document.querySelectorAll('#seg button').forEach(b => {
  b.onclick = () => paint(b.dataset.m);
});

(async () => {
  // 邮件账号状态（R176）：只显示账号数与连接状态，凭据永远不回传
  const mc = await j('/api/mail/config');
  if (mc && $('mailStat')) {
    const accs = mc.accounts || [];
    $('mailStat').innerHTML = accs.length
      ? accs.map((a) => `${a.email}　${a.last_error ? '<span style="color:#ff5c5c">连接失败</span>'
          : '<span style="color:#3ddc97">正常</span>'}`
          + (a.last_sync_at ? `　上次收信 ${a.last_sync_at.replace('T', ' ').slice(0, 16)}` : '')).join('<br>')
      : '还没有邮箱账号。点「打开邮件」进去添加——填对了授权码，收件箱里就是你真实邮箱的信。';
  }
})();

(async () => {
  const s = await j('/api/site/home');
  if (s && s.ok !== false) {
    $('url').value = s.url || '';
    $('title').value = s.title || '工作台主页';
    paint(s.mode || 'github');
    $('url').value = s.url || $('url').value;
  } else {
    paint('github');
  }
  $('sOrigin').textContent = location.origin;
  $('sPort').textContent = location.port || '80';
  $('sPath').textContent = location.pathname;
  engine();
})();

async function engine() {
  const e = await j('/api/model3d/engine');
  if (!e) { $('ePill').textContent = '无响应'; return; }
  $('eModel').textContent = e.model || '—';
  $('eCount').textContent = (e.models || 0) + ' 个';
  $('eLoaded').textContent = e.loaded ? '是' : '否';
  $('eRt').textContent = e.runtime || '—';
  $('ePill').textContent = e.usable ? (e.loaded ? '已就绪' : '可用') : '仅规则';
  $('ePill').className = 'pill' + (e.usable ? ' on' : '');
}

$('probe').onclick = async () => {
  const u = $('url').value.trim();
  $('probePill').textContent = '探测中…';
  const r = await j('/api/site/probe?url=' + encodeURIComponent(u));
  const ok = !!(r && r.ok);
  $('probePill').textContent = ok ? ('可达' + (r.status ? ' ' + r.status : '')) : '不可达';
  $('probePill').className = 'pill' + (ok ? ' on' : '');
  $('msg').textContent = ok ? '地址可访问。' : ('探测失败：' + ((r && r.detail) || '未知原因'));
};

$('save').onclick = async () => {
  const body = {mode: mode, url: $('url').value.trim(), title: $('title').value.trim() || '工作台主页'};
  const r = await j('/api/site/home', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token()},
    body: JSON.stringify(body)
  });
  if (r && r.ok) { toast('已保存'); $('msg').textContent = '已保存：' + (r.url || '（未启用）'); }
  else { toast('保存失败'); $('msg').textContent = '保存失败：' + ((r && r.detail) || '接口无响应'); }
};

$('reset').onclick = () => { paint('github'); $('title').value = '工作台主页'; };

$('warm').onclick = async () => {
  const r = await j('/api/model3d/warm', {method: 'POST'});
  toast(r ? '已开始预热，稍候刷新' : '预热接口无响应');
  setTimeout(engine, 5000);
};

$('rail').onclick = () => {
  const on = localStorage.getItem('wb_rail') === '1';
  localStorage.setItem('wb_rail', on ? '0' : '1');
  toast(on ? '已恢复完整菜单' : '已切为图标栏');
  setTimeout(() => location.reload(), 500);
};

$('fold').onclick = () => {
  const on = localStorage.getItem('wb_more_folded') === '1';
  localStorage.setItem('wb_more_folded', on ? '0' : '1');
  toast(on ? '已展开更多入口' : '已收起更多入口');
  setTimeout(() => location.reload(), 500);
};
