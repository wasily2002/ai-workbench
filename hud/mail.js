/* 邮件页（R240 起，R250 补齐到 Foxmail 日常可用）：
 * 收/发/草稿/规则/导入 是底子；R250 补的是日常真会用到的那一层 ——
 * 富文本正文 + 签名、收件人补全、排序与分页、右键菜单、快捷键、
 * 阅读窗格上下切换、附件预览与「存到文件」、邮件头详情、垃圾箱还原/清空、打印。
 * 所有动作都是本地库操作或 SMTP 发送，不改任何远程邮箱里的信。 */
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

  const PAGE = 60;                       // 一屏一屏往上长，不是一次拉 200 封
  let CFG = {accounts: [], contacts: [], providers: {}};
  let LIST = [];                          // 列表（会话模式下每行一个会话）
  let CUR = null;                         // 当前打开的信 id
  let FOLDERS = [];
  let FKEY = 'inbox';
  let FQ = '';
  let ACC = 0;                            // 0 = 全部账号
  let SORT = 'date';                      // date | unread | from | subject | size
  let ASC = false;
  let OFFSET = 0, TOTAL = 0, HASMORE = false;
  let FILT = {unread: false, starred: false, has_att: false};
  let THREADS = true;
  let PANE = 'right';
  let RESET_READ = false;                 // 换文件夹/换账号时把右边清成提示，别留着上一封
  const SEL = new Set();
  let DRAFTID = 0;
  let ATT_FILES = [];
  let QUOTE = {in_reply_to: '', refs: ''};
  let DRAFT_TIMER = 0;
  let LAST_DRAFT = '';
  let SIGS = [], SIG_DEFAULT = null, CUR_SIG = 0, SIG_MARK = '';

  const SYS_ICON = {inbox: '▣', sent: '↗', drafts: '✎', trash: '✕', starred: '★', att: '⎘', all: '☰'};

  function toast(text, bad) {
    const t = $('toast');
    t.textContent = text;
    t.style.color = bad ? 'var(--bad)' : 'var(--ink)';
    t.classList.add('on');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => t.classList.remove('on'), 2400);
  }

  /* ================================================================ 侧栏 */
  const folderName = (key) => {
    const f = FOLDERS.find((x) => x.key === key);
    return f ? f.name : (key === 'inbox' ? '收件箱' : key);
  };

  function renderSide() {
    const accs = CFG.accounts;
    let h = '';
    if (!accs.length) {
      h += `<div class="acc"><div class="em">还没有邮箱账号</div>
        <div class="ms">点右上「邮箱账号」添加。QQ/163 要填<b>授权码</b>，不是登录密码。</div></div>`;
    } else {
      h += '<div class="lh" style="position:static;border-top:0">邮箱账号（点一下只看这个号）</div>';
      h += `<div class="acc ${ACC === 0 ? 'on' : ''}" data-acc="0">
        <div class="em">全部账号</div><div class="ms">${accs.length} 个账号一起看</div></div>`;
      accs.forEach((a) => {
        const st = !a.secret_set ? '<span class="bad">未填授权码</span>'
          : a.last_error && a.recv_via !== 'pop3' ? '<span class="bad">连接失败</span>'
            : a.recv_via === 'pop3' ? '<span style="color:#f3c969">POP3 收信</span>'
              : (a.last_sync_at ? `<span class="ok">上次收信 ${fmtLocal(a.last_sync_at)}</span>`
                : '<span class="ms">还没收过信</span>');
        h += `<div class="acc ${ACC === a.id ? 'on' : ''}" data-acc="${a.id}">
          <div class="em">${esc(a.label || a.email)}</div>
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
        <span class="ico">${SYS_ICON[f.key] || '▣'}</span>${esc(f.name)}${badge(f)}
        ${f.key === 'trash' && f.total ? '<span class="more" id="emptyTrash" title="清空垃圾箱（彻底删除，附件一起清）">清空</span>' : ''}</div>`;
    });
    h += '<div class="lh" style="position:static">视图</div>';
    views.forEach((f) => {
      h += `<div class="fold ${f.key === FKEY ? 'on' : ''}" data-f="${esc(f.key)}">
        <span class="ico">${SYS_ICON[f.key] || '▣'}</span>${esc(f.name)}${badge(f)}</div>`;
    });
    custom.forEach((f) => {
      h += `<div class="fold ${f.key === FKEY ? 'on' : ''}" data-f="${esc(f.key)}" title="${esc(f.name)}（双击改名）">
        <span class="ico">▤</span>${esc(f.name)}${badge(f)}
        <span class="more" data-foldel="${f.id}" title="删除文件夹（信退回收件箱）">✕</span></div>`;
    });
    h += `<div class="fold" style="gap:6px;padding:6px 8px">
        <input id="newFoldName" placeholder="新文件夹名" style="padding:4px 7px;font-size:11.5px">
        <button class="btn sm" id="newFoldAdd">建</button></div>`;
    $('side').innerHTML = h;

    $('side').querySelectorAll('[data-acc]').forEach((el) => el.onclick = () => {
      ACC = +el.dataset.acc;
      SEL.clear(); CUR = null; RESET_READ = true;
      renderSide(); loadFolders(); loadBox(true);
    });
    $('side').querySelectorAll('.fold[data-f]').forEach((el) => {
      el.onclick = (e) => {
        if (e.target.dataset.foldel || e.target.id === 'emptyTrash') return;
        FKEY = el.dataset.f;
        SEL.clear(); CUR = null; RESET_READ = true;
        renderSide(); loadBox(true);
      };
      if (el.dataset.f && el.dataset.f.startsWith('f:')) {
        el.ondblclick = async () => {
          const f = FOLDERS.find((x) => x.key === el.dataset.f);
          const name = prompt('文件夹改名', f ? f.name : '');
          if (!name || !f) return;
          const r = await fetch('/api/mail/folders/' + f.id, {
            method: 'PATCH', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name})}).then((x) => x.json());
          if (r.ok) { toast('已改名'); loadFolders(); } else toast('改名失败', true);
        };
      }
    });
    $('side').querySelectorAll('[data-foldel]').forEach((el) => el.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm('删除这个文件夹？里面的信会退回收件箱，不会丢。')) return;
      const r = await fetch('/api/mail/folders/' + el.dataset.foldel, {method: 'DELETE'}).then((x) => x.json());
      if (r.ok) {
        toast(`文件夹已删，${r.moved_back} 封信退回收件箱`);
        if (FKEY.startsWith('f:')) FKEY = 'inbox';
        await loadFolders(); await loadBox(true);
      }
    });
    if ($('emptyTrash')) $('emptyTrash').onclick = async (e) => {
      e.stopPropagation();
      const n = (FOLDERS.find((f) => f.key === 'trash') || {}).total || 0;
      if (!n) return;
      if (!confirm(`清空垃圾箱：${n} 封信会被彻底删除，附件文件也一起清掉，删了找不回。继续？`)) return;
      const r = await jpost('/api/mail/trash/empty', {});
      toast(r.ok ? `垃圾箱已清空，彻底删除 ${r.purged} 封` : '清空失败', !r.ok);
      await loadFolders(); await loadBox(true);
    };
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

  /* ================================================================ 列表 */
  function fmtTime(s) {
    if (!s) return '';
    const d = new Date(s);
    if (isNaN(d)) return String(s).slice(0, 16);
    const now = new Date();
    const p = (n) => String(n).padStart(2, '0');
    const same = d.toDateString() === now.toDateString();
    return same ? `${p(d.getHours())}:${p(d.getMinutes())}`
      : `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function renderBatch() {
    const bar = $('batchBar');
    if (!bar) return;
    bar.classList.toggle('on', SEL.size > 0);
    $('ckN').textContent = '已选 ' + SEL.size;
    $('ckAll').checked = !!LIST.length && LIST.every((m) => SEL.has(m.id));
    if ($('batchTrash')) {
      $('batchTrash').textContent = FKEY === 'trash' ? '彻底删除' : '删除';
    }
  }

  function renderList() {
    const items = LIST;
    if (!items.length) {
      $('list').innerHTML = `<div class="empty">${CFG.accounts.length
        ? (FQ ? '没有匹配的邮件。' : '这个文件夹是空的。')
        : '先添加邮箱账号，再点「收信」；也可以「导入 .eml」把本地邮件放进来。'}</div>`;
      renderBatch(); renderMore();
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
          ${FKEY === 'trash' ? `<div class="racts">
            <button class="btn sm ghost" data-restore="${m.id}">还原</button>
            <button class="btn sm ghost" data-purge="${m.id}" style="color:#ff9b9b">彻底删除</button>
          </div>` : ''}
        </div>
      </div>`).join('');

    $('list').querySelectorAll('.row').forEach((el) => {
      el.onclick = (e) => {
        if (e.target.dataset.ck || e.target.dataset.star) return;
        const id = +el.dataset.id;
        if (FKEY === 'drafts') { openDraft(id); return; }
        openMsg(id);
      };
      el.oncontextmenu = (e) => { e.preventDefault(); openCtx(e, +el.dataset.id); };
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
    $('list').querySelectorAll('[data-restore]').forEach((el) => el.onclick = async (e) => {
      e.stopPropagation();
      const r = await jpost('/api/mail/trash/restore', {ids: [+el.dataset.restore]});
      toast(r.ok ? '已还原到收件箱' : '还原失败', !r.ok);
      await loadFolders(); await loadBox(true);
    });
    $('list').querySelectorAll('[data-purge]').forEach((el) => el.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm('彻底删除这封信？附件文件也一起清掉，删了找不回。')) return;
      await jpost('/api/mail/msg/' + el.dataset.purge + '/purge', {});
      toast('已彻底删除');
      await loadFolders(); await loadBox(true);
    });
    renderBatch(); renderMore();
  }

  function renderMore() {
    const bar = $('moreBar');
    if (!bar) return;
    if (!HASMORE) { bar.style.display = 'none'; bar.innerHTML = ''; return; }
    bar.style.display = 'block';
    bar.innerHTML = `<button class="btn ghost" id="moreBtn">还有 ${Math.max(0, TOTAL - LIST.length)} 封 · 加载更多</button>`;
    $('moreBtn').onclick = () => { OFFSET = LIST.length; loadBox(false); };
  }

  async function loadFolders() {
    const d = await jget('/api/mail/folders?account_id=' + ACC);
    FOLDERS = d.items || [];
    renderSide();
    renderMoveOptions();
  }

  async function loadBox(reset) {
    if (reset !== false) OFFSET = 0;
    if (RESET_READ) {
      CUR = null;
      $('read').innerHTML = `<div class="empty">${folderName(FKEY)}${ACC ? ' · 只看一个账号' : ''}
        <br>${FKEY === 'trash' ? '这里的信可以还原或彻底删除；右上角「清空」一次清完。'
          : '中间选一封信，正文会显示在这里。'}</div>`;
      RESET_READ = false;
    }
    if (OFFSET === 0) $('list').innerHTML = '<div class="empty">读取中…</div>';
    const p = new URLSearchParams({folder: FKEY, q: FQ, threads: THREADS ? 1 : 0,
      limit: PAGE, offset: OFFSET});
    if (ACC) p.set('account_id', ACC);
    if (FILT.unread) p.set('unread', 1);
    if (FILT.starred) p.set('starred', 1);
    if (FILT.has_att) p.set('has_att', 1);
    if (SORT === 'date' && ASC) { p.set('sort', 'date'); p.set('asc', 1); }
    else if (SORT === 'unread') p.set('sort', 'unread');
    else if (SORT !== 'date') p.set('sort', SORT);
    const d = await jget('/api/mail/box?' + p.toString());
    const got = d.items || [];
    LIST = OFFSET ? LIST.concat(got) : got;
    TOTAL = d.total || 0;
    HASMORE = !!d.has_more;
    const unread = LIST.reduce((s, m) => s + (m.unread_count != null ? m.unread_count
      : (m.seen ? 0 : 1)), 0);
    $('boxTitle').textContent = folderName(FKEY) + (FQ ? ` · 搜索「${FQ}」` : '');
    $('boxCount').textContent = TOTAL ? `共 ${TOTAL} 封${unread ? ' · 未读 ' + unread : ''}` : '';
    $('scopeHint').textContent = ACC
      ? '只看：' + ((CFG.accounts.find((a) => a.id === ACC) || {}).email || '这个账号')
      : '全部账号';
    renderList();
  }
  const loadList = () => loadBox(true);

  /* ================================================================ 正文 */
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

  // 能「点开直接看」的：图片/PDF/纯文本，以及 R261 后端能拆成表格或段落的 Office 文件
  const PREVIEWABLE = /^(image\/|text\/|application\/(pdf|json|vnd\.ms-excel|vnd\.ms-powerpoint|vnd\.openxmlformats-officedocument|vnd\.oasis\.opendocument|rtf|msword))|\.(md|txt|log|csv|tsv|json|x?html?|xlsx|xlsm|xls|docx|pptx|odt|ods|odp)$/i;
  const ATT_BAD = /^(old_excel|unsupported|parse_failed)$/;   // 后端说「拆不动」，就不要显示「预览」按钮
  function attRow(a) {
    const prev = PREVIEWABLE.test(a.mime || '') || PREVIEWABLE.test(a.filename || '');
    return `<div class="att" data-att="${a.id}">
      <span class="an" data-prev="${a.id}" title="${prev ? '点一下直接看内容' : '这种文件不能预览，直接下载'}">${esc(a.filename)}</span>
      <span class="as">${fmtSize(a.size)}${a.is_inline ? ' · 内嵌' : ''}</span>
      ${prev ? `<button class="btn ghost sm" data-prev="${a.id}">直接看</button>` : ''}
      <button class="btn ghost sm" data-atsave="${a.id}">存到文件</button>
      <a class="btn" href="/api/mail/att/${a.id}" download="${esc(a.filename)}">下载</a></div>`;
  }

  function bindAtts(msgId) {
    document.querySelectorAll('[data-prev]').forEach((el) => el.onclick = () => previewAtt(+el.dataset.prev));
    document.querySelectorAll('[data-atsave]').forEach((el) => el.onclick = () => openSave(+el.dataset.atsave));
  }

  async function openMsg(id, showImgs) {
    CUR = id;
    $('read').innerHTML = '<div class="empty">读取中…</div>';
    const m = await jget('/api/mail/msg/' + id + (showImgs ? '?imgs=1' : ''));
    if (!m.ok) { $('read').innerHTML = '<div class="empty">这封信读不到：' + esc(m.error) + '</div>'; return; }

    const hasHtml = !!(m.body_html_safe || '').trim();
    const atts = m.atts || [];
    const needFetch = m.has_att && !atts.length;
    const isTrash = (m.folder_key || '') === 'trash';
    const moveOpts = FOLDERS.filter((f) => f.kind !== 'view')
      .map((f) => `<option value="${esc(f.key)}">${esc(f.name)}</option>`).join('');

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
        ${isTrash ? `<button class="btn sm" id="rRestore">还原到收件箱</button>
                     <button class="btn sm ghost" id="rPurge" style="color:#ff9b9b">彻底删除</button>
                     <span style="width:8px"></span>` : ''}
        <button class="btn sm" id="rReply">回复</button>
        <button class="btn sm ghost" id="rReplyAll">全部回复</button>
        <button class="btn sm ghost" id="rForward">转发</button>
        <button class="btn sm ghost" id="rStar">${m.starred ? '取消星标' : '加星标'}</button>
        <select id="rMoveSel" style="width:auto;padding:4px 8px;font-size:11.5px;border-radius:8px">
          <option value="">移到…</option>${moveOpts}</select>
        ${isTrash ? '' : '<button class="btn sm ghost" id="rTrash">删除</button>'}
        <button class="btn sm ghost" id="rPrint">打印</button>
        <button class="btn sm ghost" id="rHead">邮件头</button>
        <a class="btn sm ghost" href="/api/mail/msg/${id}/eml" download="mail-${id}.eml"
           style="text-decoration:none">导出 .eml</a>
        ${hasHtml ? `<button class="btn sm ghost" id="rImg">${showImgs ? '不显示图片' : '显示图片'}</button>
                     <button class="btn sm ghost" id="rPlain">纯文本</button>` : ''}
        ${needFetch ? '<button class="btn sm ghost" id="rRefetch">补拉附件</button>' : ''}
      </div>
      <div id="atts">${atts.length
        ? `<div class="atthd">附件 ${atts.length} 个（点名字直接看内容，不用下载）</div>` + atts.map(attRow).join('')
        : ''}</div>
      ${hasHtml
        ? `<iframe class="hdoc" id="rFrame" sandbox="allow-same-origin allow-popups"
             referrerpolicy="no-referrer"></iframe>
           <div class="bd" id="rText" style="display:none">${esc(m.body_text || '(没有正文)')}</div>`
        : `<div class="bd">${esc(m.body_text || '(没有正文)')}</div>`}
      <div class="msg" id="rMsg"></div>`;

    bindAtts(id);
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
        in_reply_to: q.in_reply_to, refs: q.refs, quoted: true});
    };
    $('rReply').onclick = () => quoteInto('reply');
    $('rReplyAll').onclick = () => quoteInto('reply_all');
    $('rForward').onclick = () => quoteInto('forward');
    $('rStar').onclick = async () => {
      const on = $('rStar').textContent === '加星标';
      await jpost(`/api/mail/msg/${id}/flags`, {starred: on}, 'PATCH');
      openMsg(id, showImgs); loadFolders();
    };
    $('rMoveSel').onchange = async (e) => {
      const key = e.target.value;
      if (!key) return;
      const r = await jpost(`/api/mail/msg/${id}/move`, {folder_key: key});
      if (r.ok) { toast('已移到「' + folderName(key) + '」'); await loadFolders(); await loadBox(true); }
      else toast(r.error || '移动失败', true);
    };
    if ($('rTrash')) $('rTrash').onclick = async () => {
      await jpost(`/api/mail/msg/${id}/trash`, {});
      toast('已放入垃圾箱');
      await loadFolders(); await loadBox(true);
      $('read').innerHTML = '<div class="empty">已放入垃圾箱。到「垃圾箱」里可以还原或彻底删除。</div>';
    };
    if ($('rRestore')) $('rRestore').onclick = async () => {
      const r = await jpost('/api/mail/trash/restore', {ids: [id]});
      toast(r.ok ? '已还原到收件箱' : '还原失败', !r.ok);
      await loadFolders(); await loadBox(true);
      $('read').innerHTML = '<div class="empty">已还原到收件箱。</div>';
    };
    if ($('rPurge')) $('rPurge').onclick = async () => {
      if (!confirm('彻底删除这封信？附件文件也一起清掉，删了找不回。')) return;
      await jpost('/api/mail/msg/' + id + '/purge', {});
      toast('已彻底删除');
      await loadFolders(); await loadBox(true);
      $('read').innerHTML = '<div class="empty">已彻底删除。</div>';
    };
    $('rPrint').onclick = () => printMsg(m);
    $('rHead').onclick = () => openHeaders(id);
    if ($('rRefetch')) $('rRefetch').onclick = async () => {
      $('rMsg').className = 'msg'; $('rMsg').textContent = '正在从邮箱重新拉这封…';
      const r = await jpost('/api/mail/msg/' + id + '/refetch', {});
      if (r.ok) openMsg(id, showImgs);
      else { $('rMsg').className = 'msg bad'; $('rMsg').textContent = '补拉失败：' + r.error; }
    };
    // 已读标记同步到行上（不发请求再拉一遍列表）
    LIST = LIST.map((x) => x.id === id ? {...x, seen: 1} : x);
    renderList();
  }

  /* ================================================================ 右键菜单 */
  const CTX_ITEMS = () => [
    {t: '打开', go: (id) => openMsg(id)},
    {t: '回复', go: (id) => replyTo(id, 'reply')},
    {t: '全部回复', go: (id) => replyTo(id, 'reply_all')},
    {t: '转发', go: (id) => replyTo(id, 'forward')},
    {hr: 1},
    {t: '标为未读', go: async (id) => {
      await jpost(`/api/mail/msg/${id}/flags`, {seen: false}, 'PATCH');
      toast('已标为未读'); loadFolders(); loadBox(true);
    }},
    {t: '加/取消星标', go: async (id) => {
      const row = LIST.find((x) => x.id === id);
      await jpost(`/api/mail/msg/${id}/flags`, {starred: !(row && row.starred)}, 'PATCH');
      loadFolders(); loadBox(true);
    }},
    {t: '复制发件人地址', go: (id) => {
      const row = LIST.find((x) => x.id === id);
      const a = (row && row.from_addr) || '';
      navigator.clipboard.writeText(a).then(() => toast('已复制 ' + a), () => toast('复制失败', true));
    }},
    {t: '存进通讯录', go: async (id) => {
      const row = LIST.find((x) => x.id === id) || {};
      const r = await jpost('/api/mail/contacts/add', {email: row.from_addr, name: row.from_name});
      toast(r.ok ? (r.existed ? '通讯录里已经有了' : '已存进通讯录') : '存失败', !r.ok);
    }},
    {hr: 1},
    {t: '删除（进垃圾箱）', bad: 1, go: async (ids) => {
      await jpost('/api/mail/msg/batch', {ids, op: 'trash'});
      toast('已放进垃圾箱'); loadFolders(); loadBox(true);
    }},
  ];

  async function replyTo(id, mode) {
    const q = await jget(`/api/mail/msg/${id}/quote?mode=${mode}`);
    if (!q.ok) { toast('取引用失败', true); return; }
    openCompose({to: q.to, subject: q.subject, cc: q.cc, body: q.quote,
      in_reply_to: q.in_reply_to, refs: q.refs, quoted: true});
  }

  function openCtx(e, id) {
    const box = $('ctx');
    const multi = SEL.size > 1 && SEL.has(id);
    const ids = multi ? [...SEL] : [id];
    box.innerHTML = CTX_ITEMS().map((it, i) => it.hr
      ? '<div class="hr"></div>'
      : `<div class="i ${it.bad ? 'bad' : ''}" data-i="${i}">${esc(it.t)}${multi && it.bad ? `（${ids.length} 封）` : ''}</div>`).join('');
    box.classList.add('on');
    const w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = Math.min(e.clientX, innerWidth - w - 8) + 'px';
    box.style.top = Math.min(e.clientY, innerHeight - h - 8) + 'px';
    box.querySelectorAll('[data-i]').forEach((el) => el.onclick = () => {
      const it = CTX_ITEMS()[+el.dataset.i];
      box.classList.remove('on');
      if (it && it.go) it.go(ids.length > 1 ? ids : ids[0]);
    });
  }
  document.addEventListener('click', () => $('ctx').classList.remove('on'));  document.addEventListener('scroll', () => $('ctx').classList.remove('on'), true);

  /* ================================================================ 打印 / 头详情 */
  function printMsg(m) {
    const html = m.body_html_safe
      ? m.body_html_safe
      : '<pre style="white-space:pre-wrap;font-size:12pt">' + esc(m.body_text || '') + '</pre>';
    const doc = `<html><head><meta charset="utf-8"><title>${esc(m.subject || '邮件')}</title>
      <style>body{font:12pt/1.7 "Noto Sans SC",system-ui,sans-serif;color:#111;margin:18mm}
      .h{font-size:10.5pt;color:#555;border-bottom:1px solid #ddd;padding-bottom:8px;margin-bottom:14px}
      img{max-width:100%}</style></head><body>
      <div class="h">主题：${esc(m.subject || '(无主题)')}<br>
      发件人：${esc(m.from_name ? m.from_name + ' <' + m.from_addr + '>' : m.from_addr)}<br>
      收件人：${esc(m.to_addrs || '')}<br>时间：${esc((m.sent_at || '').replace('T', ' ').slice(0, 19))}</div>
      ${html}</body></html>`;
    const fr = document.createElement('iframe');
    fr.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;opacity:0';
    document.body.appendChild(fr);
    const d = fr.contentWindow.document;
    d.open(); d.write(doc); d.close();
    setTimeout(() => {
      try { fr.contentWindow.focus(); fr.contentWindow.print(); } finally {
        setTimeout(() => fr.remove(), 1500);
      }
    }, 320);
  }

  async function openHeaders(id) {
    const r = await jget(`/api/mail/msg/${id}/headers`);
    if (!r.ok) { toast('读不到邮件头', true); return; }
    $('headTable').innerHTML = (r.items || []).map((it) =>
      `<tr><td>${esc(it.k)}</td><td>${esc(it.v || '—')}</td></tr>`).join('');
    $('mHead').classList.add('on');
  }

  /* ================================================================ 附件预览 / 存到文件
     R261：以前除图片/PDF 外一律 `fetch(inline).text()` 塞进 <pre>，于是
     ① xlsx 这类二进制变成满屏乱码；② 文件丢了的时候把 `{"detail":{"error":"file_gone"…}}`
     原样贴进预览框。现在走 /api/mail/att/{id}/view：服务端把 Office 拆成结构化内容，
     这里排成表格/段落/分页；文件不在就给一张人话卡片 + 「补拉附件」（真的会去服务器再拉一次）。 */
  function pviewErr(r, attId, name) {
    const gone = (r && r.error) === 'file_gone';
    const hint = (r && r.hint) || '这个附件现在打不开。';
    return `<div class="verr">
      <b>${gone ? '这个附件的文件不在了' : '不能在这里直接看'}</b>
      <p>${esc(hint)}</p>
      <div class="row">
        ${gone ? '<button class="btn primary sm" data-refetch="' + attId + '">补拉附件</button>' : ''}
        <a class="btn ghost sm" href="/api/mail/att/${attId}" download="${esc(name)}">下载</a>
        <button class="btn ghost sm" data-save="${attId}">存到文件…</button>
      </div>
      <p class="vnote" style="margin-top:10px">${gone
        ? '补拉会按这封信的 UID 回邮箱服务器取一次原始报文，附件重新落盘后就能在这里看。'
        : '这类格式页面里没有渲染器，下载后用本地程序打开最稳。'}</p>
    </div>`;
  }

  // 一张表到底有没有「表头」很难猜：报价单这类第一行是大标题（只有一个格子），
  // 有表头的才是列名。下面按「首行实填格子数 ≥ 一半列数」判表头，否则整张表都当正文。
  function sheetHead(rows, ncols) {
    const r0 = rows[0] || [];
    const filled = r0.filter((c) => String(c || '').trim() !== '').length;
    const numeric = r0.some((c) => /^-?\d+(\.\d+)?$/.test(String(c || '').trim()));
    return filled >= 2 && filled >= ncols * 0.5 && !numeric;
  }
  function sheetRowsHtml(rows, ncols) {
    return rows.map((r) => '<tr>' + Array.from({ length: ncols }, (_, k) => {
      const v = r[k] == null ? '' : String(r[k]);
      return `<td class="${/^-?[\d.,]+$/.test(v) ? 'n' : ''}">${esc(v)}</td>`;
    }).join('') + '</tr>').join('');
  }
  function vSheet(sheets) {
    if (!sheets || !sheets.length) return '<div class="vnote">这个工作簿没有内容。</div>';
    const tabs = sheets.length > 1
      ? '<div class="vshtabs">' + sheets.map((s, i) =>
          `<button data-sht="${i}" class="${i === 0 ? 'on' : ''}">${esc(s.name || ('表' + (i + 1)))}</button>`).join('') + '</div>'
      : '';
    const tables = sheets.map((s, i) => {
      const rows = s.rows || [];
      if (!rows.length) return `<div data-pane="${i}" ${i ? 'style="display:none"' : ''}><div class="vnote">这张表是空的。</div></div>`;
      const ncols = Math.max(s.n_cols || 0, ...rows.slice(0, 30).map((r) => (r || []).length), 1);
      const hasHead = sheetHead(rows, ncols);
      const head = hasHead ? rows[0] : null;
      const body = hasHead ? rows.slice(1) : rows;
      return `<div data-pane="${i}" ${i ? 'style="display:none"' : ''}>
        <table class="vtbl ${hasHead ? '' : 'nohead'}">` +
        (head ? '<thead><tr>' + Array.from({ length: ncols }, (_, k) =>
          `<th>${esc(head[k] == null ? '' : head[k])}</th>`).join('') + '</tr></thead>' : '') +
        '<tbody>' + sheetRowsHtml(body, ncols) + '</tbody></table>' +
        `${s.truncated ? '<div class="vnote">内容较长，这里只显示前面一部分；完整内容见「下载」。</div>' : ''}</div>`;
    }).join('');
    return '<div class="vwrap">' + tabs + tables + '</div>';
  }

  function vDoc(blocks) {
    let html = '<div class="vwrap vdoc">';
    let listOpen = false;
    for (const b of (blocks || [])) {
      if (b.t !== 'li' && listOpen) { html += '</ul>'; listOpen = false; }
      if (b.t === 'h') html += `<h4>${esc(b.text)}</h4>`;
      else if (b.t === 'li') { if (!listOpen) { html += '<ul>'; listOpen = true; } html += `<li>${esc(b.text)}</li>`; }
      else if (b.t === 'table') {
        html += '<table class="vtbl"><tbody>' + (b.rows || []).map((r) =>
          '<tr>' + r.map((c) => `<td>${esc(c)}</td>`).join('') + '</tr>').join('') + '</tbody></table>';
      } else html += `<p>${esc(b.text)}</p>`;
    }
    if (listOpen) html += '</ul>';
    return html + '</div>';
  }

  function vPpt(slides) {
    return '<div class="vwrap vppt">' + (slides || []).map((s) =>
      `<div class="sl"><b>${esc(s.title || ('第 ' + s.i + ' 页'))}</b>` +
      (s.lines || []).map((t) => `<i>${esc(t)}</i>`).join('') + '</div>').join('') + '</div>';
  }

  async function previewAtt(attId) {
    const row = (CUR && (await jget('/api/mail/msg/' + CUR)).atts || []).find((a) => a.id === attId);
    const name = row ? row.filename : ('附件 ' + attId);
    const mime = row ? (row.mime || '') : '';
    $('pTitle').textContent = name;
    $('pMeta').textContent = row ? `${fmtSize(row.size)}${mime ? ' · ' + mime : ''}` : '';
    $('pDown').href = '/api/mail/att/' + attId;
    $('pDown').download = name;
    $('pSave').onclick = () => { $('mPrev').classList.remove('on'); openSave(attId); };
    const body = $('pBody');
    body.className = 'pbody';
    body.innerHTML = '<div class="empty">打开中…</div>';
    $('mPrev').classList.add('on');
    const url = '/api/mail/att/' + attId + '/inline';

    const r = await jget('/api/mail/att/' + attId + '/view').catch(() => null);
    // 老接口兜不住时（后端没起 / 网络断）按 mime 退回直接 inline
    if (!r) {
      if (/^image\//i.test(mime)) body.innerHTML = `<img src="${url}" alt="${esc(name)}">`;
      else body.innerHTML = pviewErr({error: 'view_unavailable',
        hint: '读不到这份附件的解析结果（服务可能没起）。'}, attId, name);
      bindPrevActions(body, attId, name);
      return;
    }
    if (!r.ok) return void (body.innerHTML = pviewErr(r, attId, name), bindPrevActions(body, attId, name));

    const k = r.kind;
    if (k === 'sheet') body.innerHTML = vSheet(r.sheets);
    else if (k === 'doc') body.innerHTML = vDoc(r.blocks) + (r.note ? `<div class="vnote">${esc(r.note)}</div>` : '');
    else if (k === 'ppt') body.innerHTML = vPpt(r.slides) + (r.note ? `<div class="vnote">${esc(r.note)}</div>` : '');
    else if (k === 'text') {
      body.innerHTML = `<pre>${esc(r.text || '')}</pre>` +
        (r.truncated ? '<div class="vnote" style="padding:0 12px 10px">内容较长，只显示前面一部分。</div>' : '');
    } else if (k === 'raw' && r.raw_kind === 'image') {
      body.classList.add('center');
      body.innerHTML = `<img src="${url}" alt="${esc(name)}">`;
    } else if (k === 'raw' && r.raw_kind === 'pdf') {
      body.innerHTML = `<iframe src="${url}"></iframe>`;
    } else {
      body.innerHTML = `<pre>${esc((r.text || r.hint || ''))}</pre>`;
    }
    // 工作表切换
    body.querySelectorAll('[data-sht]').forEach((b) => {
      b.onclick = () => {
        body.querySelectorAll('[data-sht]').forEach((x) => x.classList.toggle('on', x === b));
        body.querySelectorAll('[data-pane]').forEach((p) => {
          p.style.display = (+p.dataset.pane === +b.dataset.sht) ? '' : 'none';
        });
      };
    });
    bindPrevActions(body, attId, name);
  }

  // 预览里两个兜底动作：补拉附件（真去服务器再拉一次）、存到文件
  function bindPrevActions(body, attId, name) {
    body.querySelectorAll('[data-refetch]').forEach((b) => {
      b.onclick = async () => {
        b.disabled = true; b.textContent = '拉取中…';
        const r0 = await jpost('/api/mail/att/' + attId + '/refetch', {}).catch(() => null);
        // 后端出错时是 HTTPException(400, {...})，FastAPI 会包一层 detail，这里摊平
        const r = r0 && r0.detail ? Object.assign({ok: false}, r0.detail) : r0;
        if (!r || !r.ok) {
          b.disabled = false; b.textContent = '补拉附件';
          body.insertAdjacentHTML('afterbegin',
            `<div class="verr"><b>补拉没成功</b><p>${esc((r && (r.error || r.hint)) || '请求失败')}。可以稍后再试，或直接下载原邮件。</p></div>`);
          return;
        }
        // 落盘后 att id 可能变（INSERT OR REPLACE），用返回的新 id 再预览一次
        $('mPrev').classList.remove('on');
        previewAtt(r.att_id || attId);
      };
    });
    body.querySelectorAll('[data-save]').forEach((b) => {
      b.onclick = () => { $('mPrev').classList.remove('on'); openSave(+b.dataset.save); };
    });
  }

  let SAVE_ATT = 0;
  async function openSave(attId) {
    SAVE_ATT = attId;
    $('saveMsg').textContent = '';
    $('saveSub').value = '';
    $('mSave').classList.add('on');
    const r = await jget('/api/fm/roots');
    if (!r || !r.roots) { $('saveRoot').innerHTML = '<option value="">读不到授权目录</option>'; return; }
    $('saveRoot').innerHTML = r.roots.map((x) =>
      `<option value="${esc(x.path)}">${esc(x.name)} · ${esc(x.free_text || '')} 可用</option>`).join('');
  }

  /* ================================================================ 写信 */
  function renderAtts() {
    $('cAttList').innerHTML = ATT_FILES.map((a, i) => `${esc(a.name)} (${fmtSize(a.size)})
      <span style="cursor:pointer;color:var(--bad)" data-attrm="${i}">×</span>`).join(' · ');
    $('cAttList').querySelectorAll('[data-attrm]').forEach((el) => el.onclick = () => {
      ATT_FILES.splice(+el.dataset.attrm, 1);
      renderAtts(); scheduleDraft();
    });
  }

  const ed = () => $('cBody');
  const edText = () => (ed().innerText || '').replace(/\u00a0/g, ' ').trim();
  const edHtml = () => {
    const h = (ed().innerHTML || '').trim();
    return h === '<br>' ? '' : h;
  };

  function setBody(text, html) {
    if (html) { ed().innerHTML = html; return; }
    ed().innerHTML = esc(text || '').replace(/\n/g, '<br>');
  }

  function composeState() {
    return {
      to: ($('cTo').value || '').trim(), cc: ($('cCc').value || '').trim(),
      bcc: ($('cBcc').value || '').trim(), subject: $('cSub').value,
      body: edText(), html: edHtml(),
      account_id: +$('cAcc').value || 0, atts: ATT_FILES,
      in_reply_to: QUOTE.in_reply_to, refs: QUOTE.refs,
    };
  }

  function sigOptions() {
    $('cSig').innerHTML = '<option value="0">不插签名</option>' + SIGS.map((s) =>
      `<option value="${s.id}">${esc(s.name)}${s.is_default ? '（默认）' : ''}</option>`).join('');
    $('cSigHint').textContent = SIGS.length ? '' : '还没有签名，点右上「签名」建一份';
  }

  function insertSig(sid) {
    sid = +sid || 0;
    if (!sid) { $('cSigHint').textContent = ''; return; }
    const s = SIGS.find((x) => x.id === sid);
    if (!s) return;
    // 先撤上一次插入的签名，再放新的：连点两次不会叠成两份
    if (SIG_MARK) {
      const old = ed().querySelector('[data-sig]');
      if (old) old.remove();
    }
    const wrap = document.createElement('div');
    wrap.setAttribute('data-sig', String(sid));
    wrap.style.cssText = 'margin-top:14px;padding-top:10px;border-top:1px solid rgba(150,170,200,.35)';
    wrap.innerHTML = s.html || '';
    ed().appendChild(wrap);
    SIG_MARK = String(sid);
    CUR_SIG = sid;
    $('cSigHint').textContent = '已插入「' + s.name + '」';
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
    setBody(opt.body || '', opt.html || '');
    if (opt.account_id) $('cAcc').value = String(opt.account_id);
    renderAtts(); sigOptions();
    SIG_MARK = '';
    $('cMsg').textContent = '';
    $('cDraftHint').textContent = DRAFTID ? `草稿 #${DRAFTID}` : '未保存的草稿会自动存到「草稿」';
    LAST_DRAFT = '';
    $('mCompose').classList.add('on');
    // 新写信自动带默认签名；回复/转发不动用户已选的
    if (!opt.draft_id && SIG_DEFAULT && !opt.quoted) {
      $('cSig').value = String(SIG_DEFAULT.id);
      insertSig(SIG_DEFAULT.id);
    } else if (opt.draft_id && opt.html) {
      const old = ed().querySelector('[data-sig]');
      if (old) SIG_MARK = old.getAttribute('data-sig') || '';
    }
    setTimeout(() => ed().focus(), 60);
  }

  const composeTo = (to, sub) => openCompose({to: to || '', subject: sub || ''});

  async function openDraft(id) {
    const d = await jget('/api/mail/drafts/' + id);
    if (!d.ok) { toast('草稿读不到', true); return; }
    const dr = d.draft || {};
    openCompose({draft_id: id, to: dr.to || '', cc: dr.cc || '', bcc: dr.bcc || '',
      subject: dr.subject || '', body: dr.body || '', html: dr.html || '', atts: dr.atts || [],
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
    if (!st.body && !st.html) { $('cMsg').className = 'msg bad'; $('cMsg').textContent = '正文是空的'; return; }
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
      DRAFTID = 0; clearTimeout(DRAFT_TIMER);
      await loadFolders();
      if (FKEY === 'sent') loadBox(true);
      setTimeout(() => $('mCompose').classList.remove('on'), 1100);
    }
  }

  /* ---- 富文本工具栏 ---- */
  function initRichToolbar() {
    document.querySelectorAll('.rtbar [data-cmd]').forEach((b) => {
      b.onmousedown = (e) => e.preventDefault();       // 别把选区弄丢
      b.onclick = () => {
        const host = b.closest('.rt').querySelector('.rted');
        host.focus();
        document.execCommand(b.dataset.cmd, false, null);
        if (b.dataset.cmd !== 'insertUnorderedList' && b.dataset.cmd !== 'insertOrderedList') scheduleDraft();
      };
    });
    $('rtQuote').onmousedown = (e) => e.preventDefault();
    $('rtQuote').onclick = () => {
      ed().focus();
      document.execCommand('formatBlock', false, 'blockquote');
    };
    $('rtLink').onmousedown = (e) => e.preventDefault();
    $('rtLink').onclick = () => {
      ed().focus();
      const u = prompt('链接地址（https://…）');
      if (!u) return;
      document.execCommand('createLink', false, u);
    };
    $('rtSize').onmousedown = (e) => e.preventDefault();
    let big = false;
    $('rtSize').onclick = () => {
      ed().focus();
      big = !big;
      ed().style.fontSize = big ? '15px' : '';
      $('rtSize').textContent = big ? '字号：大' : '字号';
    };
  }

  /* ---- 收件人补全 ---- */
  function initSuggest(inputId, sugId) {
    const inp = $(inputId), box = $(sugId);
    let items = [], idx = -1, timer = 0;
    const hide = () => { box.classList.remove('on'); idx = -1; };
    const pick = (it) => {
      const v = (inp.value || '').replace(/[,\s]*$/, '');
      const parts = v.split(/[,;]/).map((x) => x.trim()).filter(Boolean);
      parts.pop();
      parts.push(it.name ? `${it.name} <${it.email}>` : it.email);
      inp.value = parts.join(', ') + ', ';
      hide(); inp.focus(); scheduleDraft();
    };
    const render = () => {
      if (!items.length) { hide(); return; }
      box.innerHTML = items.map((it, i) =>
        `<div class="it ${i === idx ? 'on' : ''}" data-i="${i}"><b>${esc(it.name || it.email)}</b>
          ${it.name ? esc(it.email) : ''}<span>${it.kind === 'contact' ? '联系人' : '来往 ' + it.hits + ' 次'}</span></div>`).join('');
      box.classList.add('on');
      box.querySelectorAll('[data-i]').forEach((el) => el.onmousedown = (e) => {
        e.preventDefault();
        pick(items[+el.dataset.i]);
      });
    };
    inp.oninput = () => {
      clearTimeout(timer);
      const v = (inp.value || '').split(/[,;]/).pop().trim();
      if (v.length < 1) { hide(); return; }
      timer = setTimeout(async () => {
        const r = await jget('/api/mail/suggest?q=' + encodeURIComponent(v) + '&limit=8');
        items = (r && r.items) || [];
        idx = items.length ? 0 : -1;
        render();
      }, 180);
    };
    inp.onkeydown = (e) => {
      if (!box.classList.contains('on')) {
        if (e.key === 'Enter' && inp.id === 'cTo') e.preventDefault();
        return;
      }
      if (e.key === 'ArrowDown') { e.preventDefault(); idx = Math.min(items.length - 1, idx + 1); render(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); idx = Math.max(0, idx - 1); render(); }
      else if (e.key === 'Enter' || e.key === 'Tab') {
        if (idx >= 0) { e.preventDefault(); pick(items[idx]); }
      } else if (e.key === 'Escape') { e.preventDefault(); hide(); }
    };
    inp.onblur = () => setTimeout(hide, 160);
  }

  /* ================================================================ 签名管理 */
  async function loadSigs() {
    const r = await jget('/api/mail/signatures');
    SIGS = (r && r.items) || [];
    SIG_DEFAULT = (r && r.default) || null;
  }

  async function renderSigList() {
    await loadSigs();
    if (!SIGS.length) {
      $('sigList').innerHTML = '<div class="hint">还没有签名。在下面写一份，勾「设为默认」，以后新写的信会自动带上。</div>';
      return;
    }
    $('sigList').innerHTML = SIGS.map((s) => `
      <div class="s">
        <div class="sn">${esc(s.name)}
          ${s.is_default ? '<span class="tag f">默认</span>' : ''}
          <span style="flex:1"></span>
          <button class="btn ghost sm" data-sdef="${s.id}">设为默认</button>
          <button class="btn ghost sm" data-sedit="${s.id}">编辑</button>
          <button class="btn ghost sm" data-sdel="${s.id}">删除</button></div>
        <div class="sx">${esc((s.html || '').replace(/<[^>]+>/g, ' ').slice(0, 160))}</div>
      </div>`).join('');
    $('sigList').querySelectorAll('[data-sdef]').forEach((b) => b.onclick = async () => {
      const s = SIGS.find((x) => x.id === +b.dataset.sdef);
      const r = await jpost('/api/mail/signatures', {id: s.id, name: s.name, html: s.html, is_default: true});
      if (r.ok) { toast('已设为默认签名'); await renderSigList(); }
      else toast('设置失败', true);
    });
    $('sigList').querySelectorAll('[data-sedit]').forEach((b) => b.onclick = () => {
      const s = SIGS.find((x) => x.id === +b.dataset.sedit);
      $('sName').value = s.name; $('sBody').innerHTML = s.html || '';
      $('sDefault').checked = !!s.is_default;
      $('sAdd').dataset.editing = String(s.id);
      $('sMsg').className = 'msg';
      $('sMsg').textContent = '正在编辑「' + s.name + '」，改完点保存';
    });
    $('sigList').querySelectorAll('[data-sdel]').forEach((b) => b.onclick = async () => {
      if (!confirm('删掉这份签名？')) return;
      const r = await fetch('/api/mail/signatures/' + b.dataset.sdel, {method: 'DELETE'}).then((x) => x.json());
      toast(r.ok ? '已删除' : '删除失败', !r.ok);
      await renderSigList();
    });
  }

  /* ================================================================ 规则 */
  async function renderRules() {
    const d = await jget('/api/mail/rules');
    const items = d.items || [];
    if (!items.length) {
      $('ruleList').innerHTML = '<div class="hint">还没有规则。下面填条件与动作，保存后新信进库就会自动套用。</div>';
    } else {
      $('ruleList').innerHTML = items.map((r) => {
        const c = [];
        if (r.cond.from_contains) c.push('发件人含 ' + r.cond.from_contains);
        if (r.cond.subject_contains) c.push('主题含 ' + r.cond.subject_contains);
        if (r.cond.body_contains) c.push('正文含 ' + r.cond.body_contains);
        if (r.cond.has_att) c.push('只对带附件');
        const a = [];
        if (r.act.move_to) a.push('移到 ' + folderName(r.act.move_to));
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
        await renderRules(); await loadFolders(); await loadBox(true);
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

  /* ================================================================ 账号 */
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
        if (r.test.ok) await loadBox(true);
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
      $('read').innerHTML = `<div class="empty">左侧选一封信，正文与附件会显示在这里。<br>
        点上方「收信」从你的邮箱拉取最新邮件，「导入 .eml」可把本地邮件放进来。<br>
        写信支持富文本与签名；列表右键、<a href="javascript:;" id="jumpHelp">快捷键</a>都在。</div>`;
    }
  }

  /* ================================================================ 好友 */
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
        <button class="btn" data-w="${esc(c.email)}">写信</button>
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

  /* ================================================================ 启动 */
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
      await loadSigs();
      sigOptions();
    }
    await loadFolders();
    await loadBox(true);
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

  /* ================================================================ 事件 */
  $('compose').onclick = () => composeTo('', '');
  $('accBtn').onclick = () => { $('mAcc').classList.add('on'); renderAccList(); };
  $('frBtn').onclick = () => { $('mFr').classList.add('on'); renderFriends(); };
  $('ruleBtn').onclick = async () => { $('mRule').classList.add('on'); await renderRules(); };
  $('sigBtn').onclick = async () => { $('mSig').classList.add('on'); await renderSigList(); };
  $('helpBtn').onclick = () => $('mHelp').classList.add('on');
  document.querySelectorAll('[data-close]').forEach((el) =>
    el.onclick = () => el.closest('.modal').classList.remove('on'));
  document.querySelectorAll('.modal').forEach((m) =>
    m.onclick = (e) => { if (e.target === m) m.classList.remove('on'); });

  const bindChip = (id, key) => {
    $(id).onclick = () => {
      FILT[key] = !FILT[key];
      $(id).classList.toggle('on', FILT[key]);
      loadBox(true);
    };
  };
  bindChip('fUnread', 'unread');
  bindChip('fStar', 'starred');
  bindChip('fAtt', 'has_att');
  $('fThread').onclick = () => {
    THREADS = !THREADS;
    $('fThread').classList.toggle('on', THREADS);
    loadBox(true);
  };

  // 排序 / 窗格
  $('sortSel').onchange = () => {
    const v = $('sortSel').value;
    if (v === 'date+asc') { SORT = 'date'; ASC = true; }
    else { SORT = v; ASC = false; }
    loadBox(true);
  };
  $('paneSel').onchange = () => {
    PANE = $('paneSel').value;
    $('mail3').classList.toggle('bottom', PANE === 'bottom');
    try { localStorage.setItem('wb_mail_pane', PANE); } catch (e) {}
  };

  $('ckAll').onclick = () => {
    if ($('ckAll').checked) LIST.forEach((m) => SEL.add(m.id)); else SEL.clear();
    renderList();
  };
  document.querySelectorAll('[data-batch]').forEach((b) => b.onclick = async () => {
    const op = b.dataset.batch;
    if (!SEL.size) { toast('先在列表里勾一封信', true); return; }
    let value = null;
    if (op === 'move') { toast('用右边的下拉选目标文件夹', true); return; }
    if (FKEY === 'trash' && op === 'trash') {
      if (!confirm(`彻底删除选中的 ${SEL.size} 封？删了找不回。`)) return;
      const r = await jpost('/api/mail/msg/batch', {ids: [...SEL], op: 'purge'});
      toast(r.ok ? `已彻底删除 ${r.purged} 封` : '删除失败', !r.ok);
      SEL.clear(); await loadFolders(); await loadBox(true);
      return;
    }
    const r = await jpost('/api/mail/msg/batch', {ids: [...SEL], op, value});
    if (r.ok) {
      const n = r.updated || r.moved || r.trashed || 0;
      toast(`已处理 ${n} 封`);
      SEL.clear();
      await loadFolders();
      await loadBox(true);
    } else toast(r.error || '失败', true);
  });

  // 垃圾箱里再补一个「还原」
  $('batchBar').addEventListener('click', (e) => {
    if (e.target.id !== 'restoreSel') return;
  });
  const origRenderBatch = renderBatch;
  renderBatch = function () {
    origRenderBatch();
    if (FKEY === 'trash' && SEL.size && !$('restoreSel')) {
      const b = document.createElement('button');
      b.className = 'btn sm ghost'; b.id = 'restoreSel'; b.textContent = '还原';
      b.onclick = async () => {
        const r = await jpost('/api/mail/trash/restore', {ids: [...SEL]});
        toast(r.ok ? `已还原 ${r.restored} 封` : '还原失败', !r.ok);
        SEL.clear(); await loadFolders(); await loadBox(true);
      };
      $('batchBar').insertBefore(b, $('moveSel'));
    } else if (FKEY !== 'trash' && $('restoreSel')) {
      $('restoreSel').remove();
    }
  };

  $('moveSel').onchange = async (e) => {
    const key = e.target.value;
    e.target.value = '';
    if (!key || !SEL.size) { if (!SEL.size) toast('先勾选邮件', true); return; }
    const r = await jpost('/api/mail/msg/batch', {ids: [...SEL], op: 'move', value: key});
    if (r.ok) { toast(`已移动 ${r.moved} 封到「${folderName(key)}」`); SEL.clear(); await loadFolders(); await loadBox(true); }
    else toast(r.error || '失败', true);
  };

  $('saveGo').onclick = async () => {
    const root = $('saveRoot').value;
    if (!root) { $('saveMsg').className = 'msg bad'; $('saveMsg').textContent = '没有可选的目录'; return; }
    const sub = ($('saveSub').value || '').trim().replace(/^[\\/]+/, '');
    const dir = sub ? root.replace(/[\\/]+$/, '') + '\\' + sub.replace(/\//g, '\\') : root;
    const b = $('saveGo'); b.disabled = true; b.textContent = '保存中…';
    const r = await jpost('/api/mail/att/' + SAVE_ATT + '/save', {dir});
    b.disabled = false; b.textContent = '存进去';
    $('saveMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('saveMsg').textContent = r.ok
      ? `已存到 ${r.path}（${r.size_text}）`
      : '存失败：' + (r.error || '') + (r.detail ? ' · ' + r.detail : '');
    if (r.ok) { toast('已存到文件'); loadFoldersIfPossible(); }
  };
  let loadFoldersIfPossible = () => {};

  // 导入 .eml
  $('importBtn').onclick = () => $('importFile').click();
  $('importFile').onchange = async () => {
    const files = [...($('importFile').files || [])];
    if (!files.length) return;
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
    await loadBox(true);
  };

  // 写信：附件、草稿、发送、签名
  $('sAdd').onclick = async () => {
    const name = ($('sName').value || '').trim();
    const html = ($('sBody').innerHTML || '').trim();
    if (!name) { $('sMsg').className = 'msg bad'; $('sMsg').textContent = '先给签名起个名字'; return; }
    if (!html) { $('sMsg').className = 'msg bad'; $('sMsg').textContent = '签名内容不能为空'; return; }
    const editing = $('sAdd').dataset.editing;
    const r = await jpost('/api/mail/signatures', {
      id: editing ? +editing : 0, name, html, is_default: $('sDefault').checked});
    $('sMsg').className = 'msg ' + (r.ok ? 'ok' : 'bad');
    $('sMsg').textContent = r.ok ? '签名已保存' : '保存失败：' + (r.error || '');
    if (r.ok) {
      delete $('sAdd').dataset.editing;
      $('sName').value = ''; $('sBody').innerHTML = ''; $('sDefault').checked = false;
      await renderSigList(); sigOptions();
    }
  };
  $('sReset').onclick = () => {
    delete $('sAdd').dataset.editing;
    $('sName').value = ''; $('sBody').innerHTML = ''; $('sDefault').checked = false;
    $('sMsg').textContent = '';
  };
  $('cSig').onchange = () => insertSig($('cSig').value);
  $('cSigIns').onclick = () => insertSig($('cSig').value);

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
    renderAtts(); scheduleDraft();
  };
  ['cCc', 'cBcc', 'cSub'].forEach((id) => { $(id).oninput = scheduleDraft; });
  $('cBody').oninput = scheduleDraft;
  $('cDraft').onclick = () => saveDraft(false);
  $('cSend').onclick = sendMail;
  $('cBody').addEventListener('paste', () => setTimeout(scheduleDraft, 60));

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
    window.__qt = setTimeout(() => { FQ = $('q').value.trim(); loadBox(true); }, 260);
  };

  $('cTo').onkeydown = (e) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === ';') {
      const v = ($('cTo').value || '').trim().replace(/[,;]$/, '');
      if (v && v.indexOf('@') > 0 && !$('cToSug').classList.contains('on')) {
        e.preventDefault();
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
    await renderRules(); await loadFolders(); await loadBox(true);
  };

  // 空态引导里的链接：统一跳对应弹层
  document.addEventListener('click', (e) => {
    const t = e.target;
    if (!t) return;
    if (t.id === 'jumpAcc' || t.id === 'jumpAcc2') { e.preventDefault(); $('accBtn').click(); }
    if (t.id === 'jumpHelp') { e.preventDefault(); $('mHelp').classList.add('on'); }
  });

  /* ---- 快捷键（在输入框里不抢） ---- */
  let KEYCUR = -1;
  document.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    const typing = tag === 'input' || tag === 'textarea' || e.target.isContentEditable;
    const modalOpen = document.querySelector('.modal.on');
    if (typing) {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && $('mCompose').classList.contains('on')) {
        e.preventDefault(); sendMail();
      }
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'n') {
      e.preventDefault(); composeTo('', ''); return;
    }
    if (modalOpen) {
      if (e.key === 'Escape') modalOpen.classList.remove('on');
      return;
    }
    if (e.key === 'F5') { e.preventDefault(); $('sync').click(); return; }
    if (!$('mCompose').classList.contains('on')) {
      const idxOf = () => LIST.findIndex((m) => m.id === (CUR || (KEYCUR >= 0 ? LIST[KEYCUR].id : -1)));
      if (e.key === 'j' || e.key === 'k') {
        e.preventDefault();
        if (!LIST.length) return;
        let i = KEYCUR;
        if (i < 0) i = LIST.findIndex((m) => m.id === CUR);
        i = e.key === 'j' ? Math.min(LIST.length - 1, i + 1) : Math.max(0, i - 1);
        KEYCUR = i;
        if (FKEY !== 'drafts') openMsg(LIST[i].id);
        return;
      }
      if (!CUR) return;
      const k = e.key.toLowerCase();
      if (k === 'r') { e.preventDefault(); replyTo(CUR, 'reply'); }
      else if (k === 'a') { e.preventDefault(); replyTo(CUR, 'reply_all'); }
      else if (k === 'f') { e.preventDefault(); replyTo(CUR, 'forward'); }
      else if (k === 's') {
        e.preventDefault();
        const row = LIST.find((x) => x.id === CUR) || {};
        jpost(`/api/mail/msg/${CUR}/flags`, {starred: !row.starred}, 'PATCH')
          .then(() => { loadFolders(); openMsg(CUR); });
      } else if (k === 'u') {
        e.preventDefault();
        jpost(`/api/mail/msg/${CUR}/flags`, {seen: false}, 'PATCH')
          .then(() => { toast('已标为未读'); loadFolders(); loadBox(true); });
      } else if (e.key === 'Delete') {
        e.preventDefault();
        if (FKEY === 'trash') $('rPurge') && $('rPurge').onclick();
        else $('rTrash') && $('rTrash').onclick();
      }
    }
  });

  /* ---- 起 ---- */
  try {
    const savedPane = localStorage.getItem('wb_mail_pane');
    if (savedPane === 'bottom') { PANE = 'bottom'; $('paneSel').value = 'bottom'; $('mail3').classList.add('bottom'); }
  } catch (e) {}
  loadFoldersIfPossible = loadFolders;
  initRichToolbar();
  initSuggest('cTo', 'cToSug');
  initSuggest('cCc', 'cCcSug');
  bindAtts(0);
  boot();

  window.__mail = {
    get cfg() { return CFG; }, get list() { return LIST; }, get folders() { return FOLDERS; },
    get folder() { return FKEY; }, get sigs() { return SIGS; },
    boot, openMsg, loadBox, loadList, loadFolders, openCompose, insertSig,
    previewAtt, openHeaders, openSave, printMsg, renderSigList, loadSigs,
  };
})();
