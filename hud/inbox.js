/* 收件箱（R174）。后端已有 /api/inbox/list 与 /api/inbox/{id}，这里只做展示，
 * 空列表时如实说「还没有抓取内容」，不造假数据。 */
const token = () => localStorage.getItem('wb_token') || '';
const $ = (id) => document.getElementById(id);
const j = (u) => fetch(u, {headers: {Authorization: 'Bearer ' + token()}})
  .then(r => r.ok ? r.json() : null).catch(() => null);
const esc = (t) => String(t == null ? '' : t)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

function rowsOf(x) {
  if (!x) return [];
  if (Array.isArray(x)) return x;
  return x.items || x.captures || x.rows || x.data || [];
}

(async () => {
  const res = await j('/api/inbox/list');
  const rows = rowsOf(res);
  $('cnt').textContent = rows.length ? ('共 ' + rows.length + ' 条') : '还没有抓取内容';
  const list = $('list');
  if (!rows.length) {
    list.innerHTML = '<div class="empty">收件箱是空的。<br>在副驾里用「抓取」入口扔进来的内容会出现在这儿。</div>';
    return;
  }
  list.innerHTML = rows.map((r, i) => {
    const title = r.title || r.url || r.name || ('条目 ' + (i + 1));
    const when = (r.created_at || r.time || '').toString().slice(0, 16).replace('T', ' ');
    const cid = r.id || r.capture_id || '';
    return '<div class="cap" data-id="' + esc(cid) + '" data-i="' + i + '">' +
      '<b>' + esc(title) + '</b><span>' + esc(when || (r.source || '')) + '</span></div>';
  }).join('');

  list.querySelectorAll('.cap').forEach((el) => {
    el.onclick = async () => {
      list.querySelectorAll('.cap').forEach(x => x.classList.remove('on'));
      el.classList.add('on');
      const i = +el.dataset.i;
      const cid = el.dataset.id;
      let text = '';
      if (cid) {
        const d = await j('/api/inbox/' + encodeURIComponent(cid));
        text = (d && (d.text || d.content || d.body)) || JSON.stringify(d, null, 2);
      }
      if (!text) {
        const r = rows[i] || {};
        text = r.text || r.content || r.summary || JSON.stringify(r, null, 2);
      }
      $('detailBody').className = 'detail';
      $('detailBody').textContent = text || '（这条没有正文）';
    };
  });
  if (list.firstElementChild) list.firstElementChild.click();
})();
