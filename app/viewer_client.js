/* 查看器插件的客户端渲染器（view.pdf / view.image / view.text / view.sheet / view.office / view.media）
 *
 * 约定：插件清单里 `viewer.mode` 决定用哪个渲染函数；前端只调用
 *   WBViewer.mount(el, {mode, rawUrl, downloadUrl, title, fileId})
 * 不关心具体格式。新增查看器只要在后端加一条能力声明 + 在这里加一个 mode。
 */
(function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* 原文件接口要鉴权（Bearer + 租户），而 <img>/<video>/<iframe> 不能自带请求头，
   * 所以统一用 fetch 拿 blob 再转 objectURL —— 这样私有文件不会因为"拿不到
   * Authorization"而显示成一张破图。 */
  function authHeaders() {
    const out = {};
    try {
      const t = localStorage.getItem("wb_token");
      if (t) out["Authorization"] = "Bearer " + t;
      const ten = localStorage.getItem("wb_tenant");
      if (ten) out["X-Tenant-Id"] = ten;
      const lan = localStorage.getItem("wb_lan_token");
      if (lan) out["X-LAN-Token"] = lan;
    } catch (e) { /* 隐私模式等 */ }
    return out;
  }

  async function authFetch(url) {
    const r = await fetch(url, { headers: authHeaders() });
    if (!r.ok) throw new Error("读取失败：" + r.status);
    return r;
  }

  async function objectUrl(el, url) {
    const blob = await (await authFetch(url)).blob();
    const obj = URL.createObjectURL(blob);
    (el.__revoke = el.__revoke || []).push(obj);
    return obj;
  }

  function header(plan) {
    return `<div class="vw-head">
      <div><b>${esc(plan.title || "")}</b>
        <span class="vw-chip">${esc(plan.pluginName || plan.mode)}</span></div>
      <div class="vw-actions">
        <a href="${esc(plan.downloadUrl)}" download>下载</a>
        <button type="button" class="vw-close">关闭</button>
      </div></div>`;
  }

  const renderers = {
    async text(el, plan) {
      const r = await authFetch(plan.rawUrl);
      const text = await r.text();
      const lines = text.split("\n");
      el.innerHTML = header(plan) + `<div class="vw-body vw-code">
        <pre><code>${lines.map((l, i) =>
          `<span class="ln">${i + 1}</span>${esc(l)}`).join("\n")}</code></pre>
        <div class="vw-foot">${lines.length} 行 · UTF-8 · 由 view.text 渲染</div></div>`;
    },

    async image(el, plan) {
      const src = await objectUrl(el, plan.rawUrl);
      el.innerHTML = header(plan) + `<div class="vw-body vw-img">
        <img src="${esc(src)}" alt="${esc(plan.title)}">
        <div class="vw-foot">${esc(plan.mime || "图片")} · 由 view.image 渲染</div></div>`;
    },

    async media(el, plan) {
      const isAudio = (plan.mime || "").startsWith("audio/");
      const src = await objectUrl(el, plan.rawUrl);
      el.innerHTML = header(plan) + `<div class="vw-body vw-media">
        <${isAudio ? "audio" : "video"} controls src="${esc(src)}"></${isAudio ? "audio" : "video"}></div>`;
    },

    async embed(el, plan) {
      const src = await objectUrl(el, plan.rawUrl);
      el.innerHTML = header(plan) + `<div class="vw-body vw-embed">
        <iframe src="${esc(src)}" title="${esc(plan.title)}"></iframe></div>`;
    },

    async sheet(el, plan) {
      const r = await authFetch(plan.rawUrl);
      const text = await r.text();
      const sep = plan.title && /\.tsv$/i.test(plan.title) ? "\t" : ",";
      const rows = parseDelimited(text, sep).slice(0, 200);
      el.innerHTML = header(plan) + `<div class="vw-body vw-sheet">
        <table>${rows.map((cells, i) => `<tr>${cells.map((c) =>
          `<${i === 0 ? "th" : "td"}>${esc(c)}</${i === 0 ? "th" : "td"}>`).join("")}</tr>`).join("")}</table>
        <div class="vw-foot">显示前 ${rows.length} 行 · 由 view.sheet 渲染</div></div>`;
    },

    async office(el, plan) {
      // Office 版式不在浏览器还原，改为展示服务端抽取的正文（分块索引）
      const r = await authFetch(`/api/files/${plan.fileId}/text?limit=200000`);
      const data = await r.json();
      el.innerHTML = header(plan) + `<div class="vw-body vw-code">
        <pre><code>${esc(data.text || "（未抽取到正文）")}</code></pre>
        <div class="vw-foot">正文由服务端解析（${data.chunks || 0} 个分块）· 版式请下载原文件查看</div></div>`;
    },
  };

  function parseDelimited(text, sep) {
    const out = [];
    let row = [], cell = "", q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) {
        if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; }
        else if (ch === '"') q = false;
        else cell += ch;
      } else if (ch === '"') q = true;
      else if (ch === sep) { row.push(cell); cell = ""; }
      else if (ch === "\n") { row.push(cell); out.push(row); row = []; cell = ""; }
      else if (ch !== "\r") cell += ch;
    }
    if (cell || row.length) { row.push(cell); out.push(row); }
    return out;
  }

  window.WBViewer = {
    async mount(el, plan) {
      const fn = renderers[plan.mode] || renderers.text;
      try {
        await fn(el, plan);
      } catch (e) {
        el.innerHTML = header(plan) + `<div class="vw-body vw-error">
          ${esc(e.message || "渲染失败")}<br><a href="${esc(plan.rawUrl)}" download>直接下载原文件</a></div>`;
      }
      const btn = el.querySelector(".vw-close");
      if (btn && plan.onClose) btn.onclick = () => {
        (el.__revoke || []).forEach((u) => { try { URL.revokeObjectURL(u); } catch (e) { } });
        el.__revoke = [];
        plan.onClose();
      };
      return el;
    },
  };
})();
