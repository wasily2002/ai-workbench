/* 邮件工作台（R240）：在 R176「IMAP 收信 / SMTP 发信」之上补客户端那一半 ——
 * 文件夹体系（系统视图 + 自定义夹）、会话折叠、批量已读/星标/移动/删除、
 * 草稿（自动保存）、回复/全部回复/转发、规则过滤器、全文搜索、导入导出。 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) =>
    ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const token = () => localStorage.getItem('wb_token') || '';
  let ME = 0;

  async function jget(url) {
    const r = await fetch(url, {headers: {'Authorization': 'Bearer ' + token()}});
    return r.json();
  }
  async function jpost(url, body, method) {
    const r = await fetch(url, {
      method: method || 'POST',
      headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token()},
      body: JSON.stringify(body || {}),
    });
    return r.json();
  }

  let CFG = {accounts: [], contacts: [], providers: {}};
  let LIST = [];            // 当前列表（会话模式下每行是一个会话）
  let CUR = null;           // 当前打开的邮件 id
  let FOLDERS = [];         // 后端返回的文件夹 + 视图
  let FKEY = 'inbox';       // 当前文件夹 key
  let FQ = '';              // 搜索词
  let FILT = {unread: false, starred: false, has_att: false};
  let THREADS = true;
  const SEL = new Set();    // 批量选中的邮件 id
  let DRAFTID = 0;          // 当前写信对应的草稿 id（0 = 新写）
  let ATT_FILES = [];       // 附件（base64）
  let QUOTE = {in_reply_to: '', refs: ''};
  let DRAFT_TIMER = 0;
  let LAST_DRAFT = '';

  const SYS_ICON = {inbox: '▣', sent: '↗', drafts: '✎', trash: '✕', starred: '★', att: '⎘', all: '☰'};

  function toast(text, bad) {
    const t = $('toast');
    t.textContent = text;
    t.style.color = bad ? 'var(--bad)' : 'var(--ink)';
    t.classList.add('on');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => t.classList.remove('on'), 2200);
  }

  /* ---------------- 侧栏：账号 + 文件夹 ---------------- */
  function folderName(key) {
    const f = FOLDERS.find((x) => x.key === key);
    return f ? f.name : (key === 'inbox' ? '收件箱' : key);
  }

  function renderSide() {
    const accs = CFG.accounts;
    let h = '';
    if (!accs.length) {
      h += `<div class="acc"><div class="em">还没有邮箱账号</div>
        <div class="ms">点右上「邮箱账号」添加。QQ/163 要填<b>授权码</b>，不是登录密码。</div></div>`;
    } else {
      h += '<div class="lh" style="position:static;border-top:0">邮箱账号</div>';
      accs.forEach((a) => {
        const st = !a.secret_set ? '<span class="bad">未填授权码</span>'
          : a.last_error && a.recv_via !== 'pop3' ? '<span class="bad">连接失败</span>'
            : a.recv_via === 'pop3' ? '<span style="color:#f3c969">POP3 收信</span>'
              : (a.last_sync_at ? `<span class="ok">上次收信 ${fmtLocal(a.last_sync_at)}</span>`
                : '<span class="ms">还没收过信</span>');
        h += `<div class="acc"><div class="em">${esc(a.label || a.email)}</div>
          <div class="ms">${esc(a.email)}</div><div class="ms">${st}</div></div>`;
      });
    }
    const badge = (f) => (f.unread ? `<b class="hot">${f.unread}</b>`
      : (f.total ? `<b>${f.total}</b>` : ''));
    const sys = FOLDERS.filter((f) => f.kind === 'system');
    const views = FOLDERS.filter((f) => f.kind === 'view');
    const custom = FOLDERS.filter((f) => f.kind === 'custom');
    h += '<div class="lh" style="position:static">文件夹</div>';
    sys.forEach((f) => {
      h += `<div class="fold ${f.key === FKEY ? 'on' : ''}" data-f="${esc(f.key)}">
        <span class="ico">${SYS_ICON[f.key] || '▣'}</span>${esc(f.name)}${badge(f)}</div>`;
    });
    h += '<div class="lh" style="position:static">视图</div>';
    views.forEach((f) => {
      h += `<div class="fold ${f.key === FKEY ? 'on' : ''}" data-f="${esc(f.key)}">
        <span class="ico">${SYS_ICON[f.key] || '▣'}</span>${esc(f.name)}${badge(f)}</div>`;
    });
    custom.forEach((f) => {
      h += `<div class="fold ${f.key === FKEY ? 'on' : ''}" data-f="${esc(f.key)}"
        title="${esc(f.name)}">
        <span class="ico">▤</span>${esc(f.name)}${badge(f)}
        <span class="more" data-foldel="${f.id}" title="删除文件夹（信退回收件箱）">✕</span></div>`;
    });
    h += `<div class="fold" style="gap:6px;padding:6px 8px">
        <input id="newFoldName" placeholder="新文件夹名" style="padding:4px 7px;font-size:11.5px">
        <button class="btn sm" id="newFoldAdd">建</button></div>`;
    $('side').innerHTML = h;

    $('side').querySelectorAll('.fold[data-f]').forEach((el) => el.onclick = (e) => {
      if (e.target.dataset.foldel) return;
      FKEY = el.dataset.f;
      SEL.clear();
      CUR = null;
      renderSide();
      loadBox();
    });
    $('side').querySelectorAll('[data-foldel]').forEach((el) => el.onclick = async (e) => {
      e.stopPropagation();
      const r = await fetch('/api/mail/folders/' + el.dataset.foldel, {method: 'DELETE'}).then((x) => x.json());
      if (r.ok) { toast(`文件夹已删，${r.moved_back} 封信退回收件箱`); if (FKEY.startsWith('f:')) FKEY = 'inbox'; await loadFolders(); await loadBox(); }
    });
    $('newFoldAdd').onclick = async () => {
      const name = ($('newFoldName').value || '').trim();
      if (!name) { toast('先填文件夹名', true); return; }
      const r = await jpost('/api/mail/folders', {name});
      if (r.ok) { toast('已新建「' + r.name + '」'); await loadFolders(); }
      else toast(r.error || '建失败', true);
    };
    $('newFoldName').onkeydown = (e) => { if (e.key === 'Enter') $('newFoldAdd').click(); };
  }

  function renderMoveOptions() {
    const opts = FOLDERS.filter((f) => f.kind !== 'view')
      .map((f) => `<option value="${esc(f.key)}">${esc(f.name)}</option>`).join('');
    if ($('moveSel')) $('moveSel').innerHTML = `<option value="">移到…</option>` + opts;
    if ($('rMove')) $('rMove').innerHTML = opts;
    if ($('rMove') && !$('rMove').value) $('rMove').value = 'inbox';
  }

  /* ---------------- 列表 ---------------- */
  function fmtTime(s) {
    if (!s) return '';
    const d = new Date(s);
    if (isNaN(d)) return s.slice(0, 16);
    const now = new Date();
    const same = d.toDateString() === now.toDateString();
    const p = (n) => String(n).padStart(2, '0');
    return same ? `${p(d.getHours())}:${p(d.getMinutes())}`
      : `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function renderBatch() {
    const bar = $('batchBar');
    if (!bar) return;
    bar.classList.toggle('on', SEL.size > 0);
    $('ckN').textContent = '已选 ' + SEL.size;
    $('ckAll').checked = !!LIST.length && LIST.every((m) => SEL.has(m.id));
  }

  function renderList(items) {
    if (!items.length) {
      $('list').innerHTML = `<div class="empty">${CFG.accounts.length
        ? (FQ ? '没有匹配的邮件。' : '这个文件夹是空的。')
        : '先添加邮箱账号，再点「收信」；也可以「导入 .eml」把本地邮件放进来。'}</div>`;
      renderBatch();
      return;
    }
    $('list').innerHTML = items.map((m) => `
      <div class="row ${m.seen ? '' : 'unread'} ${CUR === m.id ? 'on' : ''}" data-id="${m.id}">
        <input class="ck" type="checkbox" data-ck="${m.id}" ${SEL.has(m.id) ? 'checked' : ''}>
        <div>
          <div class="r1">${m.seen ? '' : '<span class="dot"></span>'}
            <span class="frm">${esc(FKEY === 'drafts' ? '草稿' :
              (m.from_name || m.from_addr || '(未知发件人)'))}</span>
            ${m.count > 1 ? `<span class="cnt">${m.count}</span>` : ''}
            <span class="star ${m.starred ? 'on' : ''}" data-star="${m.id}">${m.starred ? '★' : '☆'}</span>
            <span class="tm">${fmtTime(m.sent_at)}</span></div>
          <div class="sb">${esc(m.subject || '(无主题)')}</div>
          <div class="sn">${esc((m.snippet || '').slice(0, 96))}${m.has_att ? ' ⎘' : ''}</div>
        </div>
      </div>`).join('');
    $('list').querySelectorAll('.row').forEach((el) => el.onclick = (e) => {
      if (e.target.dataset.ck || e.target.dataset.star) return;
      const id = +el.dataset.id;
      if (FKEY === 'drafts') { openDraft(id); return; }
      openMsg(id);
    });
    $('list').querySelectorAll('[data-ck]').forEach((el) => el.onclick = (e) => {
      e.stopPropagation();
      const id = +el.dataset.ck;
      if (el.checked) SEL.add(id); else SEL.delete(id);
      renderBatch();
    });
    $('list').querySelectorAll('[data-star]').forEach((el) => el.onclick = async (e) => {
      e.stopPropagation();
      const id = +el.dataset.star;
      const on = !el.classList.contains('on');
      await jpost(`/api/mail/msg/${id}/flags`, {starred: on}, 'PATCH');
      const row = LIST.find((x) => x.id === id);
      if (row) row.starred = on ? 1 : 0;
      el.classList.toggle('on', on);
      el.textContent = on ? '★' : '☆';
      loadFolders();
    });
    renderBatch();
  }

  async function loadFolders() {
    const d = await jget('/api/mail/folders');
    FOLDERS = d.items || [];
    renderSide();
    renderMoveOptions();
  }

  async function loadBox() {
    $('list').innerHTML = '<div class="empty">读取中…</div>';
    const p = new URLSearchParams({folder: FKEY, q: FQ, threads: THREADS ? 1 : 0, limit: 200});
    if (FILT.unread) p.set('unread', 1);
    if (FILT.starred) p.set('starred', 1);
    if (FILT.has_att) p.set('has_att', 1);
    const d = await jget('/api/mail/box?' + p.toString());
    LIST = d.items || [];
    $('boxTitle').textContent = folderName(FKEY) + (FQ ? ` · 搜索「${FQ}」` : '');
    renderList(LIST);
  }
  const loadList = loadBox;
  function loadSent() { FKEY = 'sent'; renderSide(); return loadBox(); }

  /* ---------------- 正文 ---------------- */
  function fmtLocal(s) {
    if (!s) return '';
    const d = new Date(s);
    if (isNaN(d)) return String(s).replace('T', ' ').slice(5, 16);
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function fmtSize(n) {
    if (n == null) return '';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(2) + ' MB';
  }

  function attRow(a) {
    return `<div class="att" data-att="${a.id}">
      <span class="an">${esc(a.filename)}</span>
      <span class="as">${fmtSize(a.size)}${a.is_inline ? ' · 内嵌' : ''}</span>
      <a class="btn" href="/api/mail/att/${a.id}" download="${esc(a.filename)}">下载</a></div>`;
  }

  async function openMsg(id, showImgs) {
    CUR = id;
    $('read').innerHTML = '<div class="empty">读取中…</div>';
    const m = await jget('/api/mail/msg/' + id + (showImgs ? '?imgs=1' : ''));
    if (!m.ok) { $('read').innerHTML = '<div class="empty">这封信读不到：' + esc(m.error) + '</div>'; return; }

    const hasHtml = !!(m.body_html_safe || '').trim();
    const atts = m.atts || [];
    const needFetch = m.has_att && !atts.length;
    const moveOpts = FOLDERS.filter((f) => f.kind !== 'view')
      .map((f) => `<option value="${esc(f.key)}">${esc(f.name)}</option>`).join('');

    // 会话条：同一 thread 里还有别的信时，先把整串列出来（点哪封读哪封）
    let strip = '';
    if (m.thread_id) {
      try {
        const t = await jget('/api/mail/thread/' + encodeURIComponent(m.thread_id));
        const items = t.items || [];
        if (items.length > 1) {
          strip = `<div class="threads"><div class="thd">本会话 ${items.length} 封</div>
            ${items.map((x) => `<div class="trow ${x.id === id ? 'on' : ''}" data-t="${x.id}">
              <span class="tm">${fmtTime(x.sent_at)}</span>
              <span class="tt">${esc(x.subject || '(无主题)')}</span>
              <span class="tf">${esc(x.from_name || x.from_addr || '')}</span></div>`).join('')}
          </div>`;
        }
      } catch (e) {}
    }

    $('read').innerHTML = `${strip}
      <h3>${esc(m.subject || '(无主题)')}</h3>
      <div class="meta">发件人：${esc(m.from_name ? m.from_name + ' <' + m.from_addr + '>' : m.from_addr)}<br>
        收件人：${esc(m.to_addrs || '')}<br>
        时间：${esc((m.sent_at || '').replace('T', ' ').slice(0, 19))}</div>
      <div class="acts">
        <button class="btn sm" id="rReply">回复</button>
        <button class="btn sm ghost" id="rReplyAll">全部回复</button>
        <button class="btn sm ghost" id="rForward">转发</button>
        <button class="btn sm ghost" id="rStar">${m.starred ? '取消星标' : '加星标'}</button>
        <select id="rMoveSel" style="width:auto;padding:4px 8px;font-size:11.5px;border-radius:8px">
          <option value="">移到…</option>${moveOpts}</select>
        <button class="btn sm ghost" id="rTrash">删除</button>
        <a class="btn sm ghost" href="/api/mail/msg/${id}/eml" download="mail-${id}.eml"
           style="text-decoration:none">导出 .eml</a>
        ${hasHtml ? `<button class="btn sm ghost" id="rImg">${showImgs ? '不显示图片' : '显示图片'}</button>
                     <button class="btn sm ghost" id="rPlain">纯文本</button>` : ''}
        ${needFetch ? '<button class="btn sm ghost" id="rRefetch">补拉附件</button>' : ''}
      </div>
      <div id="atts">${atts.length
        ? `<div class="atthd">附件 ${atts.length} 个</div>` + atts.map(attRow).join('')
        : ''}</div>
      ${hasHtml
        ? `<iframe class="hdoc" id="rFrame" sandbox="allow-same-origin allow-popups"
             referrerpolicy="no-referrer"></iframe>
           <div class="bd" id="rText" style="display:none">${esc(m.body_text || '(没有正文)')}</div>`
        : `<div class="bd">${esc(m.body_text || '(没有正文)')}</div>`}
      <div class="msg" id="rMsg"></div>`;

    if (hasHtml) {
      const f = $('rFrame');
      const fitFrame = () => {
        try {
          const b = f.contentDocument && f.contentDocument.body;
          if (!b) return;
          const hh = Math.max(b.scrollHeight, b.offsetHeight);
          if (hh > 40) f.style.height = Math.max(200, Math.min(1600, hh + 10)) + 'px';
        } catch (e) {}
      };
      f.onload = fitFrame;
      f.srcdoc = m.body_html_safe;
      let n = 0;
      const tk = setInterval(() => { fitFrame(); if (++n > 24) clearInterval(tk); }, 220);
      if ($('rImg')) $('rImg').onclick = () => openMsg(id, !showImgs);
      let plain = false;
      if ($('rPlain')) $('rPlain').onclick = () => {
        plain = !plain;
        $('rText').style.display = plain ? 'block' : 'none';
        f.style.display = plain ? 'none' : 'block';
        $('rPlain').textContent = plain ? '显示 HTML' : '纯文本';
      };
    }

    $('read').querySelectorAll('[data-t]').forEach((el) => el.onclick =
      () => openMsg(+el.dataset.t, showImgs));

    const quoteInto = async (mode) => {
      const q = await jget(`/api/mail/msg/${id}/quote?mode=${mode}`);
      if (!q.ok) { toast(q.error || '取引用失败', true); return; }
      openCompose({to: q.to, subject: q.subject, cc: q.cc, body: q.quote,
        in_reply_to: q.in_reply_to, refs: q.refs});
    };
    $('rReply').onclick = () => quoteInto('reply');
    $('rReplyAll').onclick = () => quoteInto('reply_all');
    $('rForward').onclick = () => quoteInto('forward');
    $('rStar').onclick = async () => {
      const on = $('rStar').textContent === '加星标';
      await jpost(`/api/mail/msg/${id}/flags`, {starred: on}, 'PATCH');
      openMsg(id, showImgs);
      loadFolders();
    };
    $('rMoveSel').onchange = async (e) => {
      const key = e.target.value;
      if (!key) return;
      const r = await jpost(`/api/mail/msg/${id}/move`, {folder_key: key});
      if (r.ok) { toast('已移到「' + folderName(key) + '」'); await loadFolders(); await loadBox(); }
      else toast(r.error || '移动失败', true);
    };
    $('rTrash').onclick = async () => {
      await jpost(`/api/mail/msg/${id}/trash`, {});
      toast('已放入垃圾箱');
      await loadFolders(); await loadBox();
      $('read').innerHTML = '<div class="empty">已放入垃圾箱。到「垃圾箱」里可以再彻底删除。</div>';
    };
    if ($('rRefetch')) $('rRefetch').onclick = async () => {
      $('rMsg').className = 'msg'; $('rMsg').textContent = '正在从邮箱重新拉这封…';
      const r = await jpost('/api/mail/msg/' + id + '/refetch', {});
      if (r.ok) openMsg(id, showImgs);
      else { $('rMsg').className = 'msg bad'; $('rMsg').textContent = '补拉失败：' + r.error; }
    };
    LIST = LIST.map((x) => x.id === id ? {...x, seen: 1} : x);
    renderList(LIST);
  }

  /* ---------------- 写信（含草稿） ---------------- */
  function renderAtts() {
    $('cAttList').innerHTML = ATT_FILES.map((a, i) => `${esc(a.name)} (${fmtSize(a.size)})
      <span style="cursor:pointer;color:var(--bad)" data-attrm="${i}">×</span>`).join(' · ');
    $('cAttList').querySelectorAll('[data-attrm]').forEach((el) => el.onclick = () => {
      ATT_FILES.splice(+el.dataset.attrm, 1);
      renderAtts();
      scheduleDraft();
    });
  }

  function composeState() {
    const to = ($('cTo').value || '').trim();
    return {
      to, cc: ($('cCc').value || '').trim(), bcc: ($('cBcc').value || '').trim(),
      subject: $('cSub').value, body: $('cBody').value,
      account_id: +$('cAcc').value || 0, atts: ATT_FILES,
      in_reply_to: QUOTE.in_reply_to, refs: QUOTE.refs,
    };
  }

  function openCompose(opt) {
    opt = opt || {};
    DRAFTID = opt.draft_id || 0;
    ATT_FILES = (opt.atts || []).slice();
    QUOTE = {in_reply_to: opt.in_reply_to || '', refs: opt.refs || ''};
    $('cTitle').textContent = opt.title || (opt.draft_id ? '编辑草稿' : '写邮件');
    $('cTo').value = opt.to || '';
    $('cCc').value = opt.cc || '';
    $('cBcc').value = opt.bcc || '';
    $('cSub').value = opt.subject || '';
    $('cBody').value = opt.body || '';
    if (opt.account_id) $('cAcc').value = String(opt.account_id);
    renderAtts();
    $('cMsg').textContent = '';
    $('cDraftHint').textContent = DRAFTID ? `草稿 #${DRAFTID}` : '未保存的草稿会自动存到「草稿」';
    LAST_DRAFT = '';
    $('mCompose').classList.add('on');
    $('cBody').focus();
  }

  function composeTo(to, sub) {
    openCompose({to: to || '', subject: sub || ''});
  }

  async function openDraft(id) {
    const d = await jget('/api/mail/drafts/' + id);
    if (!d.ok) { toast('草稿读不到', true); return; }
    const dr = d.draft || {};
    openCompose({draft_id: id, to: dr.to || '', cc: dr.cc || '', bcc: dr.bcc || '',
      subject: dr.subject || '', body: dr.body || '', atts: dr.atts || [],
      in_reply_to: dr.in_reply_to || '', refs: dr.refs || '', title: '编辑草稿',
      account_id: d.draft_account_id || 0});
  }

  async function saveDraft(silent) {
    const st = composeState();
    if (!st.to && !st.subject && !st.body) return 0;
    const r = await jpost('/api/mail/drafts', {id: DRAFTID || undefined, ...st});
    if (r.ok) {
      DRAFTID = r.id;
      if (!silent) toast('已存到草稿');
      $('cDraftHint').textContent = `草稿 #${DRAFTID}`;
      loadFolders();
    } else if (!silent) toast(r.error || '存草稿失败', true);
    return r.ok ? r.id : 0;
  }

  function scheduleDraft() {
    clearTimeout(DRAFT_TIMER);
    DRAFT_TIMER = setTimeout(() => {
      const sig = JSON.stringify(composeState());
      if (sig === LAST_DRAFT) return;
      LAST_DRAFT = sig;
      saveDraft(true);
    }, 5000);
  }

  function accOptions() {
    $('cAcc').innerHTML = CFG.accounts.map((a) =>
      `<option value="${a.id}">${esc(a.email)}</option>`).join('')
      || '<option value="">（没有账号）</option>';
  }

  async function sendMail() {
    const st = composeState();
    if (!st.to) { $('cMsg').className = 'msg bad'; $('cMsg').textContent = '收件人不能为空'; return; }
    const b = $('cSend');
    b.disabled = true; b.textContent = '发送中…';
    const payload = {...st};
    if (DRAFTID) payload.draft_id = DRAFTID;
    const r = await jpost('/api/mail/send_rich', payload);
    b.disabled = false; b.textContent = '发送';
    $('cMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('cMsg').textContent = r.ok
      ? `已发出（SMTP 回执：${r.smtp_message_id || 'ok'}）${r.atts ? ' · 附件 ' + r.atts + ' 个' : ''}`
      : '发送失败：' + r.error;
    if (r.ok) {
      DRAFTID = 0;
      clearTimeout(DRAFT_TIMER);
      await loadFolders();
      if (FKEY === 'sent') loadBox();
      setTimeout(() => $('mCompose').classList.remove('on'), 1100);
    }
  }

  /* ---------------- 规则 ---------------- */
  async function renderRules() {
    const d = await jget('/api/mail/rules');
    const items = d.items || [];
    if (!items.length) {
      $('ruleList').innerHTML = '<div class="hint">还没有规则。下面填条件与动作，保存后新信进库就会自动套用。</div>';
    } else {
      const foldName = (k) => folderName(k);
      $('ruleList').innerHTML = items.map((r) => {
        const c = [];
        if (r.cond.from_contains) c.push('发件人含 ' + r.cond.from_contains);
        if (r.cond.subject_contains) c.push('主题含 ' + r.cond.subject_contains);
        if (r.cond.body_contains) c.push('正文含 ' + r.cond.body_contains);
        if (r.cond.has_att) c.push('只对带附件');
        const a = [];
        if (r.act.move_to) a.push('移到 ' + foldName(r.act.move_to));
        if (r.act.star) a.push('加星标');
        if (r.act.seen) a.push('标已读');
        if (r.act.trash) a.push('丢垃圾箱');
        return `<div class="rule">
          <div class="rn">${esc(r.name)} ${r.enabled ? '' : '<span class="tag">已停用</span>'}
            <span style="flex:1"></span>
            <span class="hint">命中 ${r.hits || 0} 次</span></div>
          <div class="rc">条件：${esc(c.join('，') || '—')}<br>动作：${esc(a.join('、') || '—')}</div>
          <div class="ra">
            <button class="btn sm ghost" data-rdry="${r.id}">看命中</button>
            <button class="btn sm ghost" data-rrun="${r.id}">执行</button>
            <button class="btn sm ghost" data-rdel="${r.id}">删除</button>
          </div></div>`;
      }).join('');
      $('ruleList').querySelectorAll('[data-rdry]').forEach((b) => b.onclick = async () => {
        const r = await jpost('/api/mail/rules/run', {id: +b.dataset.rdry, dry_run: true});
        $('rMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
        $('rMsg').textContent = `扫描 ${r.scanned} 封，命中 ${(r.hits || []).map((h) => h.matched).join(' / ')} 封（未改动任何邮件）`;
      });
      $('ruleList').querySelectorAll('[data-rrun]').forEach((b) => b.onclick = async () => {
        const r = await jpost('/api/mail/rules/run', {id: +b.dataset.rrun});
        $('rMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
        $('rMsg').textContent = `已执行：扫描 ${r.scanned} 封，命中 ${(r.hits || []).map((h) => h.matched).join(' / ')} 封`;
        await renderRules(); await loadFolders(); await loadBox();
      });
      $('ruleList').querySelectorAll('[data-rdel]').forEach((b) => b.onclick = async () => {
        await fetch('/api/mail/rules/' + b.dataset.rdel, {method: 'DELETE'});
        await renderRules();
      });
    }
    renderMoveOptions();
  }

  async function saveRule() {
    const cond = {
      from_contains: ($('rFrom').value || '').trim(),
      subject_contains: ($('rSub').value || '').trim(),
      body_contains: ($('rBody').value || '').trim(),
    };
    if ($('rAtt').checked) cond.has_att = true;
    const act = {move_to: $('rMove').value};
    if ($('rStar').checked) act.star = true;
    if ($('rSeen').checked) act.seen = true;
    if ($('rTrash').checked) act.trash = true;
    const r = await jpost('/api/mail/rules', {name: $('rName').value.trim(), cond, act});
    $('rMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('rMsg').textContent = r.ok ? '规则已保存（新信进库时自动套用）' : '保存失败：' + (r.error || '') + (r.hint ? ' · ' + r.hint : '');
    if (r.ok) { $('rName').value = ''; await renderRules(); }
  }

  /* ---------------- 账号 ---------------- */
  const GUIDE = {
    '163': { name: '163 邮箱', url: 'https://mail.163.com',
      steps: ['登录 mail.163.com（网页版，不是手机 App）',
        '顶部「设置」→「POP3/SMTP/IMAP」',
        '勾选开启 IMAP/SMTP 服务，按提示完成手机短信验证',
        '点「新增授权密码」→ 验证后得到 16 位字母，只显示一次'],
      note: '填进「授权码」的是这 16 位，不是邮箱登录密码。' },
    '126': { name: '126 邮箱', url: 'https://mail.126.com',
      steps: ['登录 mail.126.com 网页版', '「设置」→「POP3/SMTP/IMAP」',
        '开启 IMAP/SMTP 服务（需短信验证）', '「新增授权密码」拿 16 位字母'],
      note: '126 与 163 同一套后台，路径一模一样。' },
    qq: { name: 'QQ 邮箱', url: 'https://mail.qq.com',
      steps: ['登录 mail.qq.com 网页版', '顶部「设置」→「账号与安全」→「安全设置」',
        '找到「IMAP/SMTP 服务」，点「开启」', '按提示发短信 / 扫码验证，得到 16 位授权码'],
      note: 'QQ 邮箱的授权码在「安全设置」里，不在「账户」里。' },
    gmail: { name: 'Gmail', url: 'https://myaccount.google.com/apppasswords',
      steps: ['先给 Google 账号开启两步验证', '打开「应用专用密码」页面',
        '应用选「邮件」，设备选「其他」，名字随便写', '生成 16 位密码（去掉空格填进来）'],
      note: 'Gmail 必须走应用专用密码，普通密码会被拒；本机需能访问 Google。' },
    outlook: { name: 'Outlook', url: 'https://account.live.com/proofs/AppPassword',
      steps: ['登录 Microsoft 账户 →「安全」', '开启两步验证',
        '在「应用密码」里新建一个', '把生成的密码填进授权码'],
      note: '若账号已强制新式验证，可能需要在 Azure 侧允许 IMAP/SMTP。' },
    aliyun: { name: '阿里企业邮箱', url: 'https://mail.aliyun.com',
      steps: ['登录企业邮箱网页版', '「设置」→「客户端设置」',
        '开启 IMAP/SMTP 服务', '生成客户端专用密码'],
      note: '企业邮箱可能由管理员统一关闭客户端，需找 IT 开。' },
    exmail: { name: '腾讯企业邮', url: 'https://exmail.qq.com',
      steps: ['登录 exmail.qq.com', '「设置」→「收发信设置」→ 开启 IMAP/SMTP',
        '「客户端专用密码」→ 新建', '复制生成的密码'],
      note: '管理员若关闭了「客户端协议」，需要先让管理员打开。' },
    custom: { name: '自定义服务器', url: '',
      steps: ['向邮箱服务商确认 IMAP / SMTP 主机名与端口（一般 993 与 465）',
        '确认是否需要授权码（多数国内邮箱都要）', '在上面几栏手填主机与端口',
        '端口 993/465 用 SSL，587 用 STARTTLS'],
      note: '自定义模式下用户名可能不是完整邮箱，按服务商说明填。' },
  };

  function guideHtml(prov) {
    const g = GUIDE[prov] || GUIDE.custom;
    const li = g.steps.map((t) => `<li>${esc(t)}</li>`).join('');
    const link = g.url
      ? `<div class="glinks">直达：<a href="${g.url}" target="_blank" rel="noreferrer">打开 ${esc(g.name)}</a></div>`
      : '';
    return `<div class="gt">在 ${esc(g.name)} 里怎么拿授权码</div>
      <ol class="gsteps">${li}</ol>${link}
      <div class="gnote">${esc(g.note)}</div>`;
  }

  function errHint(t) {
    const s = (t || '');
    if (/IMAP/i.test(s) && /POP3\s*OK/i.test(s)) {
      return 'IMAP 登录被拒，但 POP3 已通过 —— 收信会自动走 POP3，不受影响。163 的「POP3/SMTP」和「IMAP/SMTP」是两个独立开关，想用 IMAP 就去把后者也开启。';
    }
    const low = s.toLowerCase();
    if (low.includes('login error') || low.includes('authentication failed') || low.includes('auth')) {
      return '多半是授权码不对，或邮箱里还没开启 IMAP/SMTP 服务';
    }
    if (low.includes('timed out') || low.includes('timeout')) return '连不上服务器，检查网络或端口';
    if (low.includes('certificate')) return '证书校验失败，服务商已改主机名或端口';
    return '';
  }

  function renderAccList() {
    if (!CFG.accounts.length) {
      $('accList').innerHTML = '<div class="hint">还没添加。下面选一个服务商，按步骤拿授权码再填。</div>';
      return;
    }
    $('accList').innerHTML = CFG.accounts.map((a) => {
      const st = !a.secret_set ? '<span class="bad">未填授权码 · 现在收不了信</span>'
        : a.recv_via === 'pop3' ? '<span style="color:#f3c969">已通 · 走 POP3 收信</span>'
          : a.last_error ? '<span class="bad">连接失败</span>' : '<span class="ok">连接正常（IMAP）</span>';
      const eh = a.last_error ? errHint(a.last_error) : '';
      return `
      <div class="acc" data-card="${a.id}" style="border:1px solid var(--line);border-radius:10px;margin-bottom:8px">
        <div class="em">${esc(a.email)} · ${esc(a.label || '')} ${st}</div>
        <div class="ms">IMAP ${esc(a.imap_host)}:${a.imap_port} / SMTP ${esc(a.smtp_host)}:${a.smtp_port} (${esc(a.smtp_mode)})</div>
        ${a.last_error ? `<div class="ms"><span class="bad">${esc(a.last_error.slice(0, 200))}</span></div>
          ${eh ? `<div class="ms">${esc(eh)}</div>` : ''}` : ''}
        <div style="margin-top:6px;display:flex;gap:8px">
          <button class="btn ${a.secret_set ? 'ghost' : 'main'}" data-sec="${a.id}">${a.secret_set ? '更换授权码' : '补填授权码'}</button>
          <button class="btn ghost" data-test="${a.id}">测试连接</button>
          <button class="btn ghost" data-del="${a.id}">删除</button>
        </div>
        <div data-secslot="${a.id}"></div>
      </div>`;
    }).join('');
    $('accList').querySelectorAll('[data-test]').forEach((b) => b.onclick = async () => {
      b.disabled = true; b.textContent = '测试中…';
      const r = await jpost('/api/mail/accounts/' + b.dataset.test + '/test', {});
      b.disabled = false; b.textContent = '测试连接';
      $('aMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
      $('aMsg').textContent = `IMAP：${r.imap}\nSMTP：${r.smtp}`;
      await boot(false);
    });
    $('accList').querySelectorAll('[data-sec]').forEach((b) => b.onclick = () => {
      const slot = $('accList').querySelector(`[data-secslot="${b.dataset.sec}"]`);
      if (slot.innerHTML) { slot.innerHTML = ''; return; }
      slot.innerHTML = `<div style="display:flex;gap:8px;margin-top:8px">
        <input type="password" data-sin="${b.dataset.sec}" placeholder="粘贴邮箱服务商给的授权码"
          style="flex:1;padding:6px 9px;font-size:12px;border-radius:8px;border:1px solid var(--line);background:#0a1322;color:var(--ink)">
        <button class="btn main" data-ssave="${b.dataset.sec}">保存并测试</button></div>
        <div class="ms">授权码不是登录密码：163/126 在「设置 → POP3/SMTP/IMAP」生成，QQ 在「设置 → 账号与安全 → 安全设置」生成。</div>`;
      slot.querySelector('[data-ssave]').onclick = async (ev) => {
        const id = ev.target.dataset.ssave;
        const inp = slot.querySelector(`[data-sin="${id}"]`);
        const v = (inp.value || '').trim();
        if (!v) { $('aMsg').className = 'msg bad'; $('aMsg').textContent = '授权码不能为空'; return; }
        ev.target.disabled = true; ev.target.textContent = '测试中…';
        const r = await jpost('/api/mail/accounts/' + id + '/secret', {secret: v});
        ev.target.disabled = false; ev.target.textContent = '保存并测试';
        if (!r.ok) { $('aMsg').className = 'msg bad'; $('aMsg').textContent = r.error; return; }
        $('aMsg').className = 'msg ' + (r.test.ok ? 'ok' : 'bad');
        $('aMsg').textContent = `IMAP：${r.test.imap}\nSMTP：${r.test.smtp}`;
        await boot(false);
        if (r.test.ok) await loadBox();
      };
    });
    $('accList').querySelectorAll('[data-del]').forEach((b) => b.onclick = async () => {
      if (!confirm('删除这个邮箱账号？本地已收的信也会一起删。')) return;
      await fetch('/api/mail/accounts/' + b.dataset.del, {method: 'DELETE'});
      await boot(false);
    });
  }

  function renderReadHome() {
    if (!CFG.accounts.length) return;  // 无账号时保留 HTML 里的三步引导
    const bad = CFG.accounts.filter((a) => !a.secret_set || (a.last_error && a.recv_via !== 'pop3'));
    if (bad.length) {
      const a = bad[0];
      $('read').innerHTML = `<div class="empty"><div class="guide">
        <div class="gt">账号还没连通，暂时收不到信</div>
        <ol class="gsteps">
          <li>${esc(a.email)} — ${a.secret_set ? '<b>已填授权码但登录被拒</b>' : '<b>还没有填授权码</b>'}</li>
          <li>点下面的链接补填 / 更换授权码，保存时会立刻测 IMAP 与 SMTP</li>
        </ol>
        <div class="glinks"><a href="javascript:;" id="jumpAcc2">打开邮箱账号，补填授权码</a></div>
        <div class="gnote">${esc(errHint(a.last_error) || '授权码在邮箱网页版里生成，不是登录密码。')}</div>
      </div></div>`;
    } else {
      $('read').innerHTML = '<div class="empty">左侧选一封信，正文与附件会显示在这里。<br>点上方「收信」从你的邮箱拉取最新邮件，「导入 .eml」可把本地邮件放进来。</div>';
    }
  }

  /* ---------------- 好友 ---------------- */
  async function renderFriends() {
    const f = await jget('/api/mail/friends?me=' + ME);
    $('frPending').innerHTML = (f.pending || []).length ? f.pending.map((r) => `
      <div class="acc" style="border:1px solid var(--line);border-radius:10px;margin-bottom:6px">
        <div class="em">${esc(r.display_name || r.username)} 想加你为好友</div>
        <div class="ms">${esc(r.email || '')} · ${esc((r.created_at || '').slice(0, 16))}</div>
        <div style="margin-top:6px;display:flex;gap:8px">
          <button class="btn main" data-acc="${r.id}">同意</button>
          <button class="btn ghost" data-dec="${r.id}">拒绝</button>
        </div>
      </div>`).join('') : '<div class="hint">没有待处理的好友请求。</div>';
    $('frPending').querySelectorAll('[data-acc],[data-dec]').forEach((b) => b.onclick = async () => {
      const accept = !!b.dataset.acc;
      const r = await jpost('/api/mail/friends/reply',
        {req_id: +(b.dataset.acc || b.dataset.dec), accept});
      if (r.ok) { await renderFriends(); await loadContacts(); }
    });
    await loadContacts();
  }

  async function loadContacts() {
    const d = await jget('/api/mail/contacts');
    const items = d.items || [];
    if (!items.length) { $('frList').innerHTML = '<div class="hint">还没有联系人。</div>'; return; }
    $('frList').innerHTML = items.map((c) => `
      <div class="acc" style="border-bottom:1px solid rgba(96,165,250,.10);display:flex;align-items:center;gap:8px">
        <div style="flex:1"><div class="em">${esc(c.name || c.email)}
          ${c.is_friend ? '<span class="tag f">好友</span>' : '<span class="tag">联系人</span>'}</div>
          <div class="ms">${esc(c.email)}</div></div>
        <button class="btn" data-w="${c.email}">写信</button>
        <button class="btn ghost" data-rm="${c.id}">删</button>
      </div>`).join('');
    $('frList').querySelectorAll('[data-w]').forEach((b) => b.onclick = () => {
      $('mFr').classList.remove('on'); composeTo(b.dataset.w, '');
    });
    $('frList').querySelectorAll('[data-rm]').forEach((b) => b.onclick = async () => {
      await fetch('/api/mail/contacts/' + b.dataset.rm, {method: 'DELETE'});
      loadContacts();
    });
  }

  /* ---------------- 启动 ---------------- */
  async function boot(renderAll) {
    if (renderAll === undefined) renderAll = true;
    CFG = await jget('/api/mail/config');
    try { await loadMe(); } catch (e) {}
    renderSide(); accOptions(); renderAccList();
    if (renderAll) {
      $('aProv').innerHTML = Object.entries(CFG.providers)
        .map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join('');
      $('aHint').textContent = CFG.providers[Object.keys(CFG.providers)[0]].hint;
      const synGuide = () => {
        const p = $('aProv').value;
        $('aHint').textContent = (CFG.providers[p] || {}).hint || '';
        $('aGuide').innerHTML = guideHtml(p);
      };
      $('aProv').onchange = synGuide;
      synGuide();
      renderReadHome();
    }
    await loadFolders();
    await loadBox();
  }

  async function loadMe() {
    const t = token();
    if (!t) { $('who').textContent = '未登录（邮件仍可用，同一台机器上的账号共享）'; return; }
    try {
      const r = await fetch('/api/auth/me', {headers: {'Authorization': 'Bearer ' + t}});
      const u = await r.json();
      ME = u.id || 0;
      $('who').textContent = u.display_name || u.username || '';
    } catch (e) {}
  }

  /* ---------------- 事件 ---------------- */
  $('compose').onclick = () => composeTo('', '');
  $('accBtn').onclick = () => { $('mAcc').classList.add('on'); renderAccList(); };
  $('frBtn').onclick = () => { $('mFr').classList.add('on'); renderFriends(); };
  $('ruleBtn').onclick = async () => { $('mRule').classList.add('on'); await renderRules(); };
  document.querySelectorAll('[data-close]').forEach((el) =>
    el.onclick = () => el.closest('.modal').classList.remove('on'));
  document.querySelectorAll('.modal').forEach((m) =>
    m.onclick = (e) => { if (e.target === m) m.classList.remove('on'); });

  // 列表筛选
  const bindChip = (id, key) => {
    $(id).onclick = () => {
      FILT[key] = !FILT[key];
      $(id).classList.toggle('on', FILT[key]);
      loadBox();
    };
  };
  bindChip('fUnread', 'unread');
  bindChip('fStar', 'starred');
  bindChip('fAtt', 'has_att');
  $('fThread').onclick = () => {
    THREADS = !THREADS;
    $('fThread').classList.toggle('on', THREADS);
    loadBox();
  };
  $('ckAll').onclick = () => {
    if ($('ckAll').checked) LIST.forEach((m) => SEL.add(m.id)); else SEL.clear();
    renderList(LIST);
  };
  document.querySelectorAll('[data-batch]').forEach((b) => b.onclick = async () => {
    const op = b.dataset.batch;
    if (!SEL.size) { toast('先在列表里勾一封信', true); return; }
    let value = null;
    if (op === 'move') { toast('用右边的下拉选目标文件夹', true); return; }
    const r = await jpost('/api/mail/msg/batch', {ids: [...SEL], op, value});
    if (r.ok) {
      const n = r.updated || r.moved || r.trashed || 0;
      toast(`已处理 ${n} 封`);
      SEL.clear();
      await loadFolders();
      await loadBox();
    } else toast(r.error || '失败', true);
  });
  $('moveSel').onchange = async (e) => {
    const key = e.target.value;
    e.target.value = '';
    if (!key || !SEL.size) { if (!SEL.size) toast('先勾选邮件', true); return; }
    const r = await jpost('/api/mail/msg/batch', {ids: [...SEL], op: 'move', value: key});
    if (r.ok) { toast(`已移动 ${r.moved} 封到「${folderName(key)}」`); SEL.clear(); await loadFolders(); await loadBox(); }
    else toast(r.error || '失败', true);
  };

  // 导入 .eml
  $('importBtn').onclick = () => $('importFile').click();
  $('importFile').onchange = async () => {
    const files = [...($('importFile').files || [])];
    if (!files.length) return;
    const fd = new FormData();
    let ok = 0, dup = 0, bad = 0;
    for (const f of files) {
      const single = new FormData();
      single.append('file', f, f.name);
      try {
        const r = await fetch('/api/mail/import', {method: 'POST', body: single}).then((x) => x.json());
        if (r.ok && r.duplicate) dup++; else if (r.ok) ok++; else bad++;
      } catch (e) { bad++; }
    }
    $('importFile').value = '';
    toast(`导入完成：新增 ${ok}，重复跳过 ${dup}${bad ? '，失败 ' + bad : ''}`, bad > 0);
    await loadFolders();
    await loadBox();
  };

  // 写信：附件、草稿、发送
  $('cAttBtn').onclick = () => $('cAtt').click();
  $('cAtt').onchange = async () => {
    for (const f of [...($('cAtt').files || [])]) {
      const b64 = await new Promise((res) => {
        const fr = new FileReader();
        fr.onload = () => res(String(fr.result).split(',')[1] || '');
        fr.readAsDataURL(f);
      });
      ATT_FILES.push({name: f.name, mime: f.type || 'application/octet-stream',
        size: f.size, b64});
    }
    $('cAtt').value = '';
    renderAtts();
    scheduleDraft();
  };
  ['cTo', 'cCc', 'cBcc', 'cSub', 'cBody'].forEach((id) => {
    $(id).oninput = scheduleDraft;
  });
  $('cDraft').onclick = () => saveDraft(false);
  $('cSend').onclick = sendMail;
  $('cBody').onkeydown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') sendMail();
  };

  $('sync').onclick = async () => {
    if (!CFG.accounts.length) { $('accBtn').click(); return; }
    const b = $('sync'); b.disabled = true; b.textContent = '收信中…';
    let okAll = true, msgs = [], pop3 = false, ruled = 0;
    for (const a of CFG.accounts) {
      const r = await jpost(`/api/mail/${a.id}/sync?limit=120`, {});
      if (r.ok) {
        msgs.push(`${a.email} 新增 ${r.added} 封${r.proto === 'pop3' ? '（POP3）' : ''}`);
        if (r.proto === 'pop3') pop3 = true;
        ruled += (r.rules && r.rules.hits || []).reduce((s, h) => s + (h.matched || 0), 0);
      } else { okAll = false; msgs.push(`${a.email}：${r.error}`); }
    }
    b.disabled = false; b.textContent = '收信';
    await boot(false);
    if (ruled) toast(`收信完成，规则归了 ${ruled} 封`);
    if (!okAll) alert(msgs.join('\n'));
    else if (pop3) toast(msgs.join('；') + ' · 已自动改用 POP3 收信', true);
  };

  $('q').oninput = () => {
    clearTimeout(window.__qt);
    window.__qt = setTimeout(() => { FQ = $('q').value.trim(); loadBox(); }, 260);
  };

  $('cTo').onkeydown = (e) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === ';') {
      e.preventDefault();
      const v = ($('cTo').value || '').trim().replace(/[,;]$/, '');
      if (v && v.indexOf('@') > 0) {
        const now = v.split(/[,;]/).map((x) => x.trim()).filter(Boolean);
        $('cTo').value = now.join(', ') + ', ';
        scheduleDraft();
      }
    }
  };

  $('aAdd').onclick = async () => {
    const b = $('aAdd'); b.disabled = true; b.textContent = '添加中…';
    const r = await jpost('/api/mail/accounts', {
      provider: $('aProv').value, email: $('aEmail').value.trim(),
      label: $('aLabel').value.trim(), secret: $('aSecret').value,
      username: $('aUser').value.trim(),
    });
    b.disabled = false; b.textContent = '添加并测试';
    $('aMsg').className = 'msg ' + (r.ok && r.test && r.test.ok ? 'ok' : 'bad');
    $('aMsg').textContent = r.ok
      ? `IMAP：${r.test.imap}\nSMTP：${r.test.smtp}`
      : '添加失败：' + r.error;
    if (r.ok) { $('aSecret').value = ''; await boot(false); }
  };

  $('fAdd').onclick = async () => {
    const r = await jpost('/api/mail/friends/request', {
      email: $('fEmail').value.trim(), me: ME,
    });
    $('fMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('fMsg').textContent = r.ok ? '已发送好友请求给 ' + r.to : r.error;
    if (r.saved_contact) { $('fName').value = ''; }
    await renderFriends();
  };

  $('rAdd').onclick = saveRule;
  $('rDry').onclick = async () => {
    const r = await jpost('/api/mail/rules/run', {dry_run: true});
    $('rMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('rMsg').textContent = `扫描 ${r.scanned} 封，命中 ${(r.hits || []).map((h) => h.matched).join(' / ')} 封（未改动任何邮件）`;
  };
  $('rRun').onclick = async () => {
    const r = await jpost('/api/mail/rules/run', {});
    $('rMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('rMsg').textContent = `已执行：扫描 ${r.scanned} 封，命中 ${(r.hits || []).map((h) => h.matched).join(' / ')} 封`;
    await renderRules(); await loadFolders(); await loadBox();
  };

  // 空态引导里的「邮箱账号」链接：统一跳到账号弹层
  document.addEventListener('click', (e) => {
    if (e.target && (e.target.id === 'jumpAcc' || e.target.id === 'jumpAcc2')) {
      e.preventDefault(); $('accBtn').click();
    }
  });

  boot();
  window.__mail = {get cfg() { return CFG; }, get list() { return LIST; },
    get folders() { return FOLDERS; }, get folder() { return FKEY; },
    boot, openMsg, loadList, loadBox, loadFolders};
})();
