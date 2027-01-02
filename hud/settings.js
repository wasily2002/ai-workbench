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

/* ---------------- R194：自我升级历史 ---------------- */
const KIND_LABEL = {kw: '说法路由', persona: '说话方式', default: '默认参数', note: '待办'};
const ST_LABEL = {proposed: '等确认', applied: '已生效', rejected: '已取消', rolled_back: '已回滚'};
const post = (u, body) => j(u, {
  method: 'POST',
  headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token()},
  body: JSON.stringify(body || {})
});
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

async function suLoad() {
  const [sum, list] = await Promise.all([j('/api/ai/selfup/summary'), j('/api/ai/selfup/list?limit=20')]);
  if (!sum) { $('suPill').textContent = '无响应'; return; }
  $('suPill').textContent = (sum.proposed ? (sum.proposed + ' 条等确认') : (sum.applied + ' 条已生效'));
  $('suPill').className = 'pill' + (sum.proposed ? '' : (sum.applied ? ' on' : ''));
  $('suPersona').textContent = sum.persona || '（未设，用默认口径）';
  const d = sum.defaults || {};
  $('suDefaults').textContent = Object.keys(d).length
    ? Object.entries(d).map(([t, kv]) => t + ' → ' + JSON.stringify(kv)).join('；') : '（未设）';

  const items = (list && list.items) || [];
  if (!items.length) {
    $('suList').innerHTML = '<div class="hint">还没有任何提案。在副驾里说一句「我要给你升级：…」试试。</div>';
    return;
  }
  $('suList').innerHTML = items.map(it => `
    <div class="row2" data-id="${it.id}">
      <div class="top">
        <b>${esc(it.title)}</b>
        <i class="k">${KIND_LABEL[it.kind] || it.kind}</i>
        <i class="st ${it.status}">${ST_LABEL[it.status] || it.status}</i>
        <span class="sp"></span>
        ${it.status === 'applied' ? '<button class="mini" data-a="back">回滚</button>' : ''}
      </div>
      <div class="why">${esc(it.why)}</div>
    </div>`).join('');

  $('suList').querySelectorAll('[data-a="back"]').forEach(btn => {
    btn.onclick = async () => {
      const id = Number(btn.closest('.row2').dataset.id);
      const r = await post('/api/ai/selfup/rollback', {id});
      toast(r && r.ok ? '已回滚' : ('回滚失败：' + ((r && r.error) || '接口无响应')));
      suLoad();
    };
  });
}
suLoad();

/* ---------------- R196：代码补丁历史 ---------------- */
const PT_LABEL = {proposed: '等确认', verified: '已验证', applied: '已写入',
                  failed: '失败已回滚', rolled_back: '已回滚', rejected: '已放弃'};

async function ptLoad() {
  const [sum, list] = await Promise.all([j('/api/selfpatch/summary'), j('/api/selfpatch/list?limit=20')]);
  if (!sum) { $('ptPill').textContent = '无响应'; return; }
  const n = (sum.proposed || 0) + (sum.verified || 0);
  $('ptPill').textContent = n ? (n + ' 条待处理') : ((sum.applied || 0) + ' 条已写入');
  $('ptPill').className = 'pill' + (n ? '' : ((sum.applied || 0) ? ' on' : ''));
  const items = (list && list.items) || [];
  if (!items.length) {
    $('ptList').innerHTML = '<div class="hint">还没有补丁记录。在副驾里说「打个补丁：某文件 把「原文」换成「新文」」试试；'
      + '预览时只验证不写入，试完点「不要」不留痕迹。</div>';
    return;
  }
  $('ptList').innerHTML = items.map(it => {
    const e = (it.edits || [])[0] || {};
    const files = (it.edits || []).length;
    return `<div class="row2" data-id="${it.id}">
      <div class="top">
        <b>#${it.id} ${esc(e.path || '')}${files > 1 ? ' 等 ' + files + ' 个文件' : ''}</b>
        <i class="st ${it.status}">${PT_LABEL[it.status] || it.status}</i>
        <span class="sp"></span>
        ${it.status === 'proposed' ? '<button class="mini" data-a="vf">先验证</button><button class="mini" data-a="no">不要</button>' : ''}
        ${it.status === 'verified' ? '<button class="mini" data-a="ok">确认应用</button><button class="mini" data-a="no">不要</button>' : ''}
        ${it.status === 'applied' ? '<button class="mini" data-a="back">回滚</button>' : ''}
      </div>
      <div class="why mono" style="white-space:pre-wrap">− ${esc(String(e.find || '').slice(0, 120))}
+ ${esc(String(e.replace || '').slice(0, 120))}</div>
      <div class="why">${esc(it.why || '')}
        <span style="color:var(--ink-3)"> · ${esc((it.created_at || '').replace('T', ' ').slice(0, 16))}</span>
        ${it.status === 'failed' ? '<span style="color:#ff7a7a"> · 写入后编译不过，已自动回滚</span>' : ''}</div>
    </div>`;
  }).join('');

  $('ptList').querySelectorAll('.row2').forEach(row => {
    const id = Number(row.dataset.id);
    const bind = (a, fn) => { const b = row.querySelector(`[data-a="${a}"]`); if (b) b.onclick = fn; };
    bind('vf', async () => {
      toast('正在副本上编译…');
      const r = await post(`/api/selfpatch/${id}/verify`, {});
      if (!r) { toast('接口无响应'); return; }
      if (!r.ok) {
        const bad = (r.items || []).filter(x => !x.pass).map(x => x.detail).join('；');
        toast('没通过：' + (bad || '未知原因'));
      } else toast('副本上编译/结构检查通过');
      ptLoad();
    });
    bind('ok', async () => {
      const r = await post(`/api/selfpatch/${id}/apply`, {confirm: true});
      toast(r && r.ok ? '已写入，重启后生效' : ('没写入：' + ((r && (r.detail || r.error)) || '接口无响应')));
      ptLoad();
    });
    bind('back', async () => {
      const r = await post(`/api/selfpatch/${id}/rollback`, {});
      toast(r && r.ok ? '已从备份恢复' : ('回滚失败：' + ((r && r.error) || '接口无响应')));
      ptLoad();
    });
    bind('no', async () => {
      await post(`/api/selfpatch/${id}/reject`, {});
      toast('已放弃');
      ptLoad();
    });
  });
}
ptLoad();

/* ---------------- R198：模型分层（拆解 / 执行） ---------------- */
async function mtLoad() {
  const s = await j('/api/model-tiers');
  if (!s || s.ok === false) { $('mtPill').textContent = '无响应'; return; }
  const p = s.planner || {}, e = s.executor || {};
  $('mtPill').textContent = p.ready ? '两层就绪' : (e.ready ? '缺拆解层' : '都没就绪');
  $('mtPill').className = 'pill' + (p.ready && e.ready ? ' on' : (p.ready || e.ready ? '' : ' warn'));
  $('mtPlanner').textContent = p.ready
    ? ((p.model || '—') + ' @ ' + (p.base_url || '').replace(/^https?:\/\//, '')
       + (p.has_key ? ' · key' + (p.key_tail || '') : ''))
    : ('未配置 — ' + (p.why || ''));
  $('mtExec').textContent = (e.ready ? '可用' : '未就绪') + ' · 当前加载 ' + (e.model || '无权重')
    + ' · 执行层默认 ' + (e.effective || '—') + (e.runtime ? ' · ' + e.runtime : '');
  if (p.base_url) $('mtUrl').value = p.base_url;
  if (p.model) $('mtModel').value = p.model;
  // 执行层权重下拉：只列本机真有的，选「跟默认」就等于不指定
  const sel = $('mtExecModel');
  if (sel && (e.choices || []).length) {
    const cur = e.pick || '';
    sel.innerHTML = '<option value="">执行层权重：跟默认（' + (e.effective || e.model || '—') + '）</option>'
      + e.choices.map(m => '<option value="' + m.name + '">' + m.name
        + '（' + (m.gb || 0) + ' GB' + (m.lora ? ' · LoRA' : '') + (m.vision ? ' · 视觉' : '') + '）'
        + '</option>').join('');
    sel.value = cur;
  }
  $('mtKey').placeholder = p.has_key
    ? ('已保存（尾号' + (p.key_tail || '') + '），不改就别填')
    : 'API key（只存本机，回显只给尾号）';
}

$('mtSave').onclick = async () => {
  const body = {planner: {base_url: $('mtUrl').value.trim(), model: $('mtModel').value.trim()},
                executor: {model: ($('mtExecModel') || {}).value || ''}};
  // key 留空 = 不改（后端认 __keep__），免得只改个模型名就把 key 抹掉
  body.planner.key = $('mtKey').value.trim() || '__keep__';
  const r = await post('/api/model-tiers/save', body);
  if (!r || r.ok === false) { $('mtOut').textContent = '保存失败'; return; }
  $('mtKey').value = '';
  $('mtOut').textContent = '已保存';
  mtLoad();
};

$('mtTest').onclick = async () => {
  $('mtOut').textContent = '正在试拆…';
  const r = await post('/api/model-tiers/split', {need: '把 PDF 里的表格抽成 Excel'});
  if (!r) { $('mtOut').textContent = '接口无响应'; return; }
  if (r.ok === false) {
    $('mtOut').textContent = '没拆成：' + (r.detail || r.error) + (r.note ? '（' + r.note + '）' : '');
    return;
  }
  $('mtOut').textContent = '拆出 ' + (r.steps || []).length + ' 步 · ' + (r.ms || 0) + ' ms：'
    + (r.steps || []).map(x => x.goal).join(' / ');
};
mtLoad();

// ---------------- R199 长记忆 ----------------
function escHtml(s) {
  return String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
}
function lmRow(it) {
  const when = it.ts ? new Date(it.ts * 1000).toLocaleDateString('zh-CN', {month: '2-digit', day: '2-digit'}) : '—';
  const tag = it.pinned ? '<span class="pill on" style="margin-right:6px">置顶</span>' : '';
  const sc = (it.score !== undefined && it.score !== null) ? ' · 分 ' + it.score : '';
  return '<div class="kv"><b>#' + it.id + ' ' + when + '</b><span>' + tag
    + escHtml((it.text || '').slice(0, 90)) + sc + '</span></div>';
}
async function lmLoad(q) {
  const s = await j('/api/long-memory' + (q ? '?q=' + encodeURIComponent(q) : ''));
  if (!s || s.ok === false) { $('lmPill').textContent = '无响应'; return; }
  $('lmPill').textContent = s.rows ? ('记得 ' + s.rows + ' 条') : '还是空的';
  $('lmPill').className = 'pill' + (s.rows ? ' on' : ' warn');
  $('lmDb').textContent = (s.db || '—') + ' · ' + Math.max(1, Math.round((s.bytes || 0) / 1024)) + ' KB';
  $('lmRows').textContent = s.rows + ' 条（置顶 ' + s.pinned + ' · 有向量 ' + s.with_vec + '）'
    + (s.model ? ' · 向量模型 ' + s.model : '')
    + (s.error ? ' · 编码异常：' + s.error : '');
  const items = s.items || [];
  $('lmList').innerHTML = items.length ? items.map(lmRow).join('')
    : '<div class="hint">还没有记忆。在副驾里说一句「记住 ……」就会出现在这里。</div>';
}
$('lmSearch').onclick = async () => {
  const q = ($('lmQ').value || '').trim();
  if (!q) { $('lmOut').textContent = '先写一句要检索的话'; return; }
  $('lmOut').textContent = '检索中…';
  await lmLoad(q);
  $('lmOut').textContent = '按「' + q.slice(0, 20) + '」检索';
};
$('lmBackfill').onclick = async () => {
  $('lmOut').textContent = '正在回填历史对话（要编码，慢一点）…';
  const r = await post('/api/long-memory/backfill', {limit: 400});
  if (!r || r.ok === false) { $('lmOut').textContent = '回填失败'; return; }
  $('lmOut').textContent = '回填完成：新增 ' + r.added + ' 条，跳过 ' + r.skipped + ' 条';
  lmLoad();
};
$('lmClear').onclick = async () => {
  const r = await post('/api/long-memory/clear', {keep_pinned: true});
  if (!r || r.ok === false) { $('lmOut').textContent = '清空失败'; return; }
  $('lmOut').textContent = '已清 ' + r.deleted + ' 条（置顶保留）';
  lmLoad();
};
lmLoad();

async function vLoad() {
  const v = await j('/api/wb/version');
  if (!v || v.ok === false) { $('vPill').textContent = '无响应'; return; }
  $('vShort').textContent = (v.round ? v.round + ' · ' : '') + (v.short || '—');
  $('vDate').textContent = (v.date || '').replace('T', ' ').slice(0, 16);
  $('vSubj').textContent = v.subject || '—';
  $('vDirty').textContent = v.dirty < 0 ? '查不到' : (v.dirty === 0 ? '无（干净）' : (v.dirty + ' 处'));
  $('vPill').textContent = v.dirty === 0 ? '干净' : '有改动';
  $('vPill').className = 'pill' + (v.dirty === 0 ? ' on' : '');
}
vLoad();

$('vCheck').onclick = async () => {
  $('vCheck').disabled = true;
  $('vMsg').textContent = '正在连 GitHub 查…（网络慢时会等一会儿）';
  const c = await j('/api/wb/check');
  $('vCheck').disabled = false;
  if (!c) { $('vMsg').textContent = '接口无响应（引擎可能在重启）'; return; }
  if (c.ok === false) {
    $('vMsg').textContent = '查不了：' + (c.detail || c.error || '未知原因')
      + (c.error === 'fetch_failed' ? '（当前网络连不上 github.com，离线时照常能用工作台）' : '');
    $('vApply').disabled = true;
    return;
  }
  if (!c.behind) {
    $('vMsg').textContent = '已是最新（本地 ' + (c.local || '').slice(0, 7) + '，远端 ' + (c.remote || '').slice(0, 7) + '）。';
    $('vNotes').textContent = '';
    $('vApply').disabled = true;
    return;
  }
  $('vMsg').textContent = '落后远端 ' + c.behind + ' 个提交'
    + (c.ahead ? ('，本地还多 ' + c.ahead + ' 个（不能快进）') : '')
    + (c.dirty ? ('；工作区有 ' + c.dirty + ' 处未提交改动，先处理再升级') : '。');
  $('vNotes').innerHTML = (c.updates || []).map(t => '· ' + esc(t)).join('<br>');
  $('vApply').disabled = !c.can_apply;
};

$('vApply').onclick = async () => {
  if (!confirm('要把工作台代码更新到远端最新吗？会用快进合并，工作区必须是干净的。')) return;
  $('vApply').disabled = true;
  $('vMsg').textContent = '正在升级…';
  const r = await post('/api/wb/upgrade', {confirm: true});
  if (!r) { $('vMsg').textContent = '接口无响应'; return; }
  if (!r.ok) {
    $('vMsg').textContent = '没升成：' + (r.detail || r.error || '未知原因');
    $('vApply').disabled = false;
    return;
  }
  toast('已更新到 ' + r.commit);
  $('vMsg').textContent = r.detail || '代码已更新，重启服务后生效。';
  vLoad();
};

/* ================= R248：设置页补齐（邮件账号管理 / 邮箱驱动 / 落点） ================= */
let PROVIDERS = {};

function mailStatusText(a) {
  if (a.last_error) {
    return a.last_error.indexOf('POP3') >= 0 && a.recv_via === 'pop3'
      ? '<span class="pill" title="IMAP 被拒，改用 POP3 收信">走 POP3</span>'
      : '<span class="pill bad" title="' + esc(a.last_error || '') + '">连接异常</span>';
  }
  return '<span class="pill on">正常</span>';
}

async function mailLoad() {
  const mc = await j('/api/mail/config');
  if (!mc) { $('mailList').innerHTML = '<div class="hint">接口无响应</div>'; return; }
  PROVIDERS = mc.providers || {};
  const sel = $('maProv');
  if (sel && !sel.options.length) {
    sel.innerHTML = Object.entries(PROVIDERS).map(([k, v]) =>
      '<option value="' + k + '">' + esc(v.name || k) + '</option>').join('');
    sel.onchange = () => {
      const p = PROVIDERS[sel.value] || {};
      $('maHint').textContent = p.hint || '';
    };
  }
  if (sel && PROVIDERS[sel.value]) $('maHint').textContent = PROVIDERS[sel.value].hint || '';

  const accs = mc.accounts || [];
  $('mailPill').textContent = accs.length ? (accs.length + ' 个账号') : '还没配';
  $('mailPill').className = 'pill' + (accs.length ? ' on' : ' warn');
  if (!accs.length) {
    $('mailList').innerHTML = '<div class="hint">还没有邮箱账号。下面展开「添加一个邮箱账号」'
      + '填邮箱 + 授权码即可；配好后「邮件」「邮箱对话」两个页就都能用。</div>';
    return;
  }
  $('mailList').innerHTML = accs.map(a => `
    <div class="kv" data-acct="${a.id}" style="align-items:flex-start">
      <b style="min-width:0;overflow:hidden;text-overflow:ellipsis">
        ${esc(a.label || a.email)}<br>
        <span style="font-weight:400;color:var(--ink-3);font-size:11px">${esc(a.email)}</span></b>
      <span style="text-align:right;line-height:1.9">
        ${a.secret_set ? mailStatusText(a) : '<span class="pill warn">缺授权码</span>'}
        <span style="display:block;color:var(--ink-3);font-size:11px">
          ${a.last_sync_at ? '上次收信 ' + a.last_sync_at.replace('T', ' ').slice(0, 16) : '还没收过信'}</span>
        <span style="display:inline-flex;gap:5px;margin-top:3px">
          <button class="btn sm" data-a="test">检测</button>
          <button class="btn sm" data-a="sync">立即收信</button>
          <button class="btn sm" data-a="del">删除</button>
        </span>
      </span>
    </div>`).join('');

  $('mailList').querySelectorAll('[data-acct]').forEach(row => {
    const id = Number(row.dataset.acct);
    const hit = (k) => row.querySelector('[data-a="' + k + '"]');
    hit('test').onclick = async () => {
      toast('正在连 IMAP / POP3 / SMTP…');
      const r = await post('/api/mail/accounts/' + id + '/test', {});
      if (!r) { toast('接口无响应'); return; }
      toast((r.ok ? '通了：' : '没通：') + 'IMAP ' + (r.imap || '—'));
      mailLoad();
    };
    hit('sync').onclick = async () => {
      toast('正在收信…');
      const r = await post('/api/mail/' + id + '/sync', {});
      if (!r) { toast('接口无响应'); return; }
      toast(r.ok ? ('收到 ' + (r.added || 0) + ' 封新信（共 ' + (r.total || 0) + ' 封）') : ('收信失败：' + (r.error || '')));
      mailLoad();
    };
    hit('del').onclick = async () => {
      if (!confirm('删除这个邮箱账号？已收的邮件会一起删掉，重新添加后从服务器再收一遍。')) return;
      const r = await fetch('/api/mail/accounts/' + id, {method: 'DELETE',
        headers: {Authorization: 'Bearer ' + token()}}).then(x => x.json()).catch(() => null);
      toast(r && r.ok ? '已删除' : '删除失败');
      mailLoad();
    };
  });
}

$('maAdd').onclick = async () => {
  const email = ($('maEmail').value || '').trim();
  const secret = ($('maSecret').value || '').trim();
  if (!email || !secret) { $('maOut').textContent = '邮箱地址和授权码都要填'; return; }
  $('maAdd').disabled = true;
  $('maOut').textContent = '正在添加并测试（会连一次服务器，等 5–20 s）…';
  const r = await post('/api/mail/accounts', {provider: $('maProv').value, email,
    label: ($('maLabel').value || '').trim(), username: email, secret});
  $('maAdd').disabled = false;
  if (!r) { $('maOut').textContent = '接口无响应'; return; }
  if (r.ok === false) { $('maOut').textContent = '没加成：' + (r.error || ''); return; }
  const t = r.test || {};
  $('maOut').textContent = t.ok ? '已添加，连接正常' : ('已添加，但连接没通：IMAP ' + (t.imap || '—'));
  $('maSecret').value = '';
  mailLoad();
};

/* ---------------- 邮箱驱动对话 ---------------- */
let DVG = {};
const DV_MODE = {tag: '只看主题标记', whitelist: '只回白名单', all: '全部来信'};

function dvPaint(c) {
  DVG = c;
  $('dvPill').textContent = c.enabled ? ('已开启 · ' + (DV_MODE[c.allow_mode] || c.allow_mode)) : '未开启';
  $('dvPill').className = 'pill' + (c.enabled ? ' on' : ' warn');
  $('dvOn').textContent = c.enabled ? '关闭自动回信' : '开启自动回信';
  document.querySelectorAll('#dvMode button').forEach(b => b.classList.toggle('on', b.dataset.m === c.allow_mode));
  $('dvTag').value = c.subject_tag || '';
  $('dvAllow').value = (c.allow_list || []).join(', ');
  $('dvIv').value = c.interval_sec || 120;
  $('dvMax').value = c.max_turns || 6;
  $('dvSig').value = c.signature || '';
}

async function dvLoad() {
  const r = await j('/api/mail/driver');
  if (!r || r.ok === false) { $('dvPill').textContent = '无响应'; return; }
  dvPaint(r.cfg || {});
}
document.querySelectorAll('#dvMode button').forEach(b => {
  b.onclick = () => { DVG.allow_mode = b.dataset.m; dvPaint(DVG); };
});
$('dvOn').onclick = async () => {
  const r = await post('/api/mail/driver', {enabled: !DVG.enabled});
  if (!r || r.ok === false) { toast('接口无响应'); return; }
  dvPaint(r.cfg || {});
  toast((r.cfg && r.cfg.enabled) ? '自动回信已开启' : '自动回信已关闭');
};
$('dvSave').onclick = async () => {
  const body = {allow_mode: DVG.allow_mode, subject_tag: ($('dvTag').value || '').trim() || '[WB]',
    allow_list: $('dvAllow').value || [], interval_sec: Number($('dvIv').value) || 120,
    max_turns: Number($('dvMax').value) || 6, signature: $('dvSig').value || ''};
  const r = await post('/api/mail/driver', body);
  if (!r || r.ok === false) { $('dvOut').textContent = '保存失败'; return; }
  dvPaint(r.cfg || {});
  $('dvOut').textContent = '已保存（后台每 ' + ((r.cfg || {}).interval_sec || 120) + ' 秒检查一次新信）';
};
$('dvRun').onclick = async () => {
  $('dvRun').disabled = true;
  $('dvOut').textContent = '正在跑一轮：归集 → 判断 → AI 回信…';
  const r = await post('/api/mail/conv/run?limit=5', {});
  $('dvRun').disabled = false;
  if (!r) { $('dvOut').textContent = '接口无响应'; return; }
  if (!r.cfg_enabled) { $('dvOut').textContent = r.note || '自动回信未开启'; return; }
  const ok = (r.replied || []).filter(x => x.ok).length;
  const bad = (r.replied || []).filter(x => !x.ok);
  $('dvOut').textContent = '本轮 AI 回信 ' + ok + ' 封'
    + (bad.length ? ('，失败 ' + bad.length + ' 封：' + (bad[0].error || '')) : '')
    + (r.skipped && r.skipped.length ? ('；跳过 ' + r.skipped.length + ' 条（' + (r.skipped[0].why || '') + '）') : '');
};

/* ---------------- 落点偏好 ---------------- */
async function landingLoad() {
  const p = await j('/api/ui/prefs');
  if (p && p.landing) $('landing').value = p.landing;
}
$('landing').onchange = async () => {
  const r = await post('/api/ui/prefs', {landing: $('landing').value});
  toast(r && r.ok ? '已保存，下次进工作台就落这一页' : '保存失败');
};

/* ---------------- 本机信任（免登录） ---------------- */
/* 这个开关以前只认环境变量 WB_LOCAL_TRUST，改一次要重启进程；现在落 settings 表，
   点一下立即生效。卡片里必须写清"只影响回环地址"，不然容易被当成"给外人开门"。 */
let LT_ON = null;
async function ltLoad() {
  const r = await j('/api/local-trust');
  if (!r || !r.ok) { $('ltPill').textContent = '读取失败'; return; }
  LT_ON = !!r.enabled;
  $('ltPill').textContent = LT_ON ? '已开' : '已关';
  $('ltPill').classList.toggle('on', LT_ON);
  const src = r.source === 'setting' ? '设置页保存的值' :
    (r.source === 'env' ? '环境变量 WB_LOCAL_TRUST' : '默认值（开）');
  $('ltHint').textContent = '生效来源：' + src + '。' + (r.scope || '');
}
$('ltToggle').onclick = async () => {
  if (LT_ON === null) return;
  const next = !LT_ON;
  const r = await post('/api/local-trust', {enabled: next});
  if (r && r.ok) { toast(next ? '已开：本机打开工作台不用登录' : '已关：本机也要先登录'); ltLoad(); }
  else toast('保存失败：' + ((r && r.error) || ''));
};

mailLoad();
dvLoad();
landingLoad();
ltLoad();
