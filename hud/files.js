/* R249 · 文件管理器（Windows 资源管理器那套）
 *
 * 这一页只做「管理」：浏览、多选、改名、复制/移动、删除进回收站、上传、下载、打包、
 * 搜索、属性、预览，以及从 FTP / WebDAV 远程位置**复制一份**到本地目录（远程不动）。
 * 单文件的源码编辑仍在 `/api/fs` 那套接口上（编辑器留在副驾与旧入口），这里不重复造。
 *
 * 三条不许破的线：
 *  1. 任何动作都打到 `/api/fm/*`，服务端一律走授权根校验；越界 403 就老实报错。
 *  2. 删除 = 进回收站；页面里没有「彻底删除」。
 *  3. AI 说的话**先出计划，点确认才动**（`/api/fm/ai` → `/api/fm/ai/run`）。
 */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const q0 = new URLSearchParams(location.search);
  if (q0.get('token')) localStorage.setItem('wb_token', q0.get('token'));
  const token = () => localStorage.getItem('wb_token') || '';

  async function api(path, body, opts = {}) {
    const h = {};
    if (body) h['Content-Type'] = 'application/json';
    if (token()) h['Authorization'] = 'Bearer ' + token();
    const r = await fetch(path, {
      method: body ? 'POST' : (opts.method || 'GET'), headers: h,
      body: body ? JSON.stringify(body) : undefined,
    });
    const isJson = (r.headers.get('content-type') || '').includes('json');
    const d = isJson ? await r.json().catch(() => ({})) : await r.blob();
    if (!r.ok) throw new Error((d && d.detail) || (path + ' · ' + r.status));
    return d;
  }

  // ---------------------------------------------------------------- 状态
  const S = {
    mode: 'local',          // local | trash | search
    path: '', parent: null, crumbs: [], entries: [], counts: { dirs: 0, files: 0, bytes: 0 },
    sel: new Set(), anchor: null,
    sort: 'name', asc: true, view: 'list', hidden: false,
    roots: [], conns: [],
    hist: [], hi: -1,
    trash: [], searchHits: [], q: '',
    remote: { on: false, conn: null, path: '', entries: [], sel: new Set() },
    plan: null, clip: null,          // clip = {mode:'copy'|'cut', paths:[]}
  };
  const byPath = (p) => S.entries.find(e => e.path === p);
  const selEntries = () => S.entries.filter(e => S.sel.has(e.path));
  const ICON = { '文件夹': '📁', '图片': '🖼', '视频': '🎬', '音频': '🎵', '文档': '📄', '表格': '📊',
    '幻灯': '📽', '压缩': '🗜', '代码': '🧾', '三维': '🧊', '程序': '⚙' };
  const icon = (e) => e.dir ? '📁' : (ICON[e.kind] || '📄');
  const TEXTY = /\.(md|txt|log|json|ya?ml|ini|toml|csv|tsv|py|js|ts|tsx|jsx|html?|css|scss|sql|sh|ps1|bat|c|h|cpp|java|go|rs|php|vue)$/i;
  const IMG = /\.(png|jpe?g|gif|bmp|webp|svg|ico)$/i;

  // ---------------------------------------------------------------- 小工具
  let toastTimer = null;
  function toast(msg, bad) {
    const t = $('toast');
    t.textContent = msg;
    t.className = 'toast on' + (bad ? ' bad' : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.className = 'toast'; }, bad ? 6000 : 3200);
  }
  function stMsg(msg) { $('stMsg').textContent = msg || '就绪'; }

  function openModal(title, body, foot, wide) {
    const box = $('mbox');
    box.className = 'mbox' + (wide ? ' wide' : '');
    box.innerHTML = `<div class="mhd"><span class="t">${esc(title)}</span>
        <button class="sm ghost" data-x>关闭</button></div>
      <div class="mbody">${body}</div>
      <div class="mfoot">${foot || ''}</div>`;
    box.querySelector('[data-x]').onclick = closeModal;
    $('modal').classList.add('on');
    return box;
  }
  function closeModal() {
    const u = $('modal').dataset.revoke;
    if (u) { URL.revokeObjectURL(u); delete $('modal').dataset.revoke; }
    $('modal').classList.remove('on'); $('mbox').innerHTML = '';
  }

  function ask(title, label, value) {
    return new Promise((resolve) => {
      const box = openModal(title, `<div class="frm"><label>${esc(label)}</label>
        <input id="askIn" value="${esc(value || '')}" /></div>`,
        `<button data-cancel>取消</button><button class="primary" data-ok>确定</button>`, true);
      const inp = box.querySelector('#askIn');
      inp.focus(); inp.select();
      const done = (v) => { closeModal(); resolve(v); };
      box.querySelector('[data-ok]').onclick = () => done(inp.value.trim() || null);
      box.querySelector('[data-cancel]').onclick = () => done(null);
      inp.onkeydown = (e) => { if (e.key === 'Enter') done(inp.value.trim() || null); if (e.key === 'Escape') done(null); };
    });
  }

  function confirmBox(title, html, okLabel) {
    return new Promise((resolve) => {
      const box = openModal(title, html,
        `<button data-cancel>取消</button><button class="primary" data-ok>${esc(okLabel || '确定')}</button>`);
      const done = (v) => { closeModal(); resolve(v); };
      box.querySelector('[data-ok]').onclick = () => done(true);
      box.querySelector('[data-cancel]').onclick = () => done(false);
    });
  }

  function blobDownload(blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
  }

  // ---------------------------------------------------------------- 位置栏
  async function loadRoots() {
    const d = await api('/api/fm/roots');
    S.roots = d.roots || [];
    $('rootsBox').innerHTML = S.roots.map((r, i) => `
      <div class="ti ${i === 0 ? 'on' : ''}" data-root="${esc(r.path)}" title="${esc(r.path)}">
        <span class="ic">💾</span><span class="nm">${esc(r.name)}</span>
        <span class="sub">${esc(r.free_text)} 可用</span></div>`).join('') ||
      '<div class="empty" style="padding:6px 8px">没有可用目录</div>';
    $('rootsBox').querySelectorAll('[data-root]').forEach(el => {
      el.onclick = () => { markTree(el); S.mode = 'local'; load(el.dataset.root); };
    });
    if (S.roots[0]) {
      $('rootPill').textContent = '授权根 ' + S.roots.length + ' 个';
      $('freePill').textContent = S.roots[0].name + ' 可用 ' + S.roots[0].free_text;
    }
    return S.roots;
  }

  async function loadConns() {
    try {
      const d = await api('/api/fm/conns');
      S.conns = d.items || [];
      S.sftpReady = !!d.sftp_ready;
      $('connBox').innerHTML = S.conns.length ? S.conns.map(c => `
        <div class="ti" data-conn="${c.id}" title="${esc(c.proto.toUpperCase() + '://' + c.host)}">
          <span class="ic">${c.proto === 'webdav' ? '🌐' : '🖧'}</span>
          <span class="nm">${esc(c.name)}</span>
          <span class="sub" style="color:${c.last_error ? '#fca5a5' : '#7f92b2'}">${c.last_error ? '连不上' : c.proto.toUpperCase()}</span>
        </div>`).join('') : '<div class="empty" style="padding:6px 8px">还没添加。FTP / WebDAV 连上后可以「导入」文件。</div>';
      $('connBox').querySelectorAll('[data-conn]').forEach(el => {
        el.onclick = () => openRemote(S.conns.find(c => String(c.id) === el.dataset.conn));
      });
    } catch (e) { /* 远程位置不是必须的，失败不吵人 */ }
  }

  function markTree(el) {
    document.querySelectorAll('.ti.on').forEach(x => x.classList.remove('on'));
    if (el) el.classList.add('on');
  }

  // ---------------------------------------------------------------- 浏览
  async function load(path, opts = {}) {
    S.mode = 'local'; $('planBox').hidden = true;
    stMsg('读取中…');
    try {
      const d = await api('/api/fm/list?path=' + encodeURIComponent(path || '') +
        `&sort=${S.sort}&asc=${S.asc}&hidden=${S.hidden ? 1 : 0}`);
      S.path = d.path; S.parent = d.parent; S.crumbs = d.breadcrumbs || [];
      S.entries = d.entries || []; S.counts = d.counts || { dirs: 0, files: 0, bytes: 0 };
      S.sel.clear(); S.anchor = null; S.q = ''; $('qName').value = '';
      if (!opts.noHist) { S.hist = S.hist.slice(0, S.hi + 1); S.hist.push(S.path); S.hi = S.hist.length - 1; }
      renderCrumbs(); render(); stMsg('就绪');
    } catch (e) { stMsg('打不开：' + e.message); toast('打不开目录：' + e.message, true); }
  }

  function renderCrumbs() {
    const box = $('crumbs');
    box.innerHTML = S.crumbs.map((c, i) => `${i ? '<span class="sep">›</span>' : ''}
      <span class="crumb ${i === S.crumbs.length - 1 ? 'last' : ''}" data-p="${esc(c.path)}">${esc(c.name)}</span>`).join('');
    box.querySelectorAll('.crumb').forEach(el => { el.onclick = () => load(el.dataset.p); });
    $('btnBack').disabled = S.hi <= 0;
    $('btnFwd').disabled = S.hi >= S.hist.length - 1;
    $('btnUp').disabled = !S.parent;
  }

  function sortEntries() {
    const dir = S.asc ? 1 : -1;
    const key = { name: e => e.name.toLowerCase(), size: e => e.size, mtime: e => e.mtime,
                  kind: e => (e.kind + e.name).toLowerCase() }[S.sort] || (e => e.name.toLowerCase());
    const dirs = S.entries.filter(e => e.dir).sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0) * dir);
    const files = S.entries.filter(e => !e.dir).sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0) * dir);
    return dirs.concat(files);
  }

  function render() {
    const v = $('view');
    if (S.mode === 'trash') return renderTrash();
    if (S.mode === 'search') return renderSearch();

    let list = sortEntries();
    if (S.q) list = list.filter(e => e.name.toLowerCase().includes(S.q));

    if (S.view === 'grid') {
      v.innerHTML = `<div class="grid">${list.map(e => `
        <div class="cell ${S.sel.has(e.path) ? 'sel' : ''}" data-p="${esc(e.path)}">
          <div class="big">${icon(e)}</div>
          <div class="cn" title="${esc(e.name)}">${esc(e.name)}</div>
          <div class="cs">${e.dir ? '' : esc(e.size_text)}</div>
        </div>`).join('')}</div>` +
        (list.length ? '' : '<div class="empty">这个目录是空的。把文件拖进来就能上传。</div>');
    } else {
      const arrow = (k) => S.sort === k ? `<span class="arw">${S.asc ? '▲' : '▼'}</span>` : '';
      v.innerHTML = `<table class="lst"><thead><tr>
          <th style="width:52%" data-sort="name">名称${arrow('name')}</th>
          <th style="width:16%" data-sort="kind">类型${arrow('kind')}</th>
          <th style="width:12%" data-sort="size">大小${arrow('size')}</th>
          <th style="width:20%" data-sort="mtime">修改时间${arrow('mtime')}</th>
        </tr></thead><tbody>${list.map(e => `
          <tr class="row ${S.sel.has(e.path) ? 'sel' : ''}" data-p="${esc(e.path)}">
            <td><div class="nmcell"><span class="ico">${icon(e)}</span><span class="nm" title="${esc(e.path)}">${esc(e.name)}</span></div></td>
            <td class="dim">${esc(e.kind)}</td>
            <td class="dim">${e.dir ? '—' : esc(e.size_text)}</td>
            <td class="dim">${esc(e.mtime_text)}</td>
          </tr>`).join('')}</tbody></table>` +
        (list.length ? '' : '<div class="empty">这个目录是空的。把文件拖进来就能上传。</div>');
      v.querySelectorAll('th[data-sort]').forEach(th => {
        th.onclick = () => {
          const k = th.dataset.sort;
          if (S.sort === k) S.asc = !S.asc; else { S.sort = k; S.asc = true; }
          render();
        };
      });
    }
    bindRows();
    renderStatus();
  }

  function bindRows() {
    const nodes = [...$('view').querySelectorAll('[data-p]')];
    nodes.forEach(el => {
      const p = el.dataset.p;
      el.onclick = (ev) => { selectOne(p, ev); };
      el.ondblclick = () => openEntry(p);
      el.oncontextmenu = (ev) => {
        ev.preventDefault();
        if (!S.sel.has(p)) selectOne(p, {});
        showMenu(ev.clientX, ev.clientY, false);
      };
    });
    $('view').oncontextmenu = (ev) => {
      if (ev.target.closest('[data-p]')) return;
      ev.preventDefault();
      S.sel.clear(); render();
      showMenu(ev.clientX, ev.clientY, true);
    };
  }

  function selectOne(p, ev) {
    const k = ev.ctrlKey || ev.metaKey;
    if (ev.shiftKey && S.anchor) {
      const order = [...$('view').querySelectorAll('[data-p]')].map(x => x.dataset.p);
      const a = order.indexOf(S.anchor), b = order.indexOf(p);
      if (a >= 0 && b >= 0) {
        S.sel.clear();
        order.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(x => S.sel.add(x));
      }
    } else if (k) {
      if (S.sel.has(p)) S.sel.delete(p); else S.sel.add(p);
      S.anchor = p;
    } else {
      S.sel.clear(); S.sel.add(p); S.anchor = p;
    }
    render();
  }

  function renderStatus() {
    const n = S.sel.size;
    const chosen = selEntries();
    const bytes = chosen.reduce((s, e) => s + (e.dir ? 0 : e.size), 0);
    $('stSel').textContent = n ? `选中 ${n} 项` + (bytes ? ' · ' + fmt(bytes) : '') : '未选中';
    $('stCount').textContent = `共 ${S.counts.dirs} 个文件夹、${S.counts.files} 个文件` +
      (S.counts.bytes ? ' · ' + fmt(S.counts.bytes) : '');
    const one = n === 1 ? chosen[0] : null;
    $('btnRename').disabled = !one;
    $('btnDownload').disabled = n !== 1;
    $('btnZip').disabled = !n;
    $('btnDel').disabled = !n;
    $('btnCopy').disabled = !n;
    $('btnCut').disabled = !n;
    $('btnPaste').disabled = !S.clip;
  }

  function fmt(n) {
    const u = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i === 0 ? n.toFixed(0) : n.toFixed(1)) + ' ' + u[i];
  }

  async function openEntry(p) {
    const e = byPath(p);
    if (!e) return;
    if (e.dir) return load(p);
    preview(p, e);
  }

  // ---------------------------------------------------------------- 右键菜单
  function showMenu(x, y, blank) {
    const m = $('ctx');
    const one = S.sel.size === 1 ? selEntries()[0] : null;
    const canPaste = !!S.clip;
    const items = blank
      ? [['新建文件夹', () => actMkdir()], ['粘贴', () => actPaste(), !canPaste], ['上传文件', () => $('fileInput').click()],
         ['hr'], ['导入服务器文件', () => $('btnAddConn').click()],
         ['统计这个目录占用', () => actStats()], ['刷新', () => reload()]]
      : [['打开', () => openEntry(one ? one.path : [...S.sel][0])],
         ['预览', () => one && !one.dir && preview(one.path, one), !one || one.dir],
         ['下载', () => actDownload(), !one || one.dir],
         ['打包下载（多选）', () => actZip(), !S.sel.size],
         ['hr'],
         ['重命名', () => actRename(), !one],
         ['复制', () => actCopyTo('copy'), !S.sel.size],
         ['剪切', () => actCopyTo('cut'), !S.sel.size],
         ['粘贴到此处', () => actPaste(), blank || !canPaste],
         ['hr'],
         ['属性', () => actProps(), !one],
         ['删除（进回收站）', () => actDelete(), !S.sel.size]];
    m.innerHTML = items.map(([label, fn, off], i) => label === 'hr'
      ? '<div class="hr"></div>'
      : `<div class="it ${off ? 'dis' : ''} ${/删除/.test(label) ? 'danger' : ''}" data-i="${i}">${esc(label)}</div>`).join('');
    m.querySelectorAll('[data-i]').forEach(el => {
      const it = items[+el.dataset.i];
      el.onclick = () => { m.classList.remove('on'); it[1](); };
    });
    m.classList.add('on');
    const r = m.getBoundingClientRect();
    m.style.left = Math.min(x, innerWidth - r.width - 8) + 'px';
    m.style.top = Math.min(y, innerHeight - r.height - 8) + 'px';
  }
  document.addEventListener('click', (e) => { if (!e.target.closest('#ctx')) $('ctx').classList.remove('on'); });
  document.addEventListener('scroll', () => $('ctx').classList.remove('on'), true);

  // ---------------------------------------------------------------- 动作：本地
  async function reload() {
    if (S.mode === 'trash') return loadTrash();
    if (S.mode === 'search') return globalSearch(S.q);
    return load(S.path, { noHist: true });
  }

  async function actMkdir() {
    const name = await ask('新建文件夹', '文件夹名', '新建文件夹');
    if (!name) return;
    try { await api('/api/fm/mkdir', { path: S.path, name }); toast('已建好「' + name + '」'); reload(); }
    catch (e) { toast('新建失败：' + e.message, true); }
  }

  async function actRename() {
    const one = selEntries()[0];
    if (!one) return;
    const name = await ask('重命名', '新名字', one.name);
    if (!name || name === one.name) return;
    try { const d = await api('/api/fm/rename', { path: one.path, name }); toast('已改名为「' + d.name + '」'); reload(); }
    catch (e) { toast('改名失败：' + e.message, true); }
  }

  function actCopyTo(mode) {
    S.clip = { mode, paths: [...S.sel] };
    renderStatus();
    toast(`已${mode === 'copy' ? '复制' : '剪切'} ${S.clip.paths.length} 项，去目标目录点「粘贴」`);
  }

  async function actPaste() {
    if (!S.clip) return;
    const isCut = S.clip.mode === 'cut';
    try {
      const d = await api(isCut ? '/api/fm/move' : '/api/fm/copy',
        { sources: S.clip.paths, dest_dir: S.path, on_conflict: 'rename' });
      const n = (d.copied || d.moved || []).length;
      const bad = (d.failed || []).length;
      toast(`已${isCut ? '移动' : '复制'} ${n} 项` + (bad ? `，${bad} 项失败` : ''), bad > 0);
      if (isCut) S.clip = null;
      reload();
    } catch (e) { toast('粘贴失败：' + e.message, true); }
  }

  async function actDelete() {
    const list = selEntries();
    if (!list.length) return;
    const ok = await confirmBox('删除到回收站',
      `将把 <b>${list.length}</b> 项移入回收站：<br><span class="dim">${list.slice(0, 8).map(e => esc(e.name)).join('、')}${list.length > 8 ? ' …' : ''}</span>
       <p class="dim" style="margin:10px 0 0">回收站里的东西可以原样还原。这里没有「彻底删除」。</p>`, '移入回收站');
    if (!ok) return;
    try {
      const d = await api('/api/fm/delete', { paths: list.map(e => e.path) });
      const okn = (d.deleted || []).length;
      const bad = (d.failed || []).length;
      toast(`已移入回收站 ${okn} 项` + (bad ? `，${bad} 项失败` : ''), bad > 0);
      S.sel.clear(); reload();
    } catch (e) { toast('删除失败：' + e.message, true); }
  }

  async function actDownload() {
    const one = selEntries()[0];
    if (!one || one.dir) return;
    try {
      const blob = await api('/api/fm/download?path=' + encodeURIComponent(one.path));
      blobDownload(blob, one.name);
      toast('开始下载 ' + one.name);
    } catch (e) { toast('下载失败：' + e.message, true); }
  }

  async function actZip() {
    const paths = [...S.sel];
    if (!paths.length) return;
    try {
      const blob = await api('/api/fm/zip', { paths });
      blobDownload(blob, '打包下载.zip');
      toast(`已打包 ${paths.length} 项`);
    } catch (e) { toast('打包失败：' + e.message, true); }
  }

  async function actProps() {
    const one = selEntries()[0];
    if (!one) return;
    const box = openModal('属性 · ' + one.name, '<div class="dim">读取中…</div>', '');
    try {
      const d = await api('/api/fm/stat?path=' + encodeURIComponent(one.path));
      const rows = [['名称', d.name], ['位置', d.path], ['类型', d.dir ? '文件夹' : (d.kind || '')],
        ['大小', d.dir ? (d.deep ? `${d.deep.size_text}${d.deep.partial ? '（下限，未数完）' : ''} · ${d.deep.files} 个文件` : '—') : d.size_text],
        ['修改时间', d.mtime_text], ['只读', d.readonly ? '是' : '否']];
      box.querySelector('.mbody').innerHTML = '<div class="kv">' +
        rows.map(([k, v]) => `<div class="k">${esc(k)}</div><div class="v">${esc(v ?? '—')}</div>`).join('') + '</div>';
    } catch (e) { box.querySelector('.mbody').innerHTML = `<div class="ask">${esc(e.message)}</div>`; }
  }

  async function actStats() {
    const box = openModal('占用统计 · ' + (S.path.split(/[\\/]/).pop() || S.path), '<div class="dim">正在数…</div>', '');
    try {
      const d = await api('/api/fm/stats?path=' + encodeURIComponent(S.path));
      const items = d.items || [];
      box.querySelector('.mbody').innerHTML = items.length
        ? `<p style="margin:0 0 10px">共 <b>${d.files}</b> 个文件、<b>${esc(d.total_text)}</b>（耗时 ${d.seconds}s）</p>
           <table class="lst"><thead><tr><th>类型</th><th>占用</th><th>文件数</th><th>占比</th></tr></thead><tbody>
           ${items.slice(0, 12).map(b => `<tr><td>${esc(b.kind)}</td><td class="dim">${esc(b.text)}</td>
             <td class="dim">${b.files}</td><td class="dim">${b.pct}%</td></tr>`).join('')}</tbody></table>`
        : '<div class="empty">没数到文件。</div>';
    } catch (e) { box.querySelector('.mbody').innerHTML = `<div class="ask">${esc(e.message)}</div>`; }
  }

  // ---------------------------------------------------------------- 预览
  async function preview(path, e) {
    const name = e.name;
    if (IMG.test(name)) {
      try {
        const blob = await api('/api/fm/download?path=' + encodeURIComponent(path));
        const url = URL.createObjectURL(blob);
        $('modal').dataset.revoke = url;
        openModal('预览 · ' + name, `<div class="prev"><img src="${url}" /></div>`, '', true);
      } catch (err) { toast('打不开图片：' + err.message, true); }
      return;
    }
    if (/\.pdf$/i.test(name)) {
      try {
        const blob = await api('/api/fm/download?path=' + encodeURIComponent(path));
        const url = URL.createObjectURL(blob);
        $('modal').dataset.revoke = url;
        openModal('预览 · ' + name, `<div class="prev"><iframe src="${url}"></iframe></div>`, '', true);
      } catch (err) { toast('打不开 PDF：' + err.message, true); }
      return;
    }
    if (TEXTY.test(name)) {
      try {
        const d = await api('/api/fs/read?path=' + encodeURIComponent(path));
        openModal('预览 · ' + name,
          `<div class="prev"><pre>${esc(d.text)}</pre></div>
           ${d.truncated ? '<p class="ask">文件较大，只显示前 512 KB。要改它请到「AI 副驾」里打开路径。</p>' : ''}`, '', true);
      } catch (err) {
        toast(err.message.includes('415') ? '这是二进制文件，用「下载」看' : '读不了：' + err.message, true);
      }
      return;
    }
    const ok = await confirmBox('这个文件不能直接预览',
      `<p>「${esc(name)}」是${esc(e.kind)}类文件，工作台里不内置它的查看器。</p>
       <p class="dim">可以下载到本机用对应软件打开，或看它的属性。</p>`, '下载');
    if (ok) actDownload();
  }

  // ---------------------------------------------------------------- 上传
  async function uploadFiles(files) {
    if (!files || !files.length) return;
    const fd = new FormData();
    [...files].forEach(f => fd.append('files', f, f.name));
    stMsg('上传中…');
    try {
      const h = {};
      if (token()) h['Authorization'] = 'Bearer ' + token();
      const r = await fetch('/api/fm/upload?dest=' + encodeURIComponent(S.path), { method: 'POST', headers: h, body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || ('上传 ' + r.status));
      const okn = (d.items || []).filter(x => x.ok).length;
      const bad = (d.items || []).filter(x => !x.ok);
      toast(`已上传 ${okn} 个文件` + (bad.length ? `，${bad.length} 个失败：${bad[0].error}` : ''), bad.length > 0);
      reload();
    } catch (e) { toast('上传失败：' + e.message, true); stMsg('上传失败'); }
  }

  // ---------------------------------------------------------------- 搜索
  async function globalSearch(kw) {
    if (!kw) return reload();
    S.mode = 'search'; S.q = kw; $('planBox').hidden = true;
    stMsg('正在整棵目录里找…');
    try {
      const d = await api('/api/fm/search?path=' + encodeURIComponent(S.path) + '&q=' + encodeURIComponent(kw));
      S.searchHits = d.hits || [];
      renderSearch();
      stMsg(`找到 ${S.searchHits.length} 个（扫了 ${d.scanned} 个${d.truncated ? '，已截断' : ''}，${d.ms} ms）`);
    } catch (e) { toast('搜索失败：' + e.message, true); }
  }

  function renderSearch() {
    const v = $('view');
    v.innerHTML = S.searchHits.length
      ? `<table class="lst"><thead><tr><th style="width:34%">名称</th><th style="width:44%">位置</th>
           <th style="width:10%">大小</th><th style="width:12%">修改时间</th></tr></thead><tbody>
         ${S.searchHits.map(h => `<tr class="row" data-p="${esc(h.path)}" data-dir="${h.dir}">
           <td><div class="nmcell"><span class="ico">${h.dir ? '📁' : (ICON[h.kind] || '📄')}</span>
             <span class="nm">${esc(h.name)}</span></div></td>
           <td class="dim" title="${esc(h.path)}">${esc(h.rel || h.path)}</td>
           <td class="dim">${h.dir ? '—' : esc(h.size_text)}</td><td class="dim">${esc(h.mtime_text)}</td>
         </tr>`).join('')}</tbody></table>`
      : `<div class="empty">没有名字含「${esc(S.q)}」的条目。<br>
         想换关键词就直接在地址栏右边的搜索框里改了回车。</div>`;
    S.sel.clear();
    bindRows();
    S.entries = S.searchHits.map(h => ({ ...h }));
    $('stSel').textContent = '未选中';
    $('stCount').textContent = `搜索结果 ${S.searchHits.length} 条`;
    $('btnRename').disabled = $('btnDownload').disabled = $('btnZip').disabled = $('btnDel').disabled = true;
  }

  // ---------------------------------------------------------------- 回收站
  async function loadTrash() {
    S.mode = 'trash'; S.sel.clear(); $('planBox').hidden = true;
    markTree($('navTrash'));
    $('crumbs').innerHTML = '<span class="crumb last">回收站</span>';
    $('btnBack').disabled = $('btnFwd').disabled = true; $('btnUp').disabled = true;
    try {
      const d = await api('/api/fm/trash?limit=200');
      S.trash = d.items || [];
      renderTrash();
    } catch (e) { toast('读回收站失败：' + e.message, true); }
  }

  function renderTrash() {
    const v = $('view');
    v.innerHTML = S.trash.length
      ? `<table class="lst"><thead><tr><th style="width:46%">原名</th><th style="width:14%">类型</th>
           <th style="width:24%">删于</th><th style="width:16%"></th></tr></thead><tbody>
         ${S.trash.map(t => `<tr><td><div class="nmcell"><span class="ico">♻</span>
             <span class="nm" title="${esc(t.path)}">${esc(t.path.split(/[\\/]/).pop())}</span></div></td>
           <td class="dim">${t.dir ? '文件夹' : '文件'}</td>
           <td class="dim">${esc(t.created_at || '')}</td>
           <td><button class="sm" data-restore="${t.id}">还原</button></td></tr>`).join('')}
         </tbody></table>`
      : '<div class="empty">回收站是空的。<br>删除的东西会先放这里，可以还原。</div>';
    v.querySelectorAll('[data-restore]').forEach(b => {
      b.onclick = async () => {
        try { await api('/api/fm/restore', { edit_id: +b.dataset.restore }); toast('已还原'); loadTrash(); }
        catch (e) { toast('还原失败：' + e.message, true); }
      };
    });
    $('stCount').textContent = `回收站 ${S.trash.length} 项`;
    $('stSel').textContent = '未选中';
  }

  // ---------------------------------------------------------------- AI 指令
  async function aiPlan() {
    const text = $('aiInput').value.trim();
    if (!text) return toast('先说一句要做什么', true);
    S.sel.clear(); render();               // 出计划前先把手选的东西放下，免得看起来像「已经对选中项动手」
    stMsg('正在解析…');
    try {
      const d = await api('/api/fm/ai', { text, scope: S.path });
      S.plan = d;
      const box = $('planBox');
      box.hidden = false;
      if (!d.ok) {
        box.innerHTML = `<div class="ph">🧭 我没把握直接动文件</div><div class="ask">${esc(d.ask || '')}</div>
          <div style="margin-top:8px"><button class="sm ghost" id="aiClose">收起</button></div>`;
        box.querySelector('#aiClose').onclick = () => { box.hidden = true; };
        stMsg('需要更明确的一句话');
        return;
      }
      box.innerHTML = `<div class="ph">🧭 我准备做这些（还没执行，确认后才动）
          <span style="flex:1"></span>
          <button class="sm" id="aiCancel">取消</button>
          <button class="primary sm" id="aiRun">确认执行</button></div>
        ${d.steps.map((s, i) => `<div class="step"><span class="no">${i + 1}</span>
          <span>${esc(s.label)}</span><span class="ar">${esc(s.action)}</span></div>`).join('')}
        ${d.note ? `<p class="dim" style="margin:8px 0 0;font-size:11.5px">${esc(d.note)}</p>` : ''}`;
      box.querySelector('#aiCancel').onclick = () => { box.hidden = true; stMsg('已取消，什么都没动'); };
      box.querySelector('#aiRun').onclick = () => aiRun();
      stMsg('请确认计划');
    } catch (e) { toast('解析失败：' + e.message, true); stMsg('解析失败'); }
  }

  async function aiRun() {
    if (!S.plan || !S.plan.ok) return;
    try {
      const d = await api('/api/fm/ai/run', { steps: S.plan.steps });
      const steps = $('planBox').querySelectorAll('.step');
      (d.results || []).forEach((r, i) => {
        if (!steps[i]) return;
        const tag = document.createElement('span');
        tag.className = 'res' + (r.ok ? '' : ' bad');
        tag.textContent = r.ok ? '✓ 完成' : '✗ ' + (r.error || '失败');
        steps[i].appendChild(tag);
      });
      const okn = (d.results || []).filter(r => r.ok).length;
      toast(`执行完成 ${okn}/${(d.results || []).length} 步`, !d.ok);
      stMsg(d.ok ? '全部完成' : '有步骤失败，看红色提示');
      await reload();
    } catch (e) { toast('执行失败：' + e.message, true); }
  }

  // ---------------------------------------------------------------- 网络位置（导入）
  async function openRemote(conn) {
    if (!conn) return;
    S.remote.on = true; S.remote.conn = conn; S.remote.sel.clear();
    $('remotePane').hidden = false;
    $('rTitle').textContent = conn.name + ' · ' + conn.proto.toUpperCase();
    $('rPath').value = conn.root_path || '/';
    $('rHint').textContent = '只复制过来：远程那份原地不动，本地同名自动加 (2)';
    await remoteList(conn.root_path || '/');
  }

  async function remoteList(path) {
    const c = S.remote.conn;
    if (!c) return;
    $('rList').innerHTML = '<div class="empty">连接中…</div>';
    try {
      const d = await api(`/api/fm/conns/${c.id}/list?path=` + encodeURIComponent(path || ''));
      S.remote.path = d.path;
      S.remote.entries = d.entries || [];
      S.remote.sel.clear();
      $('rPath').value = d.path;
      renderRemote();
    } catch (e) {
      $('rList').innerHTML = `<div class="empty" style="color:#fca5a5">连不上：${esc(e.message)}<br>
        <span class="dim">检查地址/端口/账号；SFTP 需要本机装 paramiko。</span></div>`;
    }
  }

  function renderRemote() {
    const c = S.remote.conn, list = S.remote.entries;
    $('rList').innerHTML = list.length ? list.map((e, i) => `
      <div class="ritem ${S.remote.sel.has(e.path) ? 'sel' : ''}" data-i="${i}">
        <span>${e.dir ? '📁' : '📄'}</span><span style="overflow:hidden;text-overflow:ellipsis">${esc(e.name)}</span>
        <span class="sz">${e.dir ? '文件夹' : esc(e.size_text || '')}</span></div>`).join('')
      : '<div class="empty">这个远程目录是空的。</div>';
    $('rList').querySelectorAll('[data-i]').forEach(el => {
      const e = list[+el.dataset.i];
      el.onclick = (ev) => {
        if (e.dir) { if (!ev.ctrlKey) return remoteList(e.path); }
        if (S.remote.sel.has(e.path)) S.remote.sel.delete(e.path); else S.remote.sel.add(e.path);
        renderRemote();
      };
      el.ondblclick = () => { if (e.dir) remoteList(e.path); };
    });
    $('rImport').textContent = S.remote.sel.size ? `导入 ${S.remote.sel.size} 项到当前目录` : '导入到当前目录';
    $('rImport').disabled = !S.remote.sel.size;
  }

  async function remoteImport() {
    const c = S.remote.conn;
    if (!c || !S.remote.sel.size) return;
    const ok = await confirmBox('从服务器导入',
      `把 <b>${S.remote.sel.size}</b> 项从 <b>${esc(c.name)}</b> 复制到本机目录：<br>
       <code style="font-size:11.5px;color:#9fd8f5">${esc(S.path)}</code>
       <p class="dim" style="margin:10px 0 0">远程那份不会删、不会改、不会移动；本地同名自动加 (2)。</p>`, '开始导入');
    if (!ok) return;
    $('rHint').textContent = '导入中…（大文件会慢一点）';
    try {
      const d = await api(`/api/fm/conns/${c.id}/pull`, {
        remote_paths: [...S.remote.sel], local_dir: S.path, recurse: $('rRecurse').checked,
      });
      const n = (d.imported || []).length;
      const bad = (d.failed || []).length;
      $('rHint').textContent = `导入 ${n} 个、共 ${d.bytes_text}` + (bad ? `，${bad} 项失败` : '');
      toast(`已导入 ${n} 个文件（${d.bytes_text}）` + (bad ? `，${bad} 项失败` : ''), bad > 0);
      load(S.path, { noHist: true });
    } catch (e) {
      $('rHint').textContent = '导入失败：' + e.message;
      toast('导入失败：' + e.message, true);
    }
  }

  function addConnDialog() {
    const box = openModal('添加服务器（FTP / WebDAV / SFTP）', `
      <div class="frm">
        <label>类型</label>
        <select id="cProto">
          <option value="ftp">FTP（可选 FTPS）</option>
          <option value="webdav">WebDAV（https）</option>
          <option value="sftp">SFTP（需本机装 paramiko）</option>
        </select>
        <label>名字</label><input id="cName" placeholder="例如 老服务器" />
        <label>地址</label><input id="cHost" placeholder="127.0.0.1 或 ftp.example.com" />
        <label>端口</label><input id="cPort" placeholder="留空按类型默认（21 / 443 / 22）" />
        <label>账号</label><input id="cUser" />
        <label>密码</label><input id="cPass" type="password" />
        <label>起始目录</label><input id="cRoot" placeholder="/" />
        <label>选项</label>
        <div style="display:flex;gap:14px;align-items:center;font-size:12.5px;color:#b9cbe2">
          <label><input type="checkbox" id="cTls" style="vertical-align:-2px" /> 加密（FTP 用 FTPS，WebDAV 用 https）</label>
          <label><input type="checkbox" id="cPassive" checked style="vertical-align:-2px" /> 被动模式</label>
        </div>
      </div>
      <p class="dim" style="font-size:11.5px;margin:10px 0 0">
        密码只存本机（加密后入库），不上传任何地方。这一栏只决定「怎么连过去」，不会搬动服务器的文件。</p>`,
      `<button data-cancel>取消</button><button class="primary" data-ok>保存并测连</button>`, true);
    box.querySelector('[data-cancel]').onclick = closeModal;
    box.querySelector('[data-ok]').onclick = async () => {
      const body = {
        proto: box.querySelector('#cProto').value,
        name: box.querySelector('#cName').value.trim(),
        host: box.querySelector('#cHost').value.trim(),
        port: box.querySelector('#cPort').value.trim() || undefined,
        username: box.querySelector('#cUser').value.trim(),
        secret: box.querySelector('#cPass').value,
        root_path: box.querySelector('#cRoot').value.trim() || '/',
        tls: box.querySelector('#cTls').checked,
        passive: box.querySelector('#cPassive').checked,
      };
      if (!body.host) return toast('地址不能为空', true);
      try {
        const d = await api('/api/fm/conns', body);
        closeModal();
        await loadConns();
        const t = await api(`/api/fm/conns/${d.id}/test`);
        toast(t.ok ? `已保存，连通（${t.ms} ms，${t.entries} 个条目）` : '已保存，但连不上：' + t.error, !t.ok);
      } catch (e) { toast('保存失败：' + e.message, true); }
    };
  }

  // ---------------------------------------------------------------- 事件绑定
  function bind() {
    $('btnRefresh').onclick = () => reload();
    $('btnBack').onclick = () => { if (S.hi > 0) { S.hi--; load(S.hist[S.hi], { noHist: true }); } };
    $('btnFwd').onclick = () => { if (S.hi < S.hist.length - 1) { S.hi++; load(S.hist[S.hi], { noHist: true }); } };
    $('btnUp').onclick = () => { if (S.parent) load(S.parent); };
    $('btnMkdir').onclick = actMkdir;
    $('btnRename').onclick = actRename;
    $('btnDel').onclick = actDelete;
    $('btnDownload').onclick = actDownload;
    $('btnZip').onclick = actZip;
    $('btnCopy').onclick = () => actCopyTo('copy');
    $('btnCut').onclick = () => actCopyTo('cut');
    $('btnPaste').onclick = actPaste;
    $('btnUpload').onclick = () => $('fileInput').click();
    $('fileInput').onchange = (e) => { uploadFiles(e.target.files); e.target.value = ''; };
    $('btnViewList').onclick = () => { S.view = 'list'; render(); };
    $('btnViewGrid').onclick = () => { S.view = 'grid'; render(); };
    $('navTrash').onclick = loadTrash;
    $('btnAiPlan').onclick = aiPlan;
    $('aiInput').onkeydown = (e) => { if (e.key === 'Enter') aiPlan(); };
    $('btnAddConn').onclick = addConnDialog;
    $('rClose').onclick = () => { $('remotePane').hidden = true; S.remote.on = false; };
    $('rGo').onclick = () => remoteList($('rPath').value.trim());
    $('rPath').onkeydown = (e) => { if (e.key === 'Enter') remoteList($('rPath').value.trim()); };
    $('rTest').onclick = async () => {
      const c = S.remote.conn; if (!c) return;
      const t = await api(`/api/fm/conns/${c.id}/test`);
      toast(t.ok ? `连通（${t.ms} ms，${t.entries} 个条目）` : '连不上：' + t.error, !t.ok);
      loadConns();
    };
    $('rImport').onclick = remoteImport;
    $('qName').oninput = (e) => {
      if (S.mode === 'search' || S.mode === 'trash') return;
      S.q = e.target.value.trim().toLowerCase();
      render();
    };
    $('qName').onkeydown = (e) => {
      if (e.key === 'Enter') { const kw = $('qName').value.trim(); if (kw) globalSearch(kw); }
      if (e.key === 'Escape') { $('qName').value = ''; S.q = ''; load(S.path, { noHist: true }); }
    };
    // 拖拽上传
    const view = $('view');
    view.ondragover = (e) => { e.preventDefault(); view.classList.add('drop'); };
    view.ondragleave = () => view.classList.remove('drop');
    view.ondrop = (e) => {
      e.preventDefault(); view.classList.remove('drop');
      if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
    };
    document.addEventListener('mousedown', (e) => { if ($('modal').classList.contains('on') && e.target.id === 'modal') closeModal(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { closeModal(); $('ctx').classList.remove('on'); }
      if ($('modal').classList.contains('on')) return;
      if (e.key === 'F2' && S.sel.size === 1) { e.preventDefault(); actRename(); }
      if (e.key === 'Delete' && S.sel.size) { e.preventDefault(); actDelete(); }
      if (e.key === 'F5') { e.preventDefault(); reload(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
        e.preventDefault();
        S.entries.forEach(en => S.sel.add(en.path)); render();
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'c' && S.sel.size) actCopyTo('copy');
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'x' && S.sel.size) actCopyTo('cut');
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v') actPaste();
    });
  }

  // ---------------------------------------------------------------- 启动
  (async () => {
    bind();
    try {
      await loadRoots();
      await loadConns();
      const want = q0.get('path');           // 副驾/引用带过来的绝对路径
      await load(want || (S.roots[0] && S.roots[0].path) || '');
    } catch (e) {
      stMsg('引擎离线：' + e.message);
      toast('连不上后端：' + e.message, true);
    }
  })();

  // 自检钩子（截图脚本用，别在 UI 里暴露）
  window.__fm = {
    state: () => ({ mode: S.mode, path: S.path, entries: S.entries.length, sel: [...S.sel],
                    view: S.view, plan: S.plan }),
    load, loadTrash, loadRoots, loadConns, globalSearch, aiPlan, aiRun, openRemote,
    select: (p) => { S.sel.clear(); S.sel.add(p); render(); },
    clearSel: () => { S.sel.clear(); render(); },
    setView: (v) => { S.view = v; render(); },
    uploadFiles,
  };
})();
