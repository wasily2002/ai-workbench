/* 工作台共用 Markdown 渲染器（不引 CDN：断网、内网、离线都还要能读）
 *
 * 为什么单独一份：副驾（copilot.html）早就有一份渲染器，但首页对话（composer.js）
 * 直接把流式文本塞进 textContent，于是模型答里的 **要点** / 列表 / 表格 全是裸星号和竖线。
 * R260 起首页对话按豆包的样子排版（助手侧无气泡、正文按 Markdown 排），
 * 渲染器抽到这里，谁要用就 <script src="/hud/md.js"> 然后 window.WBMD.render(src)。
 */
(function () {
  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function inline(t) {
    let s = esc(t);
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noreferrer noopener">$1</a>');
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?![*\w])/g, '$1<em>$2</em>');
    // 工作台内路径（/hud/xxx.html…）直接可点，省得复制到地址栏
    s = s.replace(/(^|[^A-Za-z0-9_\/])(\/hud\/[^\s<)）"']+)/g,
      '$1<a href="$2">$2</a>');
    return s;
  }

  function codeBlock(code, lang) {
    return `<div class="code"><div class="ch"><span>${esc(lang || 'text')}</span><span class="sp"></span>` +
      `<b data-copy="1">复制</b></div><pre><code>${esc(code)}</code></pre></div>`;
  }

  const BLOCK = /^(\s*$|```|#{1,6}\s|>\s?|---+\s*$|\s*[-*+]\s+|\s*\d+[.)]\s+|\s*\|)/;
  const isTableRow = (ln) => /^\s*\|.*\|\s*$/.test(ln);
  const isTableSep = (ln) => /^\s*\|(\s*:?-{2,}:?\s*\|)+\s*$/.test(ln);
  const cellsOf = (ln) => ln.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());

  function tableHtml(rows) {
    const head = cellsOf(rows[0]);
    const body = rows.slice(1).map(cellsOf);
    return '<div class="tblwrap"><table class="md-tbl"><thead><tr>' +
      head.map(c => `<th>${inline(c)}</th>`).join('') + '</tr></thead><tbody>' +
      body.map(r => '<tr>' + r.map(c => `<td>${inline(c)}</td>`).join('') + '</tr>').join('') +
      '</tbody></table></div>';
  }

  function render(src) {
    const lines = String(src ?? '').split('\n');
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const ln = lines[i];
      if (/^\s*$/.test(ln)) { i++; continue; }
      if (/^```/.test(ln)) {
        const lang = ln.slice(3).trim();
        const buf = []; i++;
        while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i++; }
        i++;
        out.push(codeBlock(buf.join('\n'), lang));
        continue;
      }
      let m;
      if (isTableRow(ln) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        const rows = [ln]; i += 2;
        while (i < lines.length && isTableRow(lines[i])) { rows.push(lines[i]); i++; }
        out.push(tableHtml(rows)); continue;
      }
      if ((m = ln.match(/^(#{1,6})\s+(.*)$/))) {
        const lv = Math.min(6, m[1].length + 2);
        out.push(`<h${lv}>${inline(m[2])}</h${lv}>`); i++; continue;
      }
      if (/^\s*---+\s*$/.test(ln)) { out.push('<hr>'); i++; continue; }
      if (/^>\s?/.test(ln)) {
        const buf = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^>\s?/, '')); i++; }
        out.push(`<blockquote>${buf.map(inline).join('<br>')}</blockquote>`); continue;
      }
      if (/^\s*[-*+]\s+/.test(ln)) {
        const buf = [];
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          buf.push(lines[i].replace(/^\s*[-*+]\s+/, '')); i++;
        }
        out.push('<ul>' + buf.map(x => `<li>${inline(x)}</li>`).join('') + '</ul>'); continue;
      }
      if (/^\s*\d+[.)]\s+/.test(ln)) {
        const buf = [];
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          buf.push(lines[i].replace(/^\s*\d+[.)]\s+/, '')); i++;
        }
        out.push('<ol>' + buf.map(x => `<li>${inline(x)}</li>`).join('') + '</ol>'); continue;
      }
      const buf = [];
      while (i < lines.length && !BLOCK.test(lines[i])) { buf.push(lines[i]); i++; }
      if (buf.length) out.push('<p>' + buf.map(inline).join('<br>') + '</p>');
    }
    return out.join('');
  }

  window.WBMD = { render, inline, esc };
})();
