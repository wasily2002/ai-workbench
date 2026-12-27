/* 邮件（R176）：真实 IMAP 收信 / SMTP 发信 + 联系人与好友。
 *
 * 和原来的「收件箱」不是一回事：那个是 captures（把网页链接存进工作台），
 * 里面本来就不该有信 —— 用户看着空是正常的。这里接的是他自己邮箱的 IMAP/SMTP。
 */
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
  async function jpost(url, body) {
    const r = await fetch(url, {
      method: 'POST', headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token()},
      body: JSON.stringify(body || {}),
    });
    return r.json();
  }

  let CFG = {accounts: [], contacts: [], providers: {}};
  let LIST = [];
  let CUR = null;          // 当前打开的邮件 id
  const recips = [];       // 写信时的收件人 chip

  /* ---------------- 侧栏：账号 + 文件夹 ---------------- */
  function renderSide() {
    const accs = CFG.accounts;
    let h = '';
    if (!accs.length) {
      h += `<div class="acc"><div class="em">还没有邮箱账号</div>
        <div class="ms">点右上「邮箱账号」添加。QQ/163 要填<b>授权码</b>，不是登录密码。</div></div>`;
    } else {
      h += '<div class="lh" style="position:static;border-top:0">邮箱账号</div>';
      accs.forEach((a) => {
        const st = a.last_error ? `<span class="bad">连接失败</span>`
          : (a.last_sync_at ? `<span class="ok">上次收信 ${a.last_sync_at.replace('T', ' ').slice(5, 16)}</span>`
            : '<span class="ms">还没收过信</span>');
        h += `<div class="acc"><div class="em">${esc(a.label || a.email)}</div>
          <div class="ms">${esc(a.email)}</div><div class="ms">${st}</div></div>`;
      });
    }
    h += `<div class="lh" style="position:static">文件夹</div>
      <div class="fold on" data-f="inbox">收件箱<b id="nUnread">0</b></div>
      <div class="fold" data-f="sent">已发送</div>`;
    $('side').innerHTML = h;
    $('side').querySelectorAll('.fold').forEach((el) => el.onclick = () => {
      $('side').querySelectorAll('.fold').forEach((x) => x.classList.toggle('on', x === el));
      if (el.dataset.f === 'sent') loadSent(); else loadList();
    });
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

  function renderList(items) {
    if (!items.length) {
      $('list').innerHTML = `<div class="empty">${CFG.accounts.length
        ? '还没有信。点上方「收信」从邮箱拉一次。'
        : '先添加邮箱账号，再点「收信」。'}</div>`;
      return;
    }
    $('list').innerHTML = items.map((m) => `
      <div class="row ${m.seen ? '' : 'unread'}" data-id="${m.id}">
        <div class="r1">${m.seen ? '' : '<span class="dot"></span>'}
          <span class="frm">${esc(m.from_name || m.from_addr || '(未知发件人)')}</span>
          <span class="tm">${fmtTime(m.sent_at)}</span></div>
        <div class="sb">${esc(m.subject || '(无主题)')}</div>
        <div class="sn">${esc((m.snippet || '').slice(0, 90))}</div>
      </div>`).join('');
    $('list').querySelectorAll('.row').forEach((el) => el.onclick = () => openMsg(+el.dataset.id));
  }

  async function loadList() {
    $('list').innerHTML = '<div class="empty">读取中…</div>';
    const q = encodeURIComponent($('q').value.trim());
    const d = await jget('/api/mail/list?q=' + q + '&limit=80');
    LIST = d.items || [];
    renderList(LIST);
    const n = $('nUnread'); if (n) n.textContent = d.unread || 0;
  }

  async function loadSent() {
    $('list').innerHTML = '<div class="empty">读取中…</div>';
    const d = await jget('/api/mail/list?folder=sent&limit=80');
    const items = d.items || [];
    if (!items.length) {
      $('list').innerHTML = '<div class="empty">从工作台发出去的信会在这里留一份。</div>';
      return;
    }
    renderList(items);
  }

  /* ---------------- 正文 ---------------- */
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

    $('read').innerHTML = `
      <h3>${esc(m.subject || '(无主题)')}</h3>
      <div class="meta">发件人：${esc(m.from_name ? m.from_name + ' <' + m.from_addr + '>' : m.from_addr)}<br>
        收件人：${esc(m.to_addrs || '')}<br>
        时间：${esc((m.sent_at || '').replace('T', ' ').slice(0, 19))}</div>
      <div class="acts">
        <button class="btn" id="rReply">回复</button>
        ${hasHtml ? `<button class="btn ghost" id="rImg">${showImgs ? '不显示图片' : '显示图片'}</button>
                     <button class="btn ghost" id="rPlain">纯文本</button>` : ''}
        ${needFetch ? '<button class="btn ghost" id="rRefetch">补拉附件</button>' : ''}
        <button class="btn ghost" id="rDel">删除本地副本</button>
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
          const h = Math.max(b.scrollHeight, b.offsetHeight);
          if (h > 40) f.style.height = Math.max(200, Math.min(1600, h + 10)) + 'px';
        } catch (e) {}
      };
      f.onload = fitFrame;
      f.srcdoc = m.body_html_safe;
      // srcdoc 的 load 有时早于 onload 绑定、图片也会晚到：轮询几秒兜住
      let n = 0;
      const tk = setInterval(() => { fitFrame(); if (++n > 24) clearInterval(tk); }, 220);
      $('rImg').onclick = () => openMsg(id, !showImgs);
      let plain = false;
      $('rPlain').onclick = () => {
        plain = !plain;
        $('rText').style.display = plain ? 'block' : 'none';
        f.style.display = plain ? 'none' : 'block';
        $('rPlain').textContent = plain ? '显示 HTML' : '纯文本';
      };
    }
    $('rReply').onclick = () => composeTo(m.from_addr, 'Re: ' + (m.subject || ''));
    if ($('rRefetch')) $('rRefetch').onclick = async () => {
      $('rMsg').className = 'msg'; $('rMsg').textContent = '正在从邮箱重新拉这封…';
      const r = await jpost('/api/mail/msg/' + id + '/refetch', {});
      if (r.ok) openMsg(id, showImgs);
      else { $('rMsg').className = 'msg bad'; $('rMsg').textContent = '补拉失败：' + r.error; }
    };
    $('rDel').onclick = async () => {
      await fetch('/api/mail/msg/' + id, {method: 'DELETE'});
      $('read').innerHTML = '<div class="empty">已删除本地副本（不影响你邮箱服务器上的信）。</div>';
      loadList();
    };
    LIST = LIST.map((x) => x.id === id ? {...x, seen: 1} : x);
    renderList(LIST);
  }

  /* ---------------- 写信 ---------------- */
  function renderChips() {
    $('cChips').innerHTML = recips.map((e, i) =>
      `<span class="chip">${esc(e)}<i data-i="${i}">×</i></span>`).join('');
    $('cChips').querySelectorAll('i').forEach((el) => el.onclick = () => {
      recips.splice(+el.dataset.i, 1); renderChips();
    });
  }

  function composeTo(to, sub) {
    recips.length = 0;
    if (to) recips.push(to);
    renderChips();
    $('cTo').value = '';
    $('cSub').value = sub || '';
    $('cBody').value = '';
    $('cMsg').textContent = '';
    $('mCompose').classList.add('on');
    $('cBody').focus();
  }

  function accOptions() {
    $('cAcc').innerHTML = CFG.accounts.map((a) =>
      `<option value="${a.id}">${esc(a.email)}</option>`).join('')
      || '<option value="">（没有账号）</option>';
  }

  /* ---------------- 账号 ---------------- */
  function renderAccList() {
    if (!CFG.accounts.length) { $('accList').innerHTML = '<div class="hint">还没添加。</div>'; return; }
    $('accList').innerHTML = CFG.accounts.map((a) => `
      <div class="acc" style="border:1px solid var(--line);border-radius:10px;margin-bottom:8px">
        <div class="em">${esc(a.email)} · ${esc(a.label || '')}</div>
        <div class="ms">IMAP ${esc(a.imap_host)}:${a.imap_port} / SMTP ${esc(a.smtp_host)}:${a.smtp_port} (${esc(a.smtp_mode)})</div>
        <div class="ms">${a.last_error ? '<span class="bad">' + esc(a.last_error.slice(0, 160)) + '</span>' : '<span class="ok">连接正常</span>'}</div>
        <div style="margin-top:6px;display:flex;gap:8px">
          <button class="btn" data-test="${a.id}">测试连接</button>
          <button class="btn ghost" data-del="${a.id}">删除</button>
        </div>
      </div>`).join('');
    $('accList').querySelectorAll('[data-test]').forEach((b) => b.onclick = async () => {
      b.disabled = true; b.textContent = '测试中…';
      const r = await jpost('/api/mail/accounts/' + b.dataset.test + '/test', {});
      b.disabled = false; b.textContent = '测试连接';
      alert(`IMAP：${r.imap}\nSMTP：${r.smtp}`);
      await boot(false);
    });
    $('accList').querySelectorAll('[data-del]').forEach((b) => b.onclick = async () => {
      if (!confirm('删除这个邮箱账号？本地已收的信也会一起删。')) return;
      await fetch('/api/mail/accounts/' + b.dataset.del, {method: 'DELETE'});
      await boot(false);
    });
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
  async function boot(renderAll = true) {
    CFG = await jget('/api/mail/config');
    try { await loadMe(); } catch (e) {}
    if (renderAll) {
      renderSide(); accOptions(); renderAccList();
      $('aProv').innerHTML = Object.entries(CFG.providers)
        .map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join('');
      $('aHint').textContent = CFG.providers[Object.keys(CFG.providers)[0]].hint;
      $('aProv').onchange = () => { $('aHint').textContent = CFG.providers[$('aProv').value].hint; };
      await loadList();
    } else {
      renderSide(); accOptions(); renderAccList();
    }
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
  document.querySelectorAll('[data-close]').forEach((el) =>
    el.onclick = () => el.closest('.modal').classList.remove('on'));
  document.querySelectorAll('.modal').forEach((m) =>
    m.onclick = (e) => { if (e.target === m) m.classList.remove('on'); });

  $('sync').onclick = async () => {
    if (!CFG.accounts.length) { $('accBtn').click(); return; }
    const b = $('sync'); b.disabled = true; b.textContent = '收信中…';
    let okAll = true, msgs = [];
    for (const a of CFG.accounts) {
      const r = await jpost(`/api/mail/${a.id}/sync?limit=30`, {});
      if (r.ok) msgs.push(`${a.email} 新增 ${r.added} 封`); else { okAll = false; msgs.push(`${a.email}：${r.error}`); }
    }
    b.disabled = false; b.textContent = '收信';
    await boot(false); await loadList();
    if (!okAll) alert(msgs.join('\n'));
  };

  $('q').oninput = () => { clearTimeout(window.__qt); window.__qt = setTimeout(loadList, 260); };

  $('cTo').onkeydown = (e) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === ';') {
      e.preventDefault();
      const v = $('cTo').value.trim().replace(/[,;]$/, '');
      if (v && v.includes('@')) { recips.push(v); renderChips(); $('cTo').value = ''; }
    }
  };

  $('cSend').onclick = async () => {
    const to = [...recips, $('cTo').value.trim()].filter(Boolean).join(',');
    const r = await jpost('/api/mail/send', {
      account_id: +$('cAcc').value, to, subject: $('cSub').value,
      body: $('cBody').value,
    });
    $('cMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('cMsg').textContent = r.ok ? '已发出（SMTP 回执：' + (r.smtp_message_id || 'ok') + '）' : '发送失败：' + r.error;
    if (r.ok) setTimeout(() => $('mCompose').classList.remove('on'), 1200);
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

  boot();
  window.__mail = {get cfg() { return CFG;}, get list() { return LIST;}, boot, openMsg, loadList};
})();
