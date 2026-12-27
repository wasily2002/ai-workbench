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
        const st = !a.secret_set ? '<span class="bad">未填授权码</span>'
          : a.last_error && a.recv_via !== 'pop3' ? '<span class="bad">连接失败</span>'
            : a.recv_via === 'pop3' ? '<span style="color:#f3c969">POP3 收信</span>'
              : (a.last_sync_at ? `<span class="ok">上次收信 ${fmtLocal(a.last_sync_at)}</span>`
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
  // 各服务商「去哪拿授权码」的实操路径。弹层里按所选服务商切换，避免用户拿登录密码去试。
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
        if (r.test.ok) await loadList();
      };
    });
    $('accList').querySelectorAll('[data-del]').forEach((b) => b.onclick = async () => {
      if (!confirm('删除这个邮箱账号？本地已收的信也会一起删。')) return;
      await fetch('/api/mail/accounts/' + b.dataset.del, {method: 'DELETE'});
      await boot(false);
    });
  }

  /* ---------------- 右侧首屏 ---------------- */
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
      $('read').innerHTML = '<div class="empty">左侧选一封信，正文与附件会显示在这里。<br>点上方「收信」从你的邮箱拉取最新邮件。</div>';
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
  async function boot(renderAll = true) {
    CFG = await jget('/api/mail/config');
    try { await loadMe(); } catch (e) {}
    if (renderAll) {
      renderSide(); accOptions(); renderAccList();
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
    let okAll = true, msgs = [], pop3 = false;
    for (const a of CFG.accounts) {
      const r = await jpost(`/api/mail/${a.id}/sync?limit=120`, {});
      if (r.ok) {
        msgs.push(`${a.email} 新增 ${r.added} 封${r.proto === 'pop3' ? '（POP3）' : ''}`);
        if (r.proto === 'pop3') pop3 = true;
      } else { okAll = false; msgs.push(`${a.email}：${r.error}`); }
    }
    b.disabled = false; b.textContent = '收信';
    await boot(false); await loadList();
    if (!okAll) alert(msgs.join('\n'));
    else if (pop3) {
      // IMAP 没开时用 POP3 收的，明说一下，别让用户以为哪里不对
      const el = document.getElementById('read');
      if (el && !LIST.length) el.innerHTML = `<div class="empty">${msgs.join('；')}<br>
        IMAP 登录被拒，已自动改用 POP3 收信。</div>`;
    }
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

  // 空态引导里的「邮箱账号」链接：统一跳到账号弹层
  document.addEventListener('click', (e) => {
    if (e.target && (e.target.id === 'jumpAcc' || e.target.id === 'jumpAcc2')) {
      e.preventDefault(); $('accBtn').click();
    }
  });

  boot();
  window.__mail = {get cfg() { return CFG;}, get list() { return LIST;}, boot, openMsg, loadList};
})();
