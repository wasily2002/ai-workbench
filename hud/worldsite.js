/* R174：世界里的「工作台主页屏」。
 *
 * 用户要的是：别人进这个世界，抬眼就能看到你的工作台主页；点它就能进去。
 * 那块屏不能写死 —— 内容全部来自服务端 /api/site/home（GitHub Pages / 本机 / 自定义 / 关闭），
 * 所以在设置页改一次，所有访客看到的是同一块屏。
 *
 * 为什么挂在相机上而不是钉在世界坐标里：这个场景有球面曲率，城区在 73 km 外，
 * 出生点随经纬变化，钉死的坐标换一次落点就埋进楼里或飘在天上。挂在相机下、
 * 固定 3.6 m 前方，任何落点、任何星球都成立，且不挡主视野（放在右下）。
 */
(function () {
  'use strict';

  const POLL_MS = 400, POLL_MAX = 60000;
  let t0 = Date.now();
  let cfg = {url: '', title: '工作台主页', mode: 'github'};
  let grp = null, mesh = null, tex = null, cv = null;
  let shown = true, hover = false, lastUrl = null;

  const $ = (s) => document.querySelector(s);

  /* ---------- 屏面绘制 ---------- */
  function fit(dpr) {
    const W = 1024, H = 576;
    cv.width = W; cv.height = H;
    const c = cv.getContext('2d');
    return {c, W, H};
  }

  function draw() {
    if (!cv) return;
    const {c, W, H} = fit();
    // 底：深蓝黑，和整站主色一致；外框一圈冷蓝细边
    const g = c.createLinearGradient(0, 0, W, H);
    g.addColorStop(0, '#0d1526');
    g.addColorStop(1, '#0a1020');
    c.fillStyle = g; c.fillRect(0, 0, W, H);

    // 网格感（细横线），让它读作"屏"而不是一张纸
    c.strokeStyle = 'rgba(96,165,250,0.09)';
    c.lineWidth = 1;
    for (let y = 34; y < H; y += 36) {
      c.beginPath(); c.moveTo(0, y); c.lineTo(W, y); c.stroke();
    }

    // 顶部条
    c.fillStyle = 'rgba(47,107,255,0.20)';
    c.fillRect(0, 0, W, 76);
    c.fillStyle = '#eaf1ff';
    c.font = '600 30px "Noto Sans SC", "Microsoft YaHei", sans-serif';
    c.fillText('工作台主页', 36, 50);

    // 状态点
    const ok = cfg.mode !== 'off' && !!cfg.url;
    c.beginPath(); c.arc(W - 58, 38, 11, 0, Math.PI * 2);
    c.fillStyle = ok ? '#34d399' : '#fbbf24'; c.fill();
    c.fillStyle = 'rgba(234,241,255,0.72)';
    c.font = '400 20px "Noto Sans SC", sans-serif';
    c.textAlign = 'right';
    c.fillText(ok ? '在线' : (cfg.mode === 'off' ? '未启用' : '待配置'), W - 84, 46);
    c.textAlign = 'left';

    // 标题
    c.fillStyle = '#ffffff';
    c.font = '600 60px "Noto Sans SC", "Microsoft YaHei", sans-serif';
    const title = (cfg.title || '工作台主页').slice(0, 14);
    c.fillText(title, 36, 210);

    // 地址（换行截断）
    c.fillStyle = 'rgba(147,164,196,0.95)';
    c.font = '400 26px ui-monospace, Consolas, monospace';
    let u = cfg.url || '（未配置地址）';
    if (u.length > 46) u = u.slice(0, 45) + '…';
    c.fillText(u, 36, 268);

    // 分隔线
    c.strokeStyle = 'rgba(96,165,250,0.28)';
    c.lineWidth = 2;
    c.beginPath(); c.moveTo(36, 310); c.lineTo(W - 36, 310); c.stroke();

    // 三行说明：这块屏是什么
    c.fillStyle = 'rgba(200,214,240,0.92)';
    c.font = '400 28px "Noto Sans SC", sans-serif';
    c.fillText('这块屏显示的是工作台主页 —— 谁来这个世界，看到的就是它。', 36, 372);
    c.fillStyle = 'rgba(147,164,196,0.85)';
    c.font = '400 24px "Noto Sans SC", sans-serif';
    c.fillText('来源在「设置 → 工作台主页」里换：GitHub Pages / 本机 / 自定义地址。', 36, 420);

    // 按钮
    c.fillStyle = hover ? 'rgba(47,107,255,0.95)' : 'rgba(47,107,255,0.72)';
    roundRect(c, 36, 460, 300, 68, 12); c.fill();
    c.fillStyle = '#ffffff';
    c.font = '600 30px "Noto Sans SC", sans-serif';
    c.fillText('打开主页  →', 74, 505);

    // 角标提示
    c.fillStyle = 'rgba(147,164,196,0.6)';
    c.font = '400 20px "Noto Sans SC", sans-serif';
    c.fillText('Alt+Shift+H 收起/展开', W - 300, H - 22);

    if (tex) tex.needsUpdate = true;
  }

  function roundRect(c, x, y, w, h, r) {
    c.beginPath();
    c.moveTo(x + r, y);
    c.arcTo(x + w, y, x + w, y + h, r);
    c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r);
    c.arcTo(x, y, x + w, y, r);
    c.closePath();
  }

  /* ---------- 建 3D 屏 ---------- */
  function build(U) {
    const THREE = U.THREE, cam = U.camera, scene = U.scene;
    if (!THREE || !cam || !scene) return false;

    cv = document.createElement('canvas');
    draw();
    tex = new THREE.CanvasTexture(cv);
    if ('colorSpace' in tex && THREE.SRGBColorSpace) tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;

    const mat = new THREE.MeshBasicMaterial({
      map: tex, transparent: true, opacity: 0.96,
      depthTest: false, depthWrite: false, toneMapped: false,
    });
    // 1.5 m × 0.845 m，距相机 3.6 m，占垂直视野约 20%
    mesh = new THREE.Mesh(new THREE.PlaneGeometry(1.5, 0.845), mat);
    mesh.renderOrder = 9999;
    mesh.frustumCulled = false;

    grp = new THREE.Group();
    grp.add(mesh);
    // 关键：挂 scene 而不是 cam。这个页面的相机不在 scene 图里（渲染只遍历 scene 子树），
    // 早先 cam.add(grp) 时屏其实一次都没被画出来 —— 位置对、可见性对、就是不渲染。
    // 现在每帧把屏摆到相机前方 3.6 m 并跟住朝向，等效于跟随，但能被渲染。
    scene.add(grp);
    follow(U);
    return true;
  }

  const OFF = {x: 0.95, y: -0.42, z: -3.6};
  const _v = {};

  function follow(U) {
    if (!grp) return;
    const cam = U.camera, THREE = U.THREE;
    if (!_v.q) _v.q = new THREE.Quaternion();
    if (!_v.p) _v.p = new THREE.Vector3();
    if (!_v.o) _v.o = new THREE.Vector3(OFF.x, OFF.y, OFF.z);
    cam.getWorldPosition(_v.p);
    cam.getWorldQuaternion(_v.q);
    _v.o.set(OFF.x, OFF.y, OFF.z).applyQuaternion(_v.q);
    grp.position.copy(_v.p).add(_v.o);
    grp.quaternion.copy(_v.q);
    requestAnimationFrame(() => follow(U));
  }

  /* ---------- 指针交互 ---------- */
  function ndcInScreen(ev, U) {
    if (!mesh) return false;
    const THREE = U.THREE;
    // 屏在世界里的包围盒投影到 NDC，取包围盒判断 —— 相机可能任意朝向
    const box = new THREE.Box3().setFromObject(mesh);
    const v = new THREE.Vector3();
    let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
    const pts = [
      [box.min.x, box.min.y], [box.max.x, box.min.y],
      [box.min.x, box.max.y], [box.max.x, box.max.y],
    ];
    for (const p of pts) {
      v.set(p[0], p[1], (box.min.z + box.max.z) / 2).project(U.camera);
      minX = Math.min(minX, v.x); maxX = Math.max(maxX, v.x);
      minY = Math.min(minY, v.y); maxY = Math.max(maxY, v.y);
    }
    return {minX, maxX, minY, maxY, v};
  }

  function hit(ev, U) {
    const r = ndcInScreen(ev, U);
    if (!r) return false;
    const x = (ev.clientX / innerWidth) * 2 - 1;
    const y = -(ev.clientY / innerHeight) * 2 + 1;
    return x >= r.minX && x <= r.maxX && y >= r.minY && y <= r.maxY;
  }

  function bindInput(U) {
    addEventListener('mousemove', (ev) => {
      if (!mesh || !shown) return;
      const h = hit(ev, U);
      if (h !== hover) {
        hover = h;
        document.body.style.cursor = h ? 'pointer' : '';
        draw();
      }
    });
    addEventListener('mouseup', (ev) => {
      if (!mesh || !shown || ev.button !== 0) return;
      if (document.pointerLockElement) return; // 锁指针时交给键
      if (!hit(ev, U)) return;
      openHome();
    });
    addEventListener('keydown', (e) => {
      if (!e.altKey || !e.shiftKey) return;
      if (e.code === 'KeyH') { shown = !shown; grp.visible = shown; e.preventDefault(); }
      else if (e.code === 'KeyG') { openHome(); e.preventDefault(); }
    });
  }

  function openHome() {
    const u = cfg.url;
    if (!u) { alert('还没有配置工作台主页：设置 → 工作台主页'); return; }
    // 一律用自己的窗体开，不弹浏览器窗口：可拖、可缩放、可最大化，
    // 标题栏右上角有「全部关闭」（Ctrl+Shift+W 一次全关），Esc 关当前层。
    if (window.WBWin) {
      window.WBWin.open({title: cfg.title || '工作台主页', url: u, w: 620, h: 430});
      return;
    }
    // 没有 win.js 时不做 window.open：整页跳转，仍在工作台里
    location.href = u;
  }

  /* ---------- 配置拉取 ---------- */
  async function pull() {
    try {
      const r = await fetch('/api/site/home', {cache: 'no-store'});
      if (!r.ok) return;
      const d = await r.json();
      const key = (d.mode || '') + '|' + (d.url || '') + '|' + (d.title || '');
      if (key === lastUrl) return;
      lastUrl = key;
      cfg = {mode: d.mode || 'github', url: d.url || '', title: d.title || '工作台主页'};
      draw();
    } catch (e) { /* 离线时保持默认屏面 */ }
  }

  /* ---------- 启动 ---------- */
  function boot() {
    const U = window.__uni3d;
    if (!U) {
      if (Date.now() - t0 > POLL_MAX) return;
      return setTimeout(boot, POLL_MS);
    }
    if (!build(U)) {
      if (Date.now() - t0 > POLL_MAX) return;
      return setTimeout(boot, POLL_MS);
    }
    bindInput(U);
    pull();
    // 配置每 20 s 对一次：别人在设置页改了，这里的屏自己跟上
    setInterval(pull, 20000);
  }

  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', boot);
  else boot();
})();
