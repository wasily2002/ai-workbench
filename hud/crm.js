/* 商机（CRM）——邮件驱动的接单链路
 * 看板五列：询盘 / 已报价 / 跟进中 / 已成交 / 丢单
 * 抽屉里做三件正事：改阶段与跟进日、生成 xlsx 报价单、带附件把报价发出去
 */
(() => {
  'use strict';
  const token = () => localStorage.getItem('wb_token') || '';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
    (m) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[m]));

  async function jget(url) {
    const r = await fetch(url, {headers: {'Authorization': 'Bearer ' + token()}});
    return r.json();
  }
  async function jsend(url, method, body) {
    const r = await fetch(url, {
      method, headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token()},
      body: JSON.stringify(body || {}),
    });
    return r.json();
  }
  const jpost = (u, b) => jsend(u, 'POST', b);
  const jpatch = (u, b) => jsend(u, 'PATCH', b);

  const money = (n) => Number(n || 0).toLocaleString('zh-CN', {maximumFractionDigits: 2});
  const DAY = 864e5;
  function dayDiff(s) {                 // 正数=还有几天，负数=逾期几天
    if (!s) return null;
    const d = new Date(s + 'T00:00:00');
    if (isNaN(d)) return null;
    const t = new Date(); t.setHours(0, 0, 0, 0);
    return Math.round((d - t) / DAY);
  }
  function fmtDay(s) {
    if (!s) return '';
    const d = new Date(s + 'T00:00:00');
    if (isNaN(d)) return s;
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  }

  const STAGE_COLOR = {inquire: '#8ab4ff', quoted: '#f3c969', followup: '#7ee0a0', won: '#3ddc97', lost: '#6b6b6b'};
  let BOARD = null;
  let CUR = null;          // 当前商机 id
  let CUR_DEAL = null;
  let CLIENTS = [];

  /* ------------------------------------------------ 看板 */
  function renderBoard() {
    const b = BOARD;
    if (!b) return;
    $('kOpen').textContent = '¥' + money(b.kpi.open_amount);
    $('kWon').textContent = '¥' + money(b.kpi.won_amount);
    $('kWonN').textContent = b.kpi.won_count ? `（${b.kpi.won_count} 单）` : '';
    $('kDue').textContent = b.kpi.due_count + ' 个';
    $('kClients').textContent = b.clients;
    $('kDeals').textContent = `（商机 ${b.deals}）`;

    const host = $('board');
    host.innerHTML = b.columns.map((col) => {
      const items = col.items.map((d) => {
        const dd = dayDiff(d.next_follow_at);
        const dueCls = dd != null && dd <= 0 ? 'due' : '';
        const dueTxt = d.next_follow_at
          ? (dd == null ? fmtDay(d.next_follow_at) : (dd < 0 ? `逾期 ${-dd} 天` : (dd === 0 ? '今天跟进' : `${dd} 天后跟进`)))
          : '';
        return `<div class="card" data-id="${d.id}">
          <div class="t">${esc(d.title)}</div>
          <div class="m">
            <span>${esc(d.company || d.client_name || '未填客户')}</span>
            <span class="amt">¥${money(d.amount)}</span>
            ${dueTxt ? `<span class="${dueCls}">${dueTxt}</span>` : ''}
            ${d.quote_no ? `<span>${esc(d.quote_no)}</span>` : ''}
          </div>
        </div>`;
      }).join('') || '<div class="empty">空</div>';
      return `<div class="col">
        <h3><span class="dot" style="background:${STAGE_COLOR[col.key]}"></span>${esc(col.label)}
          <span class="n">${col.count} · ¥${money(col.amount)}</span></h3>
        <div class="body" data-stage="${col.key}">${items}</div>
      </div>`;
    }).join('');

    host.querySelectorAll('.card').forEach((el) => {
      el.addEventListener('click', () => openDeal(Number(el.dataset.id)));
    });
  }

  async function boot() {
    BOARD = await jget('/api/crm/board');
    renderBoard();
    const c = await jget('/api/crm/clients');
    CLIENTS = c.items || [];
  }

  /* ------------------------------------------------ 抽屉 */
  async function openDeal(id) {
    CUR = id;
    const d = await jget('/api/crm/deals/' + id);
    if (!d.ok) { alert(d.error || '打不开'); return; }
    CUR_DEAL = d;
    renderDrawer(d);
    $('drawer').classList.add('on');
  }

  function renderDrawer(d) {
    const dl = d.deal, cl = d.client || {};
    $('dTitleX').textContent = dl.title || '商机';
    const stages = d.stages.map((s) => `<option value="${s.key}" ${s.key === dl.stage ? 'selected' : ''}>${s.label}</option>`).join('');
    const tl = (d.events || []).map((e) => `<div class="e"><div class="k">${esc(e.kind)}</div>
      <div class="v">${esc(e.title)}<em>${esc((e.body || '').slice(0, 220))}</em>
      <em style="color:#51617d">${esc((e.created_at || '').replace('T', ' ').slice(5, 16))}</em></div></div>`).join('')
      || '<div class="empty">还没有记录</div>';
    const mails = (d.mails || []).map((m) => `<a href="/hud/mail.html?msg=${m.id}" target="_blank">
      ${esc(m.subject || '(无主题)')}<span>${esc(m.from_name || m.from_addr)} · ${esc((m.sent_at || '').replace('T', ' ').slice(5, 16))}${m.has_att ? ' · 带附件' : ''}</span></a>`).join('')
      || '<div class="empty">这个客户还没有来信。收到后点「同步来信」会自动挂上来。</div>';

    $('dBody').innerHTML = `
      <div class="sec">
        <b>客户</b>
        <div class="f2">
          <label class="f"><i>联系人 / 公司</i><input id="xName" value="${esc(cl.name || '')}" placeholder="联系人">
          </label>
          <label class="f"><i>公司</i><input id="xCompany" value="${esc(cl.company || '')}"></label>
        </div>
        <div class="f2" style="margin-top:8px">
          <label class="f"><i>邮箱（发报价就用它）</i><input id="xEmail" value="${esc(cl.email || '')}"></label>
          <label class="f"><i>电话 / 微信</i><input id="xPhone" value="${esc(cl.phone || '')}"></label>
        </div>
        <div class="row" style="margin-top:8px">
          <button class="btn ghost" id="xSaveClient">保存客户</button>
          <span class="msg" id="xCMsg"></span>
        </div>
      </div>

      <div class="sec">
        <b>商机</b>
        <label class="f"><i>名称</i><input id="xTitle" value="${esc(dl.title || '')}"></label>
        <div class="f3" style="margin-top:8px">
          <label class="f"><i>阶段</i><select id="xStage">${stages}</select></label>
          <label class="f"><i>金额(元)</i><input id="xAmount" value="${dl.amount || 0}"></label>
          <label class="f"><i>下次跟进</i><input id="xNext" type="date" value="${esc(dl.next_follow_at || '')}"></label>
        </div>
        <label class="f" style="margin-top:8px"><i>规格 / 工艺</i><input id="xSpec" value="${esc(dl.spec || '')}"></label>
        <label class="f" style="margin-top:8px"><i>备注</i><textarea id="xNote" rows="2">${esc(dl.note || '')}</textarea></label>
        <div class="row" style="margin-top:8px">
          <button class="btn primary" id="xSaveDeal">保存</button>
          <button class="btn ghost" id="xDel">删商机</button>
          <span class="msg" id="xDMsg"></span>
        </div>
      </div>

      <div class="sec">
        <b>报价单（生成 xlsx，直接当附件发）</b>
        <table class="qtab" id="qTable">
          <thead><tr><th style="width:30px">#</th><th>项目</th><th>规格</th><th class="num">数量</th><th class="num">单价</th></tr></thead>
          <tbody id="qBody"></tbody>
        </table>
        <div class="row" style="margin-top:7px">
          <button class="btn ghost" id="qAdd">+ 加一行</button>
          <span class="msg" id="qMsg"></span>
        </div>
        <div class="f3" style="margin-top:8px">
          <label class="f"><i>税率 %</i><input id="qTax" value="13"></label>
          <label class="f"><i>有效期(天)</i><input id="qValid" value="15"></label>
          <label class="f"><i>交期(工作日)</i><input id="qLead" value="20"></label>
        </div>
        <label class="f" style="margin-top:8px"><i>报价备注</i><input id="qNote" placeholder="含税含运费、模具费另计…"></label>
        <div class="row" style="margin-top:8px">
          <button class="btn" id="qMake">生成报价单</button>
          <span class="msg" id="qInfo"></span>
        </div>
      </div>

      <div class="sec">
        <b>发邮件</b>
        <label class="f"><i>主题</i><input id="sSub" value="${esc(dl.quote_no ? '报价单 ' + dl.quote_no + '｜' + (dl.title || '') : '')}"></label>
        <label class="f" style="margin-top:8px"><i>正文</i><textarea id="sBody" rows="6"></textarea></label>
        <div class="row" style="margin-top:8px">
          <label style="display:flex;align-items:center;gap:6px;color:var(--ink);font-size:12px">
            <input type="checkbox" id="sAtt" style="width:auto" ${dl.quote_file ? 'checked' : ''}> 附上报价单
          </label>
          <span class="sp" style="flex:1"></span>
          <span class="msg" id="sMsg"></span>
          <button class="btn primary" id="sSend">发送</button>
        </div>
      </div>

      <div class="sec"><b>时间线</b><div class="tl">${tl}</div></div>
      <div class="sec"><b>这个客户的来信</b><div class="ml">${mails}</div></div>
    `;

    if (!dl.quote_no) $('sBody').value = defaultBody(cl, dl);
    else $('sBody').value = defaultBody(cl, dl);
    bindDrawer(d);
  }

  function defaultBody(cl, dl) {
    return `您好 ${cl.name || ''}：\n\n` +
      `关于「${dl.title || ''}」的报价见附件，价税合计 ¥${money(dl.amount)}。\n` +
      `交期、付款方式写在报价单里；数量或工艺要调整，回我一句就改。\n\n` +
      `顺颂商祺`;
  }

  function quoteRow(v) {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td class="idx"></td>
      <td><input class="q-name" placeholder="铝件加工" value="${esc(v.name || '')}"></td>
      <td><input class="q-spec" placeholder="6061-T6 阳极" value="${esc(v.spec || '')}"></td>
      <td class="num"><input class="q-qty num" placeholder="0" value="${v.qty || ''}"></td>
      <td class="num"><input class="q-price num" placeholder="0" value="${v.unit_price || ''}"></td>`;
    return tr;
  }

  function renumber() {
    $('qBody').querySelectorAll('tr').forEach((tr, i) => { tr.querySelector('.idx').textContent = i + 1; });
  }

  function collectItems() {
    return Array.from($('qBody').querySelectorAll('tr')).map((tr) => ({
      name: tr.querySelector('.q-name').value.trim(),
      spec: tr.querySelector('.q-spec').value.trim(),
      qty: Number(tr.querySelector('.q-qty').value || 0),
      unit_price: Number(tr.querySelector('.q-price').value || 0),
    })).filter((x) => x.name || x.qty || x.unit_price);
  }

  function bindDrawer(d) {
    const dl = d.deal, cl = d.client || {};

    $('qBody').innerHTML = '';
    const preset = [];
    if (dl.spec || dl.qty) preset.push({name: dl.title, spec: dl.spec, qty: dl.qty, unit_price: 0});
    (preset.length ? preset : [{}]).forEach((v) => $('qBody').appendChild(quoteRow(v)));
    renumber();
    $('qAdd').onclick = () => { $('qBody').appendChild(quoteRow({})); renumber(); };
    $('qBody').addEventListener('input', () => {
      const items = collectItems();
      const sub = items.reduce((a, b) => a + b.qty * b.unit_price, 0);
      if (sub) $('qInfo').textContent = `未税合计 ¥${money(sub)}`;
    });

    $('xSaveClient').onclick = async () => {
      const r = await jpatch('/api/crm/clients/' + cl.id, {
        name: $('xName').value.trim(), company: $('xCompany').value.trim(),
        email: $('xEmail').value.trim(), phone: $('xPhone').value.trim(),
        wechat: cl.wechat || '', source: cl.source || '', tags: cl.tags || '', note: cl.note || '',
      });
      flash('xCMsg', r.ok ? '已保存' : (r.error || '保存失败'), r.ok);
      if (r.ok) { await boot(); }
    };

    $('xSaveDeal').onclick = async () => {
      const r = await jpatch('/api/crm/deals/' + dl.id, {
        client_id: dl.client_id, title: $('xTitle').value.trim(), stage: $('xStage').value,
        amount: Number($('xAmount').value || 0), currency: 'CNY',
        qty: Number(dl.qty || 0), spec: $('xSpec').value.trim(),
        next_follow_at: $('xNext').value, note: $('xNote').value,
      });
      flash('xDMsg', r.ok ? '已保存' : (r.error || '保存失败'), r.ok);
      if (r.ok) { await boot(); await openDeal(dl.id); }
    };

    $('xDel').onclick = async () => {
      if (!confirm('删掉这个商机？（客户和邮件都还在）')) return;
      const r = await fetch('/api/crm/deals/' + dl.id, {method: 'DELETE', headers: {'Authorization': 'Bearer ' + token()}}).then((x) => x.json());
      if (r.ok) { closeDrawer(); await boot(); }
    };

    $('qMake').onclick = async () => {
      const items = collectItems();
      if (!items.length) { flash('qMsg', '先填至少一行明细', false); return; }
      $('qMake').disabled = true;
      const r = await jpost('/api/crm/deals/' + dl.id + '/quote', {
        items, tax_rate: Number($('qTax').value || 0), valid_days: Number($('qValid').value || 15),
        lead_days: Number($('qLead').value || 20), note: $('qNote').value.trim(),
      });
      $('qMake').disabled = false;
      if (!r.ok) { flash('qMsg', r.error || '生成失败', false); return; }
      $('qInfo').innerHTML = `已生成 <b style="color:#8ab4ff">${esc(r.quote_no)}</b> · ${esc(r.filename)} · ${(r.size / 1024).toFixed(1)} KB · 价税合计 ¥${money(r.total)}`;
      $('sSub').value = r.mail.subject;
      $('sBody').value = r.mail.body;
      $('sAtt').checked = true;
      $('sAtt').disabled = false;
      flash('qMsg', '报价单已落盘，可以直接发', true);
      await boot();
      // 只刷新顶部数字，不重建抽屉（避免把用户刚填的正文清掉）
    };

    $('sSend').onclick = async () => {
      const to = ($('xEmail').value || '').trim();
      if (!to) { flash('sMsg', '先填客户邮箱', false); return; }
      $('sSend').disabled = true; $('sMsg').textContent = '发送中…';
      const r = await jpost('/api/crm/deals/' + dl.id + '/send', {
        subject: $('sSub').value.trim(), body: $('sBody').value,
        attach_quote: $('sAtt').checked,
      });
      $('sSend').disabled = false;
      if (!r.ok) { flash('sMsg', r.error || '发送失败', false); return; }
      flash('sMsg', `已发送到 ${r.to}${r.atts && r.atts.length ? '（附件 ' + r.atts.join('、') + '）' : ''}`, true);
      await boot();
      setTimeout(() => openDeal(dl.id), 400);
    };
  }

  function flash(id, text, ok) {
    const el = $(id);
    if (!el) return;
    el.textContent = text;
    el.className = 'msg' + (ok === true ? ' ok' : ok === false ? ' bad' : '');
    setTimeout(() => { if (el.textContent === text) { el.textContent = ''; el.className = 'msg'; } }, 6000);
  }

  function closeDrawer() { $('drawer').classList.remove('on'); CUR = null; }

  /* ------------------------------------------------ 弹层 */
  function openClient() {
    ['cName', 'cCompany', 'cEmail', 'cPhone', 'cNote'].forEach((k) => { $(k).value = ''; });
    $('cMsg').textContent = '';
    $('mClient').classList.add('on');
    setTimeout(() => $('cName').focus(), 60);
  }
  function openDealModal() {
    const sel = $('dClient');
    sel.innerHTML = CLIENTS.length
      ? CLIENTS.map((c) => `<option value="${c.id}">${esc((c.company ? c.company + ' · ' : '') + (c.name || c.email))}</option>`).join('')
      : '<option value="">还没有客户，先新建客户</option>';
    ['dTitle2', 'dAmount2', 'dQty', 'dNext2', 'dSpec2', 'dNote'].forEach((k) => { $(k).value = ''; });
    $('dMsg').textContent = '';
    $('mDeal').classList.add('on');
  }

  /* ------------------------------------------------ 启动 */
  function wire() {
    $('btnRefresh').onclick = async () => { await boot(); flash('sub', '已刷新', true); };
    $('btnClient').onclick = openClient;
    $('btnDeal').onclick = async () => { await boot(); openDealModal(); };
    $('btnSync').onclick = async () => {
      $('btnSync').disabled = true;
      const r = await jpost('/api/crm/sync', {});
      $('btnSync').disabled = false;
      flash('sub', r.ok ? `同步完成，新挂上 ${r.linked} 条来信` : (r.error || '同步失败'), r.ok);
      if (r.ok) await boot();
    };
    $('dClose').onclick = closeDrawer;
    document.querySelectorAll('[data-close]').forEach((b) => {
      b.onclick = () => document.querySelectorAll('.modal.on').forEach((m) => m.classList.remove('on'));
    });
    document.querySelectorAll('.modal').forEach((m) => {
      m.addEventListener('click', (e) => { if (e.target === m) m.classList.remove('on'); });
    });

    $('cAdd').onclick = async () => {
      const r = await jpost('/api/crm/clients', {
        name: $('cName').value.trim(), company: $('cCompany').value.trim(),
        email: $('cEmail').value.trim(), phone: $('cPhone').value.trim(), note: $('cNote').value,
      });
      if (!r.ok) { flash('cMsg', r.error || '添加失败', false); return; }
      $('mClient').classList.remove('on');
      await boot();
      flash('sub', '客户已建档', true);
    };

    $('dAdd').onclick = async () => {
      if (!$('dClient').value) { flash('dMsg', '先新建客户', false); return; }
      const r = await jpost('/api/crm/deals', {
        client_id: Number($('dClient').value), title: $('dTitle2').value.trim() || '新商机',
        amount: Number($('dAmount2').value || 0), qty: Number($('dQty').value || 0),
        spec: $('dSpec2').value.trim(), next_follow_at: $('dNext2').value, note: $('dNote').value,
      });
      if (!r.ok) { flash('dMsg', r.error || '创建失败', false); return; }
      $('mDeal').classList.remove('on');
      await boot();
      openDeal(r.id);
    };

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        document.querySelectorAll('.modal.on').forEach((m) => m.classList.remove('on'));
        if ($('drawer').classList.contains('on')) closeDrawer();
      }
    });
  }

  wire();
  boot();
  window.__crm = {boot, openDeal, get board() { return BOARD; }, get clients() { return CLIENTS; }};
})();
