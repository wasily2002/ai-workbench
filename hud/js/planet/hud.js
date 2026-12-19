// hud.js —— HUD/小地图/交互面板（文件详情、搜索）
/* global THREE */
import { searchLibrary } from './api.js';

const $ = id => document.getElementById(id);

const KIND_COLOR = {
  tower: '#38bdf8', datacenter: '#fbbf24', gallery: '#c4b5fd', core: '#fde68a',
};

export class Hud {
  constructor(ctx) {
    this.world = ctx.world;
    this.worldId = ctx.worldId;
    this.files = ctx.files || [];
    this.buildings = ctx.buildings || [];
    this.player = ctx.player;
    this.alerts = 0;
    this.openBuilding = null;
    this._bind();
    this._renderWorldInfo(ctx.stats || {});
    this._renderMissionList();
  }

  _bind() {
    $('btnClosePanel').onclick = () => this.closePanel();
    $('btnSearch').onclick = () => this.runSearch();
    $('searchInput').addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.stopPropagation(); this.runSearch(); }
    });
    addEventListener('keydown', e => {
      if (e.code === 'KeyE' && !$('panel').classList.contains('open')) this.tryInteract();
      if (e.code === 'Escape') this.closePanel();
    });
  }

  _renderWorldInfo(stats) {
    $('worldName').textContent = this.world?.name || '我的星球';
    $('worldTenant').textContent = this.world?.tenant_id || '—';
    $('worldStats').textContent = `${stats.files ?? this.files.length} 文件 · ${stats.chunks ?? 0} 分块`;
    $('worldVis').textContent = this.world?.visibility === 'public' ? '公开世界' : '私有世界';
  }

  _renderMissionList() {
    const items = [
      { t: '走近任意建筑并按 E', done: false },
      { t: '在建筑面板中搜索本世界', done: false },
      { t: '抵达城市边界外环', done: false },
    ];
    $('missionList').innerHTML = items.map(i =>
      `<div class="mission${i.done ? ' done' : ''}"><span class="dot"></span><span>${i.t}</span></div>`
    ).join('');
  }

  setNearest(b) {
    this.nearest = b;
    const el = $('prompt');
    if (!b) { el.classList.remove('show'); return; }
    el.classList.add('show');
    el.innerHTML = `<kbd>E</kbd> 查看 <b>${escapeHtml(b.title)}</b> <span class="muted">${escapeHtml(b.subtitle || '')}</span>`;
  }

  tryInteract() {
    if (this.nearest) this.openPanel(this.nearest);
  }

  openPanel(b) {
    this.openBuilding = b;
    $('panel').classList.add('open');
    $('panelTitle').textContent = b.title;
    $('panelKind').textContent = b.subtitle || '';
    $('panelBody').innerHTML = this._bodyFor(b);
    $('searchResults').innerHTML = '';
    $('searchInput').value = '';
  }

  _bodyFor(b) {
    if (b.kind === 'core') {
      const rows = this.files.slice(0, 8).map(f => `
        <div class="file-row">
          <span class="dot ${kindClass(f.mime)}"></span>
          <span class="fname">${escapeHtml(f.title || '未命名')}</span>
          <span class="fmime">${escapeHtml(f.mime || '')}</span>
        </div>`).join('') || '<div class="muted">本世界还没有文件，去工作台导入后会自动建成建筑。</div>';
      return `
        <div class="kv"><span>世界</span><b>${escapeHtml(this.world?.name || '')}</b></div>
        <div class="kv"><span>world_id</span><b>${escapeHtml(this.world?.world_id || this.worldId)}</b></div>
        <div class="kv"><span>租户</span><b>${escapeHtml(this.world?.tenant_id || '')}</b></div>
        <div class="kv"><span>建筑数</span><b>${this.buildings.length - 1}</b></div>
        <div class="section-title">最近文件</div>${rows}
        <div class="panel-actions">
          <a class="btn" href="/hud/world.html?world_id=${encodeURIComponent(this.worldId)}">打开图书馆页</a>
        </div>`;
    }
    const f = b.file || {};
    return `
      <div class="kv"><span>标题</span><b>${escapeHtml(f.title || '')}</b></div>
      <div class="kv"><span>类型</span><b>${escapeHtml(f.mime || '—')}</b></div>
      <div class="kv"><span>来源</span><b>${escapeHtml(f.source_type || '—')}</b></div>
      <div class="kv"><span>file_id</span><b>${escapeHtml(String(f.id ?? '—'))}</b></div>
      <div class="kv"><span>入库</span><b>${escapeHtml(f.created_at || '—')}</b></div>
      <div class="kv"><span>建筑</span><b>${escapeHtml(b.subtitle || '')}</b></div>
      <div class="panel-actions">
        <a class="btn" href="/hud/world.html?world_id=${encodeURIComponent(this.worldId)}&file_id=${encodeURIComponent(f.id ?? '')}">在图书馆打开</a>
      </div>`;
  }

  async runSearch() {
    const q = $('searchInput').value.trim();
    if (!q) return;
    $('searchResults').innerHTML = '<div class="muted">检索中…</div>';
    const hits = await searchLibrary(this.worldId, q);
    if (!hits.length) { $('searchResults').innerHTML = '<div class="muted">没有命中结果。</div>'; return; }
    $('searchResults').innerHTML = hits.slice(0, 12).map(h => {
      const title = h.title || h.file_title || h.name || ('chunk ' + (h.chunk_id ?? ''));
      const snippet = (h.snippet || h.chunk_text || h.text || '').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').slice(0, 120);
      return `<div class="hit"><div class="hit-title">${escapeHtml(title)}</div>
        <div class="hit-snippet">${escapeHtml(snippet)}</div></div>`;
    }).join('');
  }

  closePanel() {
    $('panel').classList.remove('open');
    this.openBuilding = null;
  }

  update(player) {
    // 右下状态
    $('speedVal').textContent = Math.round(player.speed * 3.6) + ' km/h';
    $('energyBar').style.width = player.energy.toFixed(0) + '%';
    $('alertVal').textContent = this.alerts ? '★'.repeat(this.alerts) : '0 星';
    this._minimap(player);
  }

  _minimap(player) {
    const cvs = $('minimap');
    const dpr = Math.min(devicePixelRatio || 1, 2);
    const W = 184;
    if (cvs.width !== W * dpr) { cvs.width = W * dpr; cvs.height = W * dpr; cvs.style.width = W + 'px'; cvs.style.height = W + 'px'; }
    const g = cvs.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, W);

    const R = W / 2 - 4;
    const scale = R / 340;
    g.fillStyle = 'rgba(3,8,18,0.75)';
    g.beginPath(); g.arc(W / 2, W / 2, R, 0, Math.PI * 2); g.fill();
    g.strokeStyle = 'rgba(96,165,250,0.35)';
    g.stroke();

    g.strokeStyle = 'rgba(56,189,248,0.14)';
    for (const r of [92, 168, 246, 318]) {
      g.beginPath(); g.arc(W / 2, W / 2, r * scale, 0, Math.PI * 2); g.stroke();
    }

    // 建筑点
    for (const b of this.buildings) {
      const x = W / 2 + b.position.x * scale;
      const y = W / 2 + b.position.z * scale;
      g.fillStyle = KIND_COLOR[b.kind] || '#94a3b8';
      g.beginPath(); g.arc(x, y, b.kind === 'core' ? 4 : 2.6, 0, Math.PI * 2); g.fill();
      if (b.kind === 'core') {
        g.strokeStyle = 'rgba(253,230,138,0.7)';
        g.beginPath(); g.arc(x, y, 7, 0, Math.PI * 2); g.stroke();
      }
    }

    // 玩家
    const px = W / 2 + player.pos.x * scale;
    const py = W / 2 + player.pos.z * scale;
    g.save();
    g.translate(px, py);
    g.rotate(-player.heading);
    g.fillStyle = '#e0f2fe';
    g.beginPath(); g.moveTo(0, -5.5); g.lineTo(4, 4.5); g.lineTo(-4, 4.5); g.closePath(); g.fill();
    g.restore();

    g.fillStyle = 'rgba(148,163,184,0.9)';
    g.font = '10px "Noto Sans SC", sans-serif';
    g.fillText('N', W / 2 - 3, 12);
  }
}

function kindClass(mime = '') {
  const m = (mime || '').toLowerCase();
  if (m.startsWith('image/') || m.startsWith('video/')) return 'gallery';
  if (/csv|json|python|sql/.test(m)) return 'datacenter';
  return 'tower';
}

export function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
