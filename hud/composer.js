/* R174：豆包式多功能输入框。
 *
 * 用户要求「ai 的输入框要和豆包一样，可以输入的内容按照豆包来做」。豆包输入框的实质是：
 *   ＋ 附件 ／ 「/」命令 ／ 「@」引用 ／ 模型选择 ／ 深度思考开关 ／ Enter 发送、Shift+Enter 换行 ／ 流式回答 ／ 停止
 * 这里每一项都接到真实后端，不空转：
 *   POST /api/ai/sessions            建会话
 *   POST /api/ai/sessions/{id}/stream  SSE 流式一轮
 *   POST /api/ai/upload              附件
 *   GET  /api/ai/models              模型列表
 *
 * 用法：页面里放一个容器，然后
 *   WBComposer.mount(el, {placeholder: '...', thread: el2, compact: false})
 * thread 给一个元素就渲染对话流；不给就只发出、把回答交给 onReply 回调。
 */
(function () {
  'use strict';
  if (window.WBComposer) return;

  const tok = () => localStorage.getItem('wb_token') || '';
  const auth = () => {
    const t = tok();
    return t ? {'Authorization': 'Bearer ' + t} : {};
  };
  const esc = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  const CSS = `
  .wbc{--b:#2f6bff;--ln:rgba(96,165,250,.22);--ink:#eaf1ff;--ink2:#93a4c4;
    position:relative;background:rgba(14,20,34,.92);border:1px solid var(--ln);
    border-radius:16px;padding:10px 12px 8px;backdrop-filter:blur(8px);
    box-shadow:0 10px 30px rgba(0,0,0,.34);font-family:"Noto Sans SC",system-ui,sans-serif}
  .wbc.focus{border-color:rgba(47,107,255,.66)}
  .wbc textarea{width:100%;min-height:44px;max-height:200px;resize:none;border:0;outline:0;
    background:transparent;color:var(--ink);font:400 13.5px/1.55 "Noto Sans SC",system-ui,sans-serif}
  .wbc textarea::placeholder{color:#6d7d99}
  .wbc .chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}
  .wbc .chip{display:inline-flex;align-items:center;gap:5px;height:24px;padding:0 8px;border-radius:7px;
    background:rgba(47,107,255,.16);border:1px solid rgba(47,107,255,.34);color:#cfe0ff;font-size:11px}
  .wbc .chip b{font-weight:500;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .wbc .chip i{cursor:pointer;font-style:normal;color:#93a4c4}
  .wbc .bar{display:flex;align-items:center;gap:6px;margin-top:4px}
  .wbc .tb{height:28px;min-width:28px;padding:0 8px;border-radius:8px;border:1px solid transparent;
    background:transparent;color:var(--ink2);font:inherit;font-size:12px;cursor:pointer;display:inline-flex;
    align-items:center;gap:5px}
  .wbc .tb:hover{background:rgba(96,165,250,.12);color:#fff}
  .wbc .tb.on{background:rgba(47,107,255,.20);border-color:rgba(47,107,255,.42);color:#fff}
  .wbc .tb svg{width:15px;height:15px;fill:currentColor}
  .wbc .grow{flex:1}
  .wbc select{height:28px;border-radius:8px;border:1px solid var(--ln);background:rgba(10,16,30,.9);
    color:var(--ink2);font:inherit;font-size:11.5px;padding:0 6px;max-width:190px}
  .wbc .send{width:34px;height:34px;border-radius:50%;border:0;background:var(--b);color:#fff;
    font-size:16px;cursor:pointer;display:flex;align-items:center;justify-content:center}
  .wbc .send:disabled{background:rgba(96,120,170,.4);cursor:not-allowed}
  .wbc .send.stop{background:#e5484d}
  .wbc .pop{position:absolute;left:10px;bottom:calc(100% + 8px);min-width:260px;max-height:300px;
    overflow:auto;background:#0d1526;border:1px solid var(--ln);border-radius:12px;padding:6px;
    box-shadow:0 18px 40px rgba(0,0,0,.5);display:none;z-index:60}
  .wbc .pop.on{display:block}
  .wbc .pop .h{font-size:10.5px;color:#6d7d99;padding:6px 8px}
  .wbc .pop .it{padding:7px 8px;border-radius:8px;cursor:pointer;display:flex;gap:8px;align-items:baseline}
  .wbc .pop .it:hover,.wbc .pop .it.on{background:rgba(47,107,255,.18)}
  .wbc .pop .it b{font-weight:500;color:var(--ink);font-size:12.5px}
  .wbc .pop .it span{color:var(--ink2);font-size:11px}
  .wbc .hint{font-size:10.5px;color:#6d7d99;margin-top:4px}

  /* 对话流按豆包的样子排：
     助手侧**没有气泡**——正文直接排在页面上、占满栏宽、按 Markdown 渲染（标题/列表/表格/代码）；
     只有用户侧是气泡，右对齐。之前两侧都套气泡，样式也把 ** 星号原样露出来。 */
  .wbt{display:flex;flex-direction:column;gap:0}
  .wbt .m{position:relative;word-break:break-word;
    font-family:"Noto Sans SC",system-ui,sans-serif}
  .wbt .m.u{align-self:flex-end;max-width:76%;margin:14px 0 10px;padding:9px 13px;
    border-radius:14px 14px 4px 14px;background:#1b2a44;color:#eef4ff;
    font:400 13.5px/1.72 "Noto Sans SC",sans-serif;white-space:pre-wrap}
  .wbt .m.a{align-self:stretch;max-width:none;margin:6px 0 4px;padding:0;
    background:transparent;border:0;color:#e6eefc;font:400 13.5px/1.78 "Noto Sans SC",sans-serif}
  .wbt .m.a .md > :first-child{margin-top:0}
  .wbt .m.a .md p{margin:0 0 10px}
  .wbt .m.a .md p:last-child{margin-bottom:0}
  .wbt .m.a .md h3,.wbt .m.a .md h4,.wbt .m.a .md h5,.wbt .m.a .md h6{
    margin:14px 0 8px;font-weight:600;line-height:1.45}
  .wbt .m.a .md h3{font-size:16px}.wbt .m.a .md h4{font-size:14.5px}
  .wbt .m.a .md h5,.wbt .m.a .md h6{font-size:13.5px}
  .wbt .m.a .md ul,.wbt .m.a .md ol{margin:0 0 10px;padding-left:22px}
  .wbt .m.a .md li{margin:3px 0}
  .wbt .m.a .md strong{color:#f3f8ff;font-weight:600}
  .wbt .m.a .md em{color:#cfe0f7}
  .wbt .m.a .md a{color:#8ab4ff}
  .wbt .m.a .md code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px;
    background:rgba(96,165,250,.14);padding:1px 5px;border-radius:5px}
  .wbt .m.a .md hr{border:0;border-top:1px solid rgba(96,165,250,.18);margin:14px 0}
  .wbt .m.a .md blockquote{margin:0 0 10px;padding:4px 12px;
    border-left:2px solid rgba(96,165,250,.42);color:#b6cbe6}
  .wbt .m.a .md .code{margin:10px 0;border:1px solid rgba(96,165,250,.2);border-radius:10px;
    overflow:hidden;background:#070d18}
  .wbt .m.a .md .code .ch{display:flex;align-items:center;gap:8px;padding:6px 10px;
    border-bottom:1px solid rgba(96,165,250,.2);font-size:11.5px;color:#7b8aa6}
  .wbt .m.a .md .code .ch .sp{flex:1}
  .wbt .m.a .md .code .ch b{font-weight:400;cursor:pointer}
  .wbt .m.a .md .code .ch b:hover{color:#bfd8ff}
  .wbt .m.a .md .code pre{margin:0;padding:10px 12px;overflow:auto;
    font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px;
    line-height:1.62;color:#cfe0f7}
  .wbt .m.a .md .tblwrap{overflow:auto;margin:0 0 10px}
  .wbt .m.a .md table{border-collapse:collapse;font-size:12.5px}
  .wbt .m.a .md th,.wbt .m.a .md td{border:1px solid rgba(96,165,250,.2);
    padding:5px 9px;text-align:left}
  .wbt .m.a .md th{background:rgba(96,165,250,.10);font-weight:600}
  /* 还在生成：空正文时给一根闪的光标，别让人以为卡住 */
  .wbt .m.a .md:empty::after{content:'';display:inline-block;width:7px;height:14px;
    vertical-align:-2px;background:#8ab4ff;animation:wbcBlink 1s steps(2) infinite}
  @keyframes wbcBlink{50%{opacity:0}}
  /* 悬停才出现的小工具：复制。豆包也是悬停才显 */
  .wbt .ops{display:flex;gap:12px;margin-top:8px;min-height:16px;opacity:0;transition:opacity .15s}
  .wbt .m.a:hover .ops,.wbt .m.a.busy .ops{opacity:1}
  .wbt .ops b{font-weight:400;color:#6b7a94;font-size:11.5px;cursor:pointer}
  .wbt .ops b:hover{color:#bfd8ff}
  .wbt .m .st{display:block;color:#6b7a94;font-size:11px;margin-top:4px}
  .wbt .m.err .md{color:#ffc9cb}
  `;

  let seq = 0;

  function mount(el, opt) {
    opt = opt || {};
    if (!el) return null;
    if (!document.getElementById('wbcCss')) {
      const st = document.createElement('style');
      st.id = 'wbcCss'; st.textContent = CSS;
      document.head.appendChild(st);
    }

    const id = 'wbc' + (++seq);
    el.classList.add('wbc');
    el.innerHTML =
      '<div class="chips" data-r="chips" style="display:none"></div>' +
      '<textarea rows="1" data-r="ta" placeholder="' + esc(opt.placeholder || '给 AI 说点什么…  Enter 发送，Shift+Enter 换行') + '"></textarea>' +
      '<div class="bar">' +
        '<button class="tb" data-r="plus" title="添加附件（本地文件）">' +
          '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/></svg>' +
        '</button>' +
        '<button class="tb" data-r="slash" title="斜杠命令">/</button>' +
        '<button class="tb" data-r="at" title="引用">@</button>' +
        '<button class="tb" data-r="deep" title="让模型想久一点再答">深想</button>' +
        '<span class="grow"></span>' +
        '<select data-r="model" title="本次会话使用的模型"></select>' +
        '<button class="send" data-r="send" title="发送（Enter）">↑</button>' +
      '</div>' +
      '<div class="pop" data-r="pop"></div>';

    const q = (k) => el.querySelector('[data-r="' + k + '"]');
    const ta = q('ta'), pop = q('pop'), chips = q('chips'), send = q('send');
    const modelSel = q('model');
    let files = [], deep = false, sid = 0, ctrl = null, cmdMode = null;

    const thread = opt.thread || null;
    if (thread) thread.classList.add('wbt');

    if (opt.value) ta.value = opt.value;

    function grow() {
      ta.style.height = 'auto';
      ta.style.height = Math.min(200, ta.scrollHeight) + 'px';
    }
    ta.addEventListener('input', () => {
      grow();
      const v = ta.value;
      const at = v.lastIndexOf('/');
      const at2 = v.lastIndexOf('@');
      if (at >= 0 && at === v.length - 1) openPop('slash');
      else if (at2 >= 0 && at2 === v.length - 1) openPop('at');
      else if (cmdMode) { closePop(); }
    });
    ta.addEventListener('focus', () => el.classList.add('focus'));
    ta.addEventListener('blur', () => el.classList.remove('focus'));
    ta.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (pop.classList.contains('on')) { const f = pop.querySelector('.it.on') || pop.querySelector('.it'); if (f) f.click(); return; }
        fire();
      }
      if (e.key === 'Escape') closePop();
    });

    /* ---------- 弹层 ---------- */
    function openPop(kind, list) {
      cmdMode = kind;
      let rows = list;
      if (!rows) {
        if (kind === 'slash') {
          rows = [
            ['/新建', '开一个干净的会话', () => { sid = 0; toast('已开新会话'); }],
            ['/清空', '清空下方对话流', () => { if (thread) thread.innerHTML = ''; toast('已清空'); }],
            ['/模型', '选择模型', () => { modelSel.focus(); }],
            ['/深想', '切换深度思考', () => { setDeep(!deep); }],
            ['/主页', '跳到工作台主页设置', () => { location.href = '/hud/settings.html'; }],
            ['/建模', '打开对话式三维建模', () => { location.href = '/hud/model3d.html'; }],
            ['/世界', '进入 3D 世界', () => {
              // R241：世界在工作台内容区里开，不整页跳走、也不落到浏览器新窗口
              if (window.WBWin && WBWin.openWorld) WBWin.openWorld('/hud/universe3d.html?enter=1', '三维世界');
              else location.href = '/hud/universe3d.html?enter=1';
            }],
          ];
        } else {
          rows = [
            ['当前页面', location.pathname, () => insert('@' + location.pathname + ' ')],
            ['工作台主页', '设置里的主页地址', () => insert('@home ')],
            ['收件箱', '最近抓取的内容', () => insert('@inbox ')],
            ['本机文件', 'D:\\wasily-work', () => insert('@files ')],
          ];
        }
      }
      pop.innerHTML = '<div class="h">' + (kind === 'slash' ? '命令' : '引用') + '</div>' +
        rows.map((r, i) => '<div class="it' + (i === 0 ? ' on' : '') + '" data-i="' + i + '"><b>' +
          esc(r[0]) + '</b><span>' + esc(r[1]) + '</span></div>').join('');
      pop.classList.add('on');
      pop.querySelectorAll('.it').forEach((n) => {
        n.onclick = () => {
          const r = rows[+n.dataset.i];
          closePop();
          // 命令吞掉那个 "/"，引用吞掉那个 "@"
          ta.value = ta.value.replace(/[/@]$/, '');
          r[2]();
          grow(); ta.focus();
        };
      });
    }
    function closePop() { pop.classList.remove('on'); cmdMode = null; }

    function insert(t) { ta.value += t; }

    function toast(t) {
      if (opt.onToast) return opt.onToast(t);
      // 极简提示：复用页面已有的 .toast，否则临时造一个
      let e = document.getElementById('wbcToast');
      if (!e) {
        e = document.createElement('div'); e.id = 'wbcToast';
        e.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);bottom:76px;z-index:9999;' +
          'background:#0d1526;border:1px solid rgba(96,165,250,.3);color:#eaf1ff;padding:7px 14px;' +
          'border-radius:9px;font:12px "Noto Sans SC",sans-serif;opacity:0;transition:.2s';
        document.body.appendChild(e);
      }
      e.textContent = t; e.style.opacity = '1';
      clearTimeout(e._t); e._t = setTimeout(() => e.style.opacity = '0', 1600);
    }

    /* ---------- 附件 ---------- */
    const fi = document.createElement('input');
    fi.type = 'file'; fi.multiple = true; fi.style.display = 'none';
    el.appendChild(fi);
    q('plus').onclick = () => fi.click();
    fi.onchange = async () => {
      const arr = Array.from(fi.files || []);
      fi.value = '';
      for (const f of arr) {
        const item = {name: f.name, size: f.size, id: 0, err: ''};
        files.push(item); paintChips();
        try {
          const fd = new FormData();
          fd.append('session_id', String(sid || 0));
          fd.append('file', f);
          const r = await fetch('/api/ai/upload', {method: 'POST', headers: auth(), body: fd});
          if (r.ok) {
            const d = await r.json();
            item.id = d.id || (d.file && d.file.id) || 0;
            item.path = d.path || (d.file && d.file.path) || '';
          } else item.err = '上传失败 ' + r.status;
        } catch (e) { item.err = '上传异常'; }
        paintChips();
      }
    };

    function paintChips() {
      if (!files.length) { chips.style.display = 'none'; chips.innerHTML = ''; return; }
      chips.style.display = 'flex';
      chips.innerHTML = files.map((f, i) =>
        '<span class="chip" title="' + esc(f.err || f.path || '') + '"><b>' + esc(f.name) + '</b>' +
        (f.err ? '<span style="color:#ff9ea1">!</span>' : '') +
        '<i data-f="' + i + '">×</i></span>').join('');
      chips.querySelectorAll('i').forEach((n) => {
        n.onclick = () => { files.splice(+n.dataset.f, 1); paintChips(); };
      });
    }

    /* ---------- 开关 / 选择 ---------- */
    q('slash').onclick = () => openPop('slash');
    q('at').onclick = () => openPop('at');
    q('deep').onclick = () => setDeep(!deep);
    function setDeep(v) { deep = v; q('deep').classList.toggle('on', v); }

    (async () => {
      try {
        const r = await fetch('/api/ai/models', {headers: auth()});
        if (!r.ok) throw 0;
        const d = await r.json();
        const list = d.models || d.items || [];
        const cur = d.current || d.pin || '';
        modelSel.innerHTML = list.length
          ? list.map((m) => {
              const nm = m.name || m.id || m.key || String(m);
              return '<option value="' + esc(nm) + '"' + (nm === cur ? ' selected' : '') + '>' + esc(nm) + '</option>';
            }).join('')
          : '<option value="">默认</option>';
      } catch (e) {
        modelSel.innerHTML = '<option value="">默认</option>';
      }
    })();

    /* ---------- 发送 ---------- */
    // Markdown 渲染走共用渲染器（hud/md.js）；没加载时退回纯文本，至少别把 ** 露出来
    const RD = (s) => (window.WBMD ? window.WBMD.render(s) : String(s ?? '')
      .replace(/[&<>]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]))
      .replace(/\n/g, '<br>'));
    const nearBottom = () => !thread ||
      (thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90);
    function scrollDown(force) {
      if (thread && (force || nearBottom())) thread.scrollTop = thread.scrollHeight;
    }
    // 流式阶段每个 token 都重排一次 Markdown 会把主线程压死（表格/代码块代价更高），
    // 所以按 ~70ms 合帧；结束时要 flush，否则最后一段会丢。
    function setMd(el, text) {
      if (!el) return;
      el._raw = text;
      if (el._t) return;
      el._t = setTimeout(() => {
        el._t = 0;
        if (el._md) el._md.innerHTML = RD(el._raw || '');
        scrollDown(false);
      }, 70);
    }
    function flushMd(el) {
      if (!el) return;
      if (el._t) { clearTimeout(el._t); el._t = 0; }
      if (el._md) el._md.innerHTML = RD(el._raw || '');
    }

    function bubble(role, text) {
      if (!thread) return null;
      const d = document.createElement('div');
      d.className = 'm ' + role;
      if (role === 'u') {
        d.textContent = text;
      } else {
        const md = document.createElement('div');
        md.className = 'md';
        d.appendChild(md);
        d._md = md;
        d._raw = text || '';
        if (text) md.innerHTML = RD(text);
        const ops = document.createElement('div');
        ops.className = 'ops';
        d.appendChild(ops);
        d._ops = ops;
      }
      thread.appendChild(d);
      scrollDown(true);
      return d;
    }

    // 助手消息下方的悬停工具：复制原文（不是复制渲染后的 HTML）
    function addOps(el, ms) {
      if (!el || !el._ops || el._ops.dataset.done) return;
      const ops = el._ops;
      ops.dataset.done = '1';
      const b = document.createElement('b');
      b.textContent = '复制';
      b.onclick = () => {
        const t = el._raw || '';
        const done = () => { b.textContent = '已复制'; setTimeout(() => { b.textContent = '复制'; }, 1200); };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(t).then(done, done);
        } else {
          const x = document.createElement('textarea');
          x.value = t; document.body.appendChild(x); x.select();
          try { document.execCommand('copy'); } catch (e) {}
          x.remove(); done();
        }
      };
      ops.appendChild(b);
      if (ms) {
        const st = document.createElement('span');
        st.className = 'st';
        st.style.margin = '0';
        st.textContent = '用时 ' + (ms / 1000).toFixed(1) + ' s';
        ops.appendChild(st);
      }
    }

    async function ensureSession() {
      if (sid) return sid;
      const r = await fetch('/api/ai/sessions', {
        method: 'POST', headers: Object.assign({'Content-Type': 'application/json'}, auth()),
        body: JSON.stringify({title: (ta.value || '工作台对话').slice(0, 24)}),
      });
      if (!r.ok) throw new Error('建会话失败 ' + r.status);
      const d = await r.json();
      sid = d.id || (d.session && d.session.id) || 0;
      if (!sid) throw new Error('会话 id 为空');
      return sid;
    }

    async function fire() {
      if (ctrl) return;                       // 正在跑
      let text = ta.value.trim();
      if (!text && !files.length) return;
      if (files.length) {
        const names = files.map((f) => f.name + (f.err ? '（未上传）' : '')).join('、');
        text = '【附件】' + names + '\n' + text;
      }
      const model = modelSel.value;
      ta.value = ''; grow();
      const keepFiles = files.slice(); files = []; paintChips();
      bubble('u', text);

      const ans = bubble('a', '');
      if (ans) ans.classList.add('busy');
      const body = {text: text, deep: deep};
      if (model) body.model = model;

      ctrl = new AbortController();
      send.classList.add('stop'); send.textContent = '■'; send.disabled = false;

      let acc = '';
      const t0 = Date.now();
      try {
        const s = await ensureSession();
        const r = await fetch('/api/ai/sessions/' + s + '/stream', {
          method: 'POST',
          headers: Object.assign({'Content-Type': 'application/json'}, auth()),
          body: JSON.stringify(body),
          signal: ctrl.signal,
        });
        if (!r.ok || !r.body) throw new Error('HTTP ' + r.status);

        const rd = r.body.getReader();
        const dec = new TextDecoder('utf-8');
        let buf = '';
        for (;;) {
          const {value, done} = await rd.read();
          if (done) break;
          buf += dec.decode(value, {stream: true});
          let i;
          while ((i = buf.indexOf('\n\n')) >= 0) {
            const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
            const line = chunk.split('\n').find((l) => l.indexOf('data:') === 0);
            if (!line) continue;
            const raw = line.slice(5).trim();
            if (raw === '[DONE]') continue;
            let ev;
            try { ev = JSON.parse(raw); } catch (e) { continue; }
            // 事件类型：plan / tool / delta / pending / blocked / done / error
            // 注意 done 里带的是完整 reply —— 非流式回答（路由没命中工具、直接作答）
            // 全程没有 delta，只在这一条给出正文。早先只认 delta，导致「没有返回内容」。
            if (ev.type === 'delta' && ev.text) { acc += ev.text; setMd(ans, acc); }
            else if (ev.type === 'plan') {
              const names = (ev.calls || []).map((c) => c.tool || c.name).filter(Boolean);
              if (names.length) setMd(ans, '› 计划：' + names.join(' → '));
              else if (ev.text && !acc) setMd(ans, '› ' + ev.text);
            } else if (ev.type === 'tool') {
              const nm = ev.name || ev.tool || '工具';
              setMd(ans, acc + '\n· 调用 ' + nm);
            } else if (ev.type === 'pending') {
              const nm = (ev.calls || []).map((c) => c.tool).join('、');
              acc += '\n（' + (nm || '写操作') + ' 要确认后才执行，去副驾确认）';
              setMd(ans, acc);
            } else if (ev.type === 'blocked') {
              acc += '\n（这一步不在职责内：' + (ev.blocked || []).join('、') + '）';
              setMd(ans, acc);
            } else if (ev.type === 'done') {
              const rp = ev.reply || {};
              const txt = rp.content || rp.text || rp.answer || '';
              if (!acc && txt) { acc = txt; setMd(ans, acc); }
            } else if (ev.type === 'error') {
              ans.classList.add('err'); setMd(ans, '出错：' + (ev.error || '未知'));
            }
          }
          scrollDown(false);
        }
        if (ans && !acc) { acc = '（没有返回内容）'; ans._raw = acc; }
        if (ans) {
          flushMd(ans);
          ans.classList.remove('busy');
          addOps(ans, Date.now() - t0);
        }
        if (opt.onReply) opt.onReply(acc, {session: sid, files: keepFiles});
      } catch (e) {
        if (e && e.name === 'AbortError') {
          if (ans) { acc += (acc ? '\n（已停止）' : '（已停止）'); flushMd(ans); }
        } else if (ans) {
          ans.classList.add('err');
          acc = '请求失败：' + ((e && e.message) || e);
          flushMd(ans);
        }
      } finally {
        ctrl = null;
        send.classList.remove('stop'); send.textContent = '↑'; send.disabled = false;
        if (ans) ans.classList.remove('busy');
        scrollDown(true);
      }
    }

    send.onclick = () => { if (ctrl) { ctrl.abort(); } else fire(); };

    grow();
    const api = {
      el, value: () => ta.value, set: (v) => { ta.value = v; grow(); }, focus: () => ta.focus(),
      send: fire, session: () => sid, setSession: (v) => { sid = v; }, files: () => files,
      setDeep, isBusy: () => !!ctrl,
    };
    el._wbc = api;
    return api;
  }

  window.WBComposer = {mount};
})();
