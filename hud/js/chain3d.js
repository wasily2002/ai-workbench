/* 门牌号链 · 3D 存证视图（R225）
 * ------------------------------------------------------------------
 * 这一页要看的东西只有一件：**链是真的**。
 * 所以画面上的每一个方块都来自 /api/chain/blocks（真实块），点开一块就拿
 * /api/chain/block/{h} 的 Merkle 层级在方块上方长出那棵树 —— 不是贴图、不是
 * 装饰性粒子动画。链为空时画面就是空的，不自造演示数据。
 *
 * 布局为什么是螺旋：
 *   区块按高度顺序串起来，直线排列在 200 块时长度会拉出画面；螺旋把「先后顺序」
 *   变成一个可以绕着看的三维结构，高度轴向上 = 时间向前，半径方向 = 同期交易密度。
 *   块高（Y 尺寸）按交易数放大，一眼能看出哪一段链在忙。
 *
 * 交互：拖动旋转 / 滚轮缩放 / 点方块选中 / 悬停看摘要 / Esc 取消选中
 * 数据：SM3 摘要 + Ed25519 签名 + Merkle 根，全部按后端算出来的值展示
 * ------------------------------------------------------------------ */
(function () {
  'use strict';

  const $ = id => document.getElementById(id);
  const api = async (path, body) => {
    const r = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers: body
      ? {'Content-Type': 'application/json',
         'Authorization': 'Bearer ' + (localStorage.getItem('wb_token') || '')}
      : {'Authorization': 'Bearer ' + (localStorage.getItem('wb_token') || '')},
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) {
      // R252：404 的「Not Found」是 FastAPI 的默认体，只说明**这条路由没挂上**（进程是旧版、
      // 或者启动时 `app/*_api` 整片加载失败），不是链本身坏了。翻成人话，并给动作。
      if (r.status === 404 && path.indexOf('/api/chain/') === 0) {
        throw new Error('链接口没挂上（服务进程是旧版或启动时路由没加载成功）'
          + ' — 到 http://127.0.0.1:' + (location.port || '80') + '/api/health 看 routers_failed，'
          + '把工作台进程重启一次即可');
      }
      const d = data && (data.detail || data.message);
      throw new Error(typeof d === 'string' ? d : (d ? JSON.stringify(d) : 'HTTP ' + r.status));
    }
    return data;
  };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g,
    m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[m]));
  const short = (s, n) => (s || '').slice(0, n || 10) + ((s || '').length > (n || 10) ? '…' : '');
  const fmtTs = s => (s || '').replace('T', ' ').replace(/\+.*$/, '').slice(0, 19) || '—';
  const KIND_LABEL = {
    addr_register: '门牌号登记', addr_revoke: '门牌号撤销', mail_anchor: '邮件锚定',
    evidence_anchor: '证据锚定', node_join: '节点登记', compliance_filing: '备案变更',
  };
  const KIND_COLOR = {
    addr_register: 0x38d39f, mail_anchor: 0x2f6bff, evidence_anchor: 0xa58bff,
    node_join: 0xffcc66, compliance_filing: 0xffcc66, addr_revoke: 0xff6b6b,
  };

  const S = {
    stats: null, blocks: [], detail: null, selected: 0, tab: 'chain',
    addresses: [], mails: [], mail: null, comp: null, myAddr: '', folder: 'inbox',
    // 「先攒着，稍后一起出块」是个粘性偏好：发完一封刷新面板别把它复位，
    // 否则批量发信时第二封就悄悄即时出块了（R258 实测就是这么漏的）。
    batchMail: false,
    busy: false, verified: null,
    node: null, peers: [], fork: null, turn: null, gov: [], live: null,
  };

  function toast(text, kind) {
    const t = $('toast');
    t.textContent = text || '';
    t.className = 'toast on' + (kind ? ' ' + kind : '');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => { t.className = 'toast'; }, 2600);
  }

  /* ------------------------------------------------------------ 3D 场景 */
  const V = { yaw: -0.95, pitch: 0.30, dist: 44, target: new THREE.Vector3(0, 0, 0), touched: false };
  const CAM = { yaw: -0.95, pitch: 0.30, dist: 44, target: new THREE.Vector3(0, 0, 0) };
  const HELIX_R = 9, HELIX_STEP = 0.30, BLOCK_GAP = 2.2;
  let renderer, scene, camera, gChain, gPool, gTree, gNodes, gLights;
  const pickables = [];
  let autoSpin = true, lastInput = 0;
  let raycaster, pointer = new THREE.Vector2(-2, -2), hovered = null;

  function initGL() {
    const canvas = $('gl');
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setClearColor(0x080c16, 1);
    scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x080c16, 0.008);

    camera = new THREE.PerspectiveCamera(46, 1, 0.5, 900);
    raycaster = new THREE.Raycaster();
    raycaster.params.Line.threshold = 0.4;

    scene.add(new THREE.AmbientLight(0x2d3852, 1.1));
    const key = new THREE.DirectionalLight(0x9db9ff, 1.5);
    key.position.set(18, 34, 26);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0x38d39f, 0.55);
    fill.position.set(-22, -8, -18);
    scene.add(fill);
    gLights = new THREE.PointLight(0x2f6bff, 1.2, 60);
    gLights.position.set(0, 0, 10);
    scene.add(gLights);

    gChain = new THREE.Group(); scene.add(gChain);
    gPool = new THREE.Group(); scene.add(gPool);
    gTree = new THREE.Group(); scene.add(gTree);
    gNodes = new THREE.Group(); scene.add(gNodes);

    // 地面网格：给空间一个尺度参照（链长几十米），不参与拾取、不抢视线
    const grid = new THREE.GridHelper(160, 40, 0x18253c, 0x101a2c);
    grid.position.y = -3.6;
    grid.material.transparent = true;
    grid.material.opacity = 0.55;
    scene.add(grid);

    resize();
    window.addEventListener('resize', resize);
    bindInput(canvas);
    requestAnimationFrame(loop);
  }

  function resize() {
    // 画布只占舞台区域（左侧导航 + 右侧面板之外），所以尺寸要读元素而不是窗口
    const el = $('gl');
    const w = Math.max(200, el.clientWidth), h = Math.max(200, el.clientHeight);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    S.vp = { w, h };
  }

  function blockPos(i, n) {
    // 链沿 +X 排开、Z 方向做正弦摆动：既能看清「先后顺序」是一条链，
    // 又不会像直线那样在 3D 里退化成一条竖线（俯视看不出前后关系）。
    const gap = n <= 40 ? 3.0 : 1.7;
    return new THREE.Vector3(
      (i - (n - 1) / 2) * gap,
      0,
      Math.sin(i * 0.42) * 2.6);
  }

  function rebuildChain() {
    while (gChain.children.length) {
      const o = gChain.children.pop();
      o.geometry && o.geometry.dispose();
      o.material && o.material.dispose();
    }
    pickables.length = 0;
    const list = S.blocks.slice().reverse();   // 高度升序
    const n = list.length;
    if (!n) { rebuildPool(); return; }
    fitCamera(n);

    const prevPts = [];
    list.forEach((b, i) => {
      const pos = blockPos(i, n);
      const frac = n > 1 ? i / (n - 1) : 1;
      const col = new THREE.Color(0x2f6bff).lerp(new THREE.Color(0x38d39f), frac);
      const hgt = Math.min(3.4, 0.55 + (b.tx_count || 1) * 0.34);
      const mesh = new THREE.Mesh(
        new THREE.BoxGeometry(1.9, hgt, 1.3),
        new THREE.MeshStandardMaterial({
          color: col, metalness: 0.32, roughness: 0.42,
          emissive: col.clone().multiplyScalar(0.18),
        }));
      mesh.position.copy(pos);
      mesh.rotation.y = -0.22;
      mesh.userData.height = b.height;
      mesh.userData.base = col.getHex();
      gChain.add(mesh);
      pickables.push(mesh);

      // 块内交易按种类上色：在方块顶面摆一圈小点，密度=交易数
      const kinds = b.kinds || [];
      kinds.forEach((k, j) => {
        const dot = new THREE.Mesh(
          new THREE.SphereGeometry(0.09, 8, 8),
          new THREE.MeshBasicMaterial({ color: KIND_COLOR[k] || 0x5b6d8c }));
        const ang = (j / Math.max(1, kinds.length)) * Math.PI * 2;
        dot.position.set(pos.x + Math.cos(ang) * 0.5, pos.y + hgt / 2 + 0.12,
          pos.z + Math.sin(ang) * 0.5);
        dot.userData.deco = true;
        gChain.add(dot);
      });

      // 块标签：高度 + 交易数（画布贴图，不引字体文件）。
      // 块多了就隔一个标一个：远端十几行字会叠成一条糊带，比不标还糟。
      if (n <= 24 || i % 2 === 0) {
        const lbl = makeLabel(`#${b.height} · ${b.tx_count}笔`, 0.78, '#cfe0ff');
        lbl.position.set(pos.x, pos.y + hgt / 2 + 0.85, pos.z);
        gChain.add(lbl);
      }

      if (prevPts.length) {
        const geom = new THREE.BufferGeometry().setFromPoints(
          [prevPts[prevPts.length - 1], pos.clone()]);
        gChain.add(new THREE.Line(geom,
          new THREE.LineBasicMaterial({ color: 0x2b3d5e, transparent: true, opacity: 0.85 })));
      }
      prevPts.push(pos.clone());
    });

    // 选中环
    highlight(S.selected);
    rebuildPool();
    if (S.detail) buildMerkle(S.detail);
    rebuildNodes();
  }

  /* 联盟节点层：每个节点一个球，一根线连到链头。
   * 只画「真的加进来的」节点（/api/chain/peers），没有对端时这一层就是空的。
   * 颜色口径：本机=蓝；对端与链头一致=绿；对端高度不同=琥珀；连线透明表示未同步。 */
  function rebuildNodes() {
    if (!gNodes) return;
    while (gNodes.children.length) {
      const o = gNodes.children.pop();
      o.geometry && o.geometry.dispose();
      o.material && (o.material.map && o.material.map.dispose(), o.material.dispose());
    }
    const n = S.blocks.length;
    const headPos = n ? blockPos(n - 1, n) : new THREE.Vector3(0, 0, 0);
    const nodes = [];
    if (S.node) {
      nodes.push({ id: S.node.node_id, label: '本机', height: S.node.height,
                   head: S.node.head_hash, self: true });
    }
    (S.peers || []).forEach(p => nodes.push({
      id: p.peer_id, label: p.name || p.peer_id, height: p.height, head: p.head_hash,
      self: false, url: p.url, ahead: p.ahead,
    }));
    const myH = S.node ? S.node.height : 0;
    const myHead = S.node ? S.node.head_hash : '';
    nodes.forEach((nd, i) => {
      const ang = (i / Math.max(1, nodes.length)) * Math.PI * 2;
      const pos = new THREE.Vector3(headPos.x + Math.cos(ang) * 7.2,
                                    headPos.y + 6.4 + Math.sin(ang) * 1.1 + Math.sin(i * 1.7) * 0.4,
                                    headPos.z + Math.sin(ang) * 5.0);
      const agree = nd.height === myH && (!nd.head || !myHead || nd.head === myHead);
      const col = nd.self ? 0x38bdf8 : (agree ? 0x38d39f : 0xffcc66);
      const ball = new THREE.Mesh(
        new THREE.IcosahedronGeometry(nd.self ? 0.95 : 0.8, 0),
        new THREE.MeshStandardMaterial({ color: col, metalness: 0.35, roughness: 0.4,
          emissive: new THREE.Color(col).multiplyScalar(0.28) }));
      ball.position.copy(pos);
      ball.userData.nodeId = nd.id;
      gNodes.add(ball);
      const geom = new THREE.BufferGeometry().setFromPoints([headPos.clone(), pos.clone()]);
      gNodes.add(new THREE.Line(geom, new THREE.LineBasicMaterial({
        color: col, transparent: true, opacity: agree ? 0.7 : 0.28 })));
      const lbl = makeLabel(`${nd.label} · #${nd.height ?? 0}`, 0.72,
                            nd.self ? '#cfe0ff' : (agree ? '#9ff0cd' : '#ffe1a8'));
      lbl.position.copy(pos.clone().add(new THREE.Vector3(0, 1.15, 0)));
      gNodes.add(lbl);
    });
  }

  // 首次载入按链长把相机摆到「整条链刚好在画面里」。
  // 链会一直长（每出块 +1），所以用户自己动过相机前，每次刷新都按新链长重算一次距离，
  // 否则跑到 26 块时链条就顶出左边界了。用户一拖动/滚轮就把 touched 置上，不再抢镜头。
  function fitCamera(n) {
    if (V.touched) return;
    const gap = n <= 40 ? 3.0 : 1.7;
    const halfW = Math.max(1, (n - 1) / 2) * gap;
    // 链条是斜着进深排的：近端离相机近、会被放大，所以留的余量要比纯横向摆放更多，
    // 否则链长一多，最近那几个块就被甩出左下角。
    V.dist = Math.max(36, Math.min(260, halfW / 0.50 + 16));
    V.yaw = -0.75;
    V.pitch = 0.34;
    V.target.set(0, -1.2, 0);   // 视线中心略压到链下方，让链条落在画面中上部
  }

  function blockMeshOf(height) {
    return pickables.find(m => m.userData.height === height) || null;
  }

  function highlight(height) {
    pickables.forEach(m => {
      const on = m.userData.height === height;
      m.material.emissiveIntensity = on ? 1.0 : 0.35;
      m.material.emissive.setHex(on ? 0x6f9dff : m.userData.base);
      m.scale.setScalar(on ? 1.12 : 1.0);
    });
  }

  function rebuildPool() {
    while (gPool.children.length) {
      const o = gPool.children.pop();
      o.geometry && o.geometry.dispose();
      o.material && o.material.dispose();
    }
    const pend = (S.stats && S.stats.pending) || 0;
    if (!pend) return;
    const n = S.blocks.length;
    const tail = blockPos(Math.max(0, n - 1), Math.max(1, n));
    for (let i = 0; i < Math.min(pend, 24); i++) {
      const m = new THREE.Mesh(
        new THREE.BoxGeometry(0.42, 0.42, 0.42),
        new THREE.MeshStandardMaterial({ color: 0x5b6d8c, metalness: 0.2, roughness: 0.7,
          transparent: true, opacity: 0.85 }));
      m.position.set(tail.x + (Math.random() - 0.5) * 5, tail.y + 2.6 + Math.random() * 2.2,
        tail.z + (Math.random() - 0.5) * 5);
      m.userData.deco = true;
      gPool.add(m);
    }
  }

  function buildMerkle(detail) {
    while (gTree.children.length) {
      const o = gTree.children.pop();
      o.geometry && o.geometry.dispose();
      o.material && o.material.dispose();
    }
    const b = detail.block || {};
    const mesh = blockMeshOf(b.height);
    const levels = detail.merkle_levels;
    if (!mesh || !levels || !levels.length) return;

    const base = mesh.position.clone();
    // 树长在方块正上方：Merkle 是「向上合并」的结构，竖着长比横着甩更符合直觉，
    // 也不会把树甩到画面外的另一侧去。
    const anchor = new THREE.Vector3(base.x, base.y + 3.0, base.z);
    const leafN = Math.max(1, (levels[0] || []).length);
    const spread = Math.max(4.0, leafN * 1.6);
    const LEVEL_H = 1.5;

    // 每层沿 +X 排开；层级越高越靠上
    const tangent = new THREE.Vector3(1, 0, 0);
    const posAt = (li, i, n) => {
      const t = n <= 1 ? 0.5 : i / (n - 1);
      return anchor.clone()
        .add(tangent.clone().multiplyScalar((t - 0.5) * spread))
        .setY(anchor.y + li * LEVEL_H);
    };

    levels.forEach((lvl, li) => {
      lvl.forEach((dg, i) => {
        const p = posAt(li, i, lvl.length);
        const isRoot = li === levels.length - 1;
        const node = new THREE.Mesh(
          new THREE.SphereGeometry(isRoot ? 0.24 : 0.14, 12, 12),
          new THREE.MeshBasicMaterial({ color: isRoot ? 0xeaf1ff : 0x8ab4ff }));
        node.position.copy(p);
        node.userData.deco = true;
        gTree.add(node);
        if (li > 0) {
          const prevLvl = levels[li - 1];
          [i * 2, Math.min(prevLvl.length - 1, i * 2 + 1)].forEach(k => {
            const pp = posAt(li - 1, k, prevLvl.length);
            const g = new THREE.BufferGeometry().setFromPoints([pp, p.clone()]);
            gTree.add(new THREE.Line(g, new THREE.LineBasicMaterial({
              color: 0x2f4f8f, transparent: true, opacity: 0.95 })));
          });
        }
      });
    });

    // 从方块拉到叶子：说明这棵树属于这块
    const leaves = levels[0] || [];
    leaves.forEach((dg, i) => {
      const pp = posAt(0, i, leaves.length);
      const g = new THREE.BufferGeometry().setFromPoints([base.clone(), pp]);
      gTree.add(new THREE.Line(g, new THREE.LineBasicMaterial({
        color: 0x1d3355, transparent: true, opacity: 0.75 })));
    });

    // 树顶标一行字：Merkle 根前 12 位
    const rootHex = levels[levels.length - 1][0] || '';
    const lbl = makeLabel('MERKLE ' + rootHex.slice(0, 12), 1.15, '#9db9ff');
    lbl.position.copy(posAt(levels.length - 1, 0, 1)).add(new THREE.Vector3(0, 0.9, 0));
    gTree.add(lbl);
  }

  // 3D 里的文字：用 canvas 贴图做 Sprite，不引入字体文件
  function makeLabel(text, scale, color) {
    const cv = document.createElement('canvas');
    const pad = 12, fs = 40;
    const ctx = cv.getContext('2d');
    ctx.font = `600 ${fs}px "Noto Sans SC",system-ui,sans-serif`;
    const w = Math.ceil(ctx.measureText(text).width) + pad * 2;
    cv.width = w; cv.height = fs + pad * 2;
    const c2 = cv.getContext('2d');
    c2.font = `600 ${fs}px "Noto Sans SC",system-ui,sans-serif`;
    c2.fillStyle = color || '#cfe0ff';
    c2.textBaseline = 'middle';
    c2.fillText(text, pad, cv.height / 2);
    const tex = new THREE.CanvasTexture(cv);
    tex.anisotropy = 4;
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({
      map: tex, transparent: true, depthWrite: false }));
    sp.scale.set(scale * (cv.width / cv.height), scale, 1);
    sp.userData.deco = true;
    return sp;
  }

  function bindInput(canvas) {
    let dragging = false, lx = 0, ly = 0, moved = 0;
    canvas.addEventListener('pointerdown', e => {
      dragging = true; lx = e.clientX; ly = e.clientY; moved = 0;
      V.touched = true;   // 用户接管机位，之后的刷新不再自动改距离
      canvas.setPointerCapture(e.pointerId);
      lastInput = performance.now(); autoSpin = false;
    });
    canvas.addEventListener('pointermove', e => {
      const r = canvas.getBoundingClientRect();
      pointer.set(((e.clientX - r.left) / r.width) * 2 - 1,
        -((e.clientY - r.top) / r.height) * 2 + 1);
      updateHover(e);
      if (!dragging) return;
      const dx = e.clientX - lx, dy = e.clientY - ly;
      lx = e.clientX; ly = e.clientY; moved += Math.abs(dx) + Math.abs(dy);
      V.yaw -= dx * 0.0055;
      V.pitch = Math.max(-0.85, Math.min(1.15, V.pitch + dy * 0.004));
      lastInput = performance.now();
    });
    canvas.addEventListener('pointerup', e => {
      dragging = false;
      lastInput = performance.now();
      if (moved < 6) pickAt(e);
      setTimeout(() => { autoSpin = true; }, 8000);
    });
    canvas.addEventListener('wheel', e => {
      e.preventDefault();
      V.dist = Math.max(8, Math.min(240, V.dist * Math.exp(e.deltaY * 0.0012)));
      V.touched = true;
      lastInput = performance.now();
    }, { passive: false });
    window.addEventListener('keydown', e => {
      if (e.key === 'Escape') { S.selected = 0; S.detail = null; highlight(0); buildMerkle({ block: {}, merkle_levels: [] }); }
    });
  }

  function pickAt(e) {
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObjects(pickables, false)[0];
    if (hit && hit.object.userData.height) {
      selectBlock(hit.object.userData.height);
    }
  }

  function updateHover(e) {
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObjects(pickables, false)[0];
    const tip = $('tip');
    if (!hit) { tip.style.display = 'none'; hovered = null; return; }
    const hh = hit.object.userData.height;
    if (hovered !== hh) {
      hovered = hh;
      const b = S.blocks.find(x => x.height === hh);
      if (b) {
        tip.innerHTML = `第 <b>${b.height}</b> 块 · ${b.tx_count} 笔<br>` +
          `<span class="mono">${esc(short(b.hash, 20))}</span><br>${esc(fmtTs(b.ts))}`;
      }
    }
    tip.style.display = 'block';
    tip.style.left = Math.min(window.innerWidth - 280, e.clientX + 14) + 'px';
    tip.style.top = Math.max(8, e.clientY - 12) + 'px';
  }

  function loop(t) {
    const k = 0.08;
    if (autoSpin && !document.hidden && t - lastInput > 2500) V.yaw += 0.0012;
    CAM.yaw += (V.yaw - CAM.yaw) * k;
    CAM.pitch += (V.pitch - CAM.pitch) * k;
    CAM.dist += (V.dist - CAM.dist) * k;
    CAM.target.lerp(V.target, k);
    const cy = Math.cos(CAM.pitch), sy = Math.sin(CAM.pitch);
    camera.position.set(
      CAM.target.x + CAM.dist * cy * Math.sin(CAM.yaw),
      CAM.target.y + CAM.dist * sy,
      CAM.target.z + CAM.dist * cy * Math.cos(CAM.yaw));
    camera.lookAt(CAM.target);
    if (gLights) gLights.position.set(
      CAM.target.x + Math.cos(t * 0.0004) * 16, CAM.target.y + 6,
      CAM.target.z + Math.sin(t * 0.0004) * 16);
    if (gPool.children.length) {
      gPool.children.forEach((m, i) => {
        m.rotation.y += 0.01 + i * 0.0004;
        m.position.y += Math.sin(t * 0.001 + i) * 0.0025;
      });
    }
    renderer.render(scene, camera);
    requestAnimationFrame(loop);
  }

  /* ------------------------------------------------------------ 面板 */
  function setTab(tab) {
    S.tab = tab;
    document.querySelectorAll('.tabs button').forEach(b =>
      b.classList.toggle('on', b.dataset.tab === tab));
    renderPanel();
  }

  function renderPanel() {
    const p = $('panel');
    if (S.tab === 'chain') return renderChainTab(p);
    if (S.tab === 'block') return renderBlockTab(p);
    if (S.tab === 'addr') return renderAddrTab(p);
    if (S.tab === 'mail') return renderMailTab(p);
    if (S.tab === 'gov') return renderGovTab(p);
    if (S.tab === 'nodes') return renderNodesTab(p);
  }

  /* 联盟节点页：本节点自述 + 对端名单 + 加入/同步/移除。
   * 这一页要说清一件事实：链是**两个以上真节点**在互相同步，不是一句口号。 */
  function renderNodesTab(p) {
    const me = S.node || {};
    const fork = S.fork || {};
    p.innerHTML = `
      <div class="grid2">
        <div class="stat"><i>本节点高度</i><b>${me.height ?? '—'}</b></div>
        <div class="stat"><i>联盟对端</i><b>${(S.peers || []).length}</b></div>
      </div>
      <div class="kv"><span>本节点 ID</span><b class="mono">${esc(short(me.node_id, 20))}</b></div>
      <div class="kv"><span>链头</span><b class="mono">${esc(short(me.head_hash, 22))}</b></div>
      <div class="kv"><span>对端一致性</span><b>${(fork.conflict || []).length
        ? '<span style="color:#ffb3b3">有分叉</span>'
        : ((fork.agree || []).length ? '<span style="color:#9ff0cd">同高同链头</span>' : '—')}</b></div>
      <div class="kv"><span>加入方式</span><b>显式加入（不自动发现、不公网广播）</b></div>
      <div class="kv"><span>本机角色</span><b>${(S.turn || {}).self_role === 'observer'
        ? '<span style="color:#ffd79a">观察者（只同步、不出块）</span>'
        : '<span style="color:#9ff0cd">验证者（参与轮转出块）</span>'}</b></div>
      <div class="row stretch" style="margin:6px 0 10px">
        <button id="btnSelfRole" style="flex:1">${(S.turn || {}).self_role === 'observer'
          ? '升为验证者' : '降为观察者'}</button>
      </div>
      <div class="kv"><span>出块权</span><b>${((S.turn || {}).validators || []).length} 个验证者 · 从 #${(S.turn || {}).effective_from ?? '—'} 起按 node_id 轮转</b></div>
      ${((S.turn || {}).validators || []).map(vv => `
        <div class="kv"><span>${esc(vv.name)}${vv.kind === 'self' ? '（本机）' : ''}</span>
          <b class="mono">${esc(short(vv.node_id, 18))}</b></div>`).join('')}
      <div class="kv"><span>下一块 #${(S.turn || {}).next_height ?? '—'} 该谁出</span>
        <b>${(S.turn || {}).my_turn !== false
          ? '<span style="color:#9ff0cd">轮到本机</span>'
          : esc(((S.turn || {}).expected_name) || '')}</b></div>
      ${(S.peers || []).length ? (S.peers || []).map((x, i) => `
        <div class="kv"><span>${esc(x.name || x.peer_id)}</span>
          <b class="mono">#${x.height} ${x.ahead > 0 ? `（领先 ${x.ahead}）` : (x.ahead < 0 ? `（落后 ${-x.ahead}）` : '（同高）')}</b></div>
        <div class="kv"><span>它的角色</span><b>${x.role === 'validator' ? '验证者' : '观察者'}${x.role_mismatch
          ? `<span style="color:#ffd79a"> · 对端自报 ${x.peer_role === 'validator' ? '验证者' : '观察者'}，不一致</span>` : ''}</b></div>
        <div class="row stretch" style="margin:0 0 4px">
          <button data-role-toggle="${esc(x.peer_id)}" data-role="${x.role === 'validator' ? 'observer' : 'validator'}"
                  style="flex:1">${x.role === 'validator' ? '改设观察者' : '升为验证者'}</button>
        </div>
        <div class="hint mono" style="margin:-2px 0 6px">${esc(x.url)}${x.rtt_ms
          ? ` · 来回 ${x.rtt_ms} ms · 探它最多等 ${x.probe_timeout_ms} ms` : ' · 还没测到来回耗时'}</div>`).join('')
        : '<div class="hint">还没有对端。填一个节点地址（例如 http://127.0.0.1:8040）把另一台拉进来。</div>'}
      <div class="kv"><span>出块活跃度（最近 ${(S.live || {}).window || 24} 块 · 缺席 ${(S.live || {}).miss_limit || 3} 次建议降级）</span><b>${((S.live || {}).items || []).length} 个验证者</b></div>
      ${((S.live || {}).items || []).some(i => i.since_reset)
        ? '<div class="hint">改过角色的节点从改角色那块之后重新算，之前的缺席不算它头上。</div>' : ''}
      ${((S.live || {}).items || []).map(i => `
        <div class="kv"><span>${esc(short(i.node_id, 16))}${(S.turn || {}).expected_proposer === i.node_id ? ' · 本轮该它' : ''}${i.since_reset ? ` · 自 #${i.from_height} 起统计` : ''}</span>
          <b>应出 ${i.expected} · 实出 ${i.produced}${i.missed ? ' · 缺席 ' + i.missed : ''}</b></div>
        ${i.missed >= ((S.live || {}).miss_limit || 3)
          ? `<div class="row stretch" style="margin:0 0 6px"><button data-gov-penalty="${esc(i.node_id)}" style="flex:1">提议降为观察者（缺席 ${i.missed} 次）</button></div>` : ''}`).join('')}
      ${((S.live || {}).observers || []).length ? `
        <div class="kv"><span>观察者（只同步、不出块）</span><b>${(S.live.observers).length} 个</b></div>
        ${(S.live.observers).map(o => `
          <div class="kv"><span>${esc(short(o.node_id, 16))}${o.kind === 'self' ? ' · 本机' : ''}</span>
            <b>不参与轮转</b></div>
          <div class="row stretch" style="margin:0 0 6px">
            <button data-gov-promote="${esc(o.node_id)}" style="flex:1">提议升回验证者</button>
          </div>`).join('')}` : ''}
      ${(S.live || {}).takeover ? `
        <div class="kv"><span>下一块 #${(S.live.takeover).next_height} 他不来时接替顺序</span>
          <b>${((S.live.takeover).candidates || []).slice(0, 4).map(x => short(x, 10)).join(' → ') || '名单里没有别的验证者能接'}</b></div>
        ${((S.live.takeover).skipped || []).length
          ? `<div class="hint">跳过 ${(S.live.takeover).skipped.map(x => short(x, 10)).join('、')}：最近窗口里它们一直没出块（链上证据）</div>` : ''}` : ''}
      ${((S.live || {}).recent_override || []).length
        ? `<div class="hint">最近的接管出块：${((S.live || {}).recent_override || []).slice(0, 3).map(o => '#' + o.height + ' 本该 ' + short(o.expected, 10) + ' 出（' + ({ peer_unreachable: '连不上', peer_behind: '落后', peer_unknown: '未登记' }[o.reason] || o.reason) + '）').join('；')}</div>` : ''}
      <div class="kv"><span>治理（改名单要过半同意）</span><b>${(S.gov || []).length} 个提案</b></div>
      ${(S.gov || []).length ? (S.gov || []).map(g => `
        <div class="kv"><span>${esc(short(g.target, 16))} → ${g.value === 'validator' ? '验证者' : '观察者'}</span>
          <b>${g.yes}/${g.threshold} 赞成${g.no ? ' · ' + g.no + ' 反对' : ''}</b></div>
        <div class="kv"><span>状态</span><b>${({ pending: '待投票', approved: '已通过', applied: '已生效', rejected: '已否决', expired: '已过期', revoked: '已撤回' }[g.status]) || g.status}${g.apply_height ? ' · 生效 #' + g.apply_height : ''}${g.applied_height ? ' · 已落地 #' + g.applied_height : ''}</b></div>
        ${g.status === 'pending' && g.left_blocks !== null && g.left_blocks !== undefined
          ? `<div class="kv"><span>还能投到</span><b>#${g.expires_height}（剩 ${Math.max(0, g.left_blocks)} 块）</b></div>` : ''}
        <div class="row stretch" style="margin:0 0 6px">
          ${g.status !== 'pending' ? '<span class="hint" style="flex:1">已定论，不再接受投票</span>'
            : Object.prototype.hasOwnProperty.call(g.votes || {}, (S.node || {}).node_id || '')
              ? `<span class="hint" style="flex:1">本机已投：${g.votes[(S.node || {}).node_id] === 'yes' ? '赞成' : '反对'}</span>
                 ${g.proposer === (S.node || {}).node_id ? `<button data-gov-revoke="${esc(g.proposal_id)}" style="flex:1">撤回</button>` : ''}`
              : `<button data-gov-vote="${esc(g.proposal_id)}" data-vote="yes" style="flex:1">投赞成</button>
                 <button data-gov-vote="${esc(g.proposal_id)}" data-vote="no" style="flex:1">投反对</button>
                 ${g.proposer === (S.node || {}).node_id ? `<button data-gov-revoke="${esc(g.proposal_id)}">撤回</button>` : ''}`}
        </div>`).join('') : '<div class="hint">还没有治理提案。多节点下改名单要先提案，过半同意后从「通过那块 +1」起生效；到第 created+ttl 块还没过半就作废。</div>'}
      <div class="kv"><span>提案：把某节点设为</span></div>
      <input id="govTarget" placeholder="节点 id（上面可直接复制）" style="width:100%">
      <select id="govValue" style="width:100%;margin-top:6px">
        <option value="validator">validator（验证者，参与出块）</option>
        <option value="observer">observer（观察者，只同步）</option>
      </select>
      <div class="row stretch" style="margin-top:8px">
        <button class="primary" id="btnGovProp">提交提案</button>
      </div>
      <div class="kv"><span>加入对端 URL</span></div>
      <input id="peerUrl" placeholder="http://127.0.0.1:8040" style="width:100%">
      <div class="kv"><span>对端写权限 token（可选，用于双向登记）</span></div>
      <input id="peerTok" placeholder="对端登录 token" style="width:100%">
      <div class="row stretch" style="margin-top:8px">
        <button class="primary" id="btnPeerAdd">加入</button>
        <button class="ok" id="btnSync">双向同步</button>
      </div>
      ${(S.peers || []).length ? '<div class="row stretch" style="margin-top:8px"><button id="btnSyncPush">同步并推送</button><button id="btnPeerDrop">移除最后一个对端</button></div>' : ''}
      <div class="hint">同步规则：只接「接得上」的块（prev / 块哈希 / Merkle / 签名四道全过）；同高不同块视为分叉，保留本地块并记审计，<b>不做最长链重组</b>——登记类链重组会让已经发出的回执失效。</div>
    `;
    p.querySelectorAll('[data-gov-vote]').forEach(btn => {
      btn.onclick = () => act('投票', async () => {
        await api('/api/chain/gov/vote',
          { proposal_id: btn.getAttribute('data-gov-vote'), vote: btn.getAttribute('data-vote') });
        toast('投票已提交（本机不在出块轮次时会排队，等轮到再上链）', 'ok');
        await loadNodes(); renderPanel();
      });
    });
    p.querySelectorAll('[data-gov-penalty]').forEach(btn => {
      btn.onclick = () => act('惩戒提案', async () => {
        const r = await api('/api/chain/gov/penalty',
          { node_id: btn.getAttribute('data-gov-penalty') });
        toast(r.existed ? '已经有一份针对它的提案在投票中'
          : `已提案：把 ${short(btn.getAttribute('data-gov-penalty'), 12)} 降为观察者（按 ${(r.quorum || []).length} 个活跃验证者过半）`, 'ok');
        await loadNodes(); renderPanel();
      });
    });
    p.querySelectorAll('[data-gov-promote]').forEach(btn => {
      btn.onclick = () => act('复权提案', async () => {
        const r = await api('/api/chain/gov/promote',
          { node_id: btn.getAttribute('data-gov-promote') });
        toast(r.existed ? '已经有一份复权提案在投票中，直接投那份就行'
          : `已提案：把 ${short(btn.getAttribute('data-gov-promote'), 12)} 升回验证者（按 ${(r.quorum || []).length} 个验证者过半）`, 'ok');
        await loadNodes(); renderPanel();
      });
    });
    p.querySelectorAll('[data-gov-revoke]').forEach(btn => {
      btn.onclick = () => act('撤回提案', async () => {
        await api('/api/chain/gov/revoke', { proposal_id: btn.getAttribute('data-gov-revoke') });
        toast('已撤回（撤回交易上链后生效，别人不能再投这份）', 'ok');
        await loadNodes(); renderPanel();
      });
    });
    $('btnGovProp').onclick = () => act('提案', async () => {
      const target = ($('govTarget').value || '').trim();
      if (!target) throw new Error('先填目标节点 id');
      const r = await api('/api/chain/gov/propose', { target, value: $('govValue').value });
      toast(r.existed ? '同样内容已有一份提案在投票中，直接投那份就行'
        : `已提案 ${r.proposal_id}（quorum ${(r.quorum || []).length} 人，${r.ttl} 块内不投票就作废）`, 'ok');
      await loadNodes(); renderPanel();
    });
    $('btnSelfRole').onclick = () => act('切换本机角色', async () => {
      const want = (S.turn || {}).self_role === 'observer' ? 'validator' : 'observer';
      try {
        await api('/api/chain/node/role', { role: want });
      } catch (e) {
        // 多节点下改名单要走治理。R239：不再只丢一句提示就走人 ——
        // 升验证者直接替用户把复权提案提上（下一步就是投票），降级则让他自己决定投不投。
        if (want === 'validator') {
          const me = (S.node || {}).node_id || ((S.turn || {}).self_node) || '';
          if (me) {
            try {
              const r = await api('/api/chain/gov/promote', { node_id: me });
              toast(r.existed ? '已有一份复权提案在投票中，去治理区投赞成'
                : `已代你提交复权提案（quorum ${(r.quorum || []).length} 人）—— 过半同意后本机恢复出块`, 'ok');
              await loadNodes(); renderPanel();
              return;
            } catch (e2) { /* 落到下面那句提示 */ }
          }
          toast('多节点下升为验证者要先提案、过半同意（下方治理区）', 'bad');
          return;
        }
        throw e;
      }
      toast(want === 'validator' ? '本机已升为验证者，下一块起参与轮转'
        : '本机已降为观察者，只同步不出块', 'ok');
      await loadNodes(); renderPanel();
    });
    p.querySelectorAll('[data-role-toggle]').forEach(btn => {
      btn.onclick = () => act('改对端角色', async () => {
        const pid = btn.getAttribute('data-role-toggle');
        const role = btn.getAttribute('data-role');
        try {
          await api('/api/chain/peer/role', { peer_id: pid, role });
        } catch (e) {
          toast('多节点下改名单要走治理：在下方填目标节点 id 提案，过半同意后自动生效', 'bad');
          return;
        }
        toast(`已把 ${short(pid, 16)} 设为${role === 'validator' ? '验证者' : '观察者'}`, 'ok');
        await loadNodes(); renderPanel();
      });
    });
    $('btnPeerAdd').onclick = () => act('加入对端', async () => {
      const url = ($('peerUrl').value || '').trim();
      if (!url) throw new Error('先填节点地址');
      const r = await api('/api/chain/peer/add', {
        url, peer_token: ($('peerTok').value || '').trim(),
        self_url: (location.origin || '').replace(/\/$/, ''),
      });
      toast(`已加入 ${r.peer.peer_id}（对端高度 #${r.peer_info.height}）`, 'ok');
      await loadNodes(); renderPanel();
    });
    $('btnSync').onclick = () => act('同步', async () => {
      const r = await api('/api/chain/sync', {});
      const pulled = (r.report || []).reduce((a, x) => a + (x.pulled || 0), 0);
      toast(`同步完成：接入 ${pulled} 块`, 'ok');
      await refreshAll();
    });
    if ($('btnSyncPush')) $('btnSyncPush').onclick = () => act('同步并推送', async () => {
      const r = await api('/api/chain/sync', { push: true });
      const pulled = (r.report || []).reduce((a, x) => a + (x.pulled || 0), 0);
      const pushed = (r.report || []).reduce((a, x) => a + (x.pushed || 0), 0);
      toast(`同步：接入 ${pulled} 块 / 推送 ${pushed} 块`, 'ok');
      await refreshAll();
    });
    if ($('btnPeerDrop')) $('btnPeerDrop').onclick = () => act('移除', async () => {
      const last = (S.peers || [])[S.peers.length - 1];
      if (!last) return;
      await api('/api/chain/peer/remove', { peer_id: last.peer_id });
      toast('已移除 ' + last.peer_id, 'ok');
      await loadNodes(); renderPanel();
    });
  }

  function renderChainTab(p) {
    const s = S.stats || {};
    const v = S.verified;
    const t = S.turn || {};
    const myTurn = t.my_turn !== false;
    p.innerHTML = `
      <div class="grid2">
        <div class="stat"><i>链高度</i><b>${s.height ?? '—'}</b></div>
        <div class="stat"><i>已入块交易</i><b>${s.sealed_txs ?? '—'}</b></div>
        <div class="stat"><i>待打包</i><b>${s.pending ?? 0}</b></div>
        <div class="stat"><i>门牌号</i><b>${s.addresses ?? 0}</b></div>
      </div>
      <div class="kv"><span>摘要算法</span><b>${(s.hash_alg || '').toUpperCase()}</b></div>
      <div class="kv"><span>门牌号后缀</span><b>@${esc(s.addr_domain || '')}</b></div>
      <div class="kv"><span>节点数</span><b>${s.nodes ?? 1}</b></div>
      <div class="kv"><span>联盟对端</span><b>${(S.peers || []).length}</b></div>
      <div class="kv"><span>出块轮次</span><b>${myTurn
        ? '轮到本机'
        : '轮到 ' + esc(t.expected_name || t.expected_proposer || '—')}</b></div>
      ${t.self_role === 'observer' ? `<div class="kv"><span>本机角色</span><b style="color:#ffd79a">观察者 · 只同步不出块</b></div>` : ''}
      ${(t.behind || 0) > 0 ? `<div class="kv"><span>本机落后</span><b style="color:#ffd79a">${t.behind} 块 · 先点同步再出块</b></div>` : ''}
      <div class="kv"><span>链头</span><b class="mono">${esc(short(s.head_hash, 22))}</b></div>
      <div class="kv"><span>链头时间</span><b>${esc(fmtTs(s.head_ts))}</b></div>
      <div class="row stretch">
        <button class="primary" id="btnSeal"${myTurn ? '' : ' disabled style="opacity:.45;cursor:not-allowed"'}>出块</button>
        <button class="ok" id="btnVerify">校验整链</button>
      </div>
      ${v ? `<div class="hint" style="margin-top:12px">
        <b style="color:${v.ok ? '#9ff0cd' : '#ffb3b3'}">${v.ok ? '校验通过' : '校验失败'}</b>
        · ${v.height} 块 / ${v.tx_total} 笔交易 · ${esc(fmtTs(v.checked_at))}<br>
        ${v.checks.map(c => `${c.ok ? '✓' : '✕'} ${esc(c.name)}：${esc(c.detail)}`).join('<br>')}
      </div>` : '<div class="hint">「校验整链」会重算每个块头、Merkle 根、块签名与每笔交易摘要，并重放门牌号交易核对状态表。</div>'}
      <div class="hint">画面是第一视角的真实链条：螺旋向上 = 时间向前，方块越高 = 这块钱的交易越多。点方块可展开它自己的 Merkle 树。</div>
    `;
    $('btnSeal').onclick = () => act('出块', async () => {
      const t = S.turn || {};
      if (t.sync_needed) throw new Error(`本机落后 ${t.behind} 块，先同步对端再出块`);
      let r;
      try {
        r = await api('/api/chain/seal', {});
      } catch (e) {
        // 403 的 detail 是个对象（该谁出、几个验证者），409 的是落后信息；都翻成人话。
        let d = null;
        try { d = JSON.parse(e.message); } catch (_) { d = null; }
        if (d && d.error === 'out_of_sync') throw new Error(`本机落后 ${d.behind} 块，先同步对端再出块`);
        if (d && d.self_role === 'observer') throw new Error('本机是观察者，只同步不出块（在节点页可升为验证者）');
        if (d && d.expected) throw new Error(`#${d.height} 该 ${d.expected_name || d.expected} 出，不是本机轮次`);
        throw e;
      }
      if (!r.ok) throw new Error(r.error || '出块失败');
      toast(`已出块 #${r.height}（${r.tx_count} 笔）`, 'ok');
      await refreshAll();
    });
    $('btnVerify').onclick = () => act('校验', async () => {
      S.verified = await api('/api/chain/verify');
      renderPanel();
      toast(S.verified.ok ? '整链校验通过' : '整链校验失败', S.verified.ok ? 'ok' : 'bad');
    });
  }

  function renderBlockTab(p) {
    if (!S.detail) {
      p.innerHTML = `<div class="hint">还没有选区块。<br>在左边三维视图里点任意方块，
        就能看到这块的哈希、上一块链接、Merkle 根、出块签名，以及块内每笔交易。</div>`;
      return;
    }
    const d = S.detail, b = d.block;
    p.innerHTML = `
      <div class="kv"><span>高度</span><b>#${b.height}</b></div>
      <div class="kv"><span>块哈希</span><b class="mono">${esc(b.hash)}</b></div>
      <div class="kv"><span>上一块</span><b class="mono">${esc(short(b.prev_hash, 26))}</b></div>
      <div class="kv"><span>Merkle 根</span><b class="mono">${esc(b.merkle)}</b></div>
      <div class="kv"><span>交易数</span><b>${b.tx_count}</b></div>
      <div class="kv"><span>出块时间</span><b>${esc(fmtTs(b.ts))}</b></div>
      <div class="kv"><span>出块节点</span><b class="mono">${esc(short(b.proposer, 20))}</b></div>
      <div class="kv"><span>块签名</span><b style="color:${d.sig_ok ? '#9ff0cd' : '#ffb3b3'}">
        ${d.sig_ok ? 'Ed25519 验签通过' : '验签失败'}</b></div>
      <label>块内交易（点开看链上原文结构）</label>
      ${(d.txs || []).map(t => `
        <div class="item" data-tx="${esc(t.txid)}">
          <div class="t"><b>${esc(KIND_LABEL[t.kind] || t.kind)}</b>
            <span class="mono">#${t.idx}</span></div>
          <div class="s mono">${esc(short(t.txid, 26))} · ${esc(short(t.digest, 18))}</div>
        </div>`).join('') || '<div class="hint">空块</div>'}
      <div class="hint">上方三维视图里，这块旁边长出来的小圆点就是它的 Merkle 树：
        最下一层是每笔交易的摘要，逐层两两合并，顶端那颗就是 Merkle 根 ——
        改任何一笔，根就对不上。</div>
    `;
    p.querySelectorAll('[data-tx]').forEach(el => {
      el.onclick = () => { S.tab = 'block'; showTx(el.dataset.tx); };
    });
  }

  async function showTx(txid) {
    try {
      const t = await api('/api/chain/tx/' + encodeURIComponent(txid));
      const p = $('panel');
      p.innerHTML = `
        <div class="row"><button id="backBlk">← 回到区块</button></div>
        <div class="kv"><span>种类</span><b>${esc(KIND_LABEL[t.kind] || t.kind)}</b></div>
        <div class="kv"><span>交易 ID</span><b class="mono">${esc(t.txid)}</b></div>
        <div class="kv"><span>摘要 (${esc((S.stats && S.stats.hash_alg || 'sm3').toUpperCase())})</span>
          <b class="mono">${esc(t.digest)}</b></div>
        <div class="kv"><span>签名</span><b style="color:${t.sig_ok === true ? '#9ff0cd' : t.sig_ok === false ? '#ffb3b3' : '#8b9ab5'}">
          ${t.sig_ok === true ? '验签通过' : t.sig_ok === false ? '验签失败' : '未签名'}</b></div>
        <div class="kv"><span>所在块</span><b>${t.height != null ? '#' + t.height : '待打包'}</b></div>
        <label>链上载荷（只有登记信息与摘要，没有正文）</label>
        <div class="item"><div class="s mono" style="white-space:pre-wrap">${esc(JSON.stringify(t.payload, null, 2))}</div></div>
        <label>内容审核记录</label>
        <div class="item"><div class="s">${esc(t.audit && t.audit.result || 'pass')}
          ${t.audit && t.audit.hits && t.audit.hits.length ? '· 命中 ' + t.audit.hits.length + ' 项' : ''}</div></div>
      `;
      $('backBlk').onclick = () => { renderPanel(); };
    } catch (e) { toast(e.message, 'bad'); }
  }

  function renderAddrTab(p) {
    const list = S.addresses || [];
    p.innerHTML = `
      <label>登记门牌号（相当于世界里的门牌号，全局唯一、不可转让）</label>
      <input id="addrName" placeholder="例如 zhangsan（自动补 @${esc((S.stats && S.stats.addr_domain) || 'wb')}）">
      <input id="addrLabel" placeholder="显示名，例如 张三" style="margin-top:8px">
      <div class="row stretch"><button class="primary" id="btnReg">登记并入链</button></div>
      <div class="hint">登记时本机会为这个门牌号生成一对 Ed25519 密钥（私钥留在本机
        <span class="mono">.chain/addrs/</span>），之后每封邮件都由它签名，验链时逐笔验签。</div>
      <label style="margin-top:14px">已登记（${list.length}）</label>
      ${list.map(a => `
        <div class="item ${a.status === 'active' ? '' : 'sel'}" data-addr="${esc(a.addr)}">
          <div class="t"><b>${esc(a.addr)}</b>
            <span class="chip ${a.status === 'active' ? 'cyan' : 'bad'}">
              ${a.status === 'active' ? '有效' : '已撤销'}</span></div>
          <div class="s">${esc(a.display_name || '')}
            ${a.created_height ? '· 登记于 #' + a.created_height : '· 待入块'}
            ${a.revoked_height ? '· 撤销于 #' + a.revoked_height : ''}</div>
        </div>`).join('') || '<div class="hint">还没有门牌号。先登记一个，才能收发门牌号邮件。</div>'}
    `;
    const dom = (S.stats && S.stats.addr_domain) || 'wb';
    $('btnReg').onclick = () => act('登记', async () => {
      const name = ($('addrName').value || '').trim();
      if (!name) throw new Error('请填门牌号');
      const r = await api('/api/chain/address/register', {
        addr: name.includes('@') ? name : name + '@' + dom,
        display_name: ($('addrLabel').value || '').trim(),
      });
      toast(`门牌号 ${r.addr} 已登记并入块 #${r.height}`, 'ok');
      await refreshAll();
    });
    p.querySelectorAll('[data-addr]').forEach(el => {
      el.onclick = async () => {
        const r = await api('/api/chain/address/' + encodeURIComponent(el.dataset.addr));
        const p2 = $('panel');
        p2.innerHTML = `
          <div class="row"><button id="backA">← 返回列表</button></div>
          <div class="kv"><span>门牌号</span><b>${esc(r.addr)}</b></div>
          <div class="kv"><span>显示名</span><b>${esc(r.display_name || '—')}</b></div>
          <div class="kv"><span>状态</span><b>${r.status === 'active' ? '有效' : '已撤销'}</b></div>
          <div class="kv"><span>登记高度</span><b>${r.created_height ? '#' + r.created_height : '待入块'}</b></div>
          <div class="kv"><span>公钥</span><b class="mono">${esc(short(r.owner_pubkey, 30))}</b></div>
          <div class="kv"><span>邮件数</span><b>${r.mail_count}</b></div>
          <label>链上记录（${(r.txs || []).length}）</label>
          ${(r.txs || []).map(t => `<div class="item"><div class="t"><b>${esc(KIND_LABEL[t.kind] || t.kind)}</b>
            <span class="mono">#${t.height ?? '—'}</span></div>
            <div class="s mono">${esc(short(t.txid, 26))} · ${esc(fmtTs(t.ts))}</div></div>`).join('')}
          ${r.status === 'active' ? '<div class="row stretch"><button class="bad" id="btnRev">撤销这个门牌号</button></div>'
            : '<div class="hint">撤销是不可逆的终态：撤销后再往这个号发信会被拒。</div>'}
        `;
        $('backA').onclick = () => renderPanel();
        if ($('btnRev')) $('btnRev').onclick = () => act('撤销', async () => {
          const rr = await api('/api/chain/address/revoke', { addr: r.addr });
          toast(`${r.addr} 已撤销`, 'ok');
          await refreshAll();
        });
      };
    });
  }

  function renderMailTab(p) {
    const addrs = (S.addresses || []).filter(a => a.status === 'active').map(a => a.addr);
    const m = S.mail;
    p.innerHTML = `
      <label>写信（门牌号直投，正文留本机，摘要入链）</label>
      <select id="mFrom">${addrs.map(a => `<option ${a === S.myAddr ? 'selected' : ''}>${esc(a)}</option>`).join('') ||
        '<option value="">先登记门牌号</option>'}</select>
      <input id="mTo" placeholder="收件门牌号，例如 lisi@${esc((S.stats && S.stats.addr_domain) || 'wb')}" style="margin-top:8px">
      <input id="mSub" placeholder="主题" style="margin-top:8px">
      <textarea id="mBody" placeholder="正文。注意：链上只存摘要，正文不离开本机。" style="margin-top:8px"></textarea>
      <div style="display:flex;gap:8px;align-items:flex-start;margin-top:10px">
        <input type="checkbox" id="mBatch"${S.batchMail ? ' checked' : ''} style="width:auto;margin:2px 0 0 0;flex:0 0 auto">
        <span style="font-size:12px;line-height:1.5;color:#9db9d6">先攒着，稍后一起出块（同一块里几笔邮件，Merkle 树才有层级可看）</span>
      </div>
      <div class="row stretch">
        <button id="btnScan">预审</button>
        <button class="primary" id="btnSend">发送并入链</button>
      </div>
      <div id="scanOut"></div>
      ${(S.stats && S.stats.pending) ? `<div class="hint" style="color:#9ff0cd">现在有 ${S.stats.pending} 笔已入池、还没出块。
        去「链」页签点<b>出块</b>，它们会一起进下一个块。</div>` : ''}
      <div class="row" style="margin-top:14px">
        <button class="ok" data-folder="inbox" ${S.folder === 'inbox' ? 'disabled' : ''}>收件</button>
        <button class="ok" data-folder="sent" ${S.folder === 'sent' ? 'disabled' : ''}>已发出</button>
        <button id="btnReload">刷新</button>
      </div>
      <label>${S.folder === 'inbox' ? '收件' : '已发出'}（${(S.mails || []).length}）</label>
      ${(S.mails || []).map(x => `
        <div class="item" data-mail="${x.id}">
          <div class="t"><b>${esc(x.subject || '(无主题)')}</b>
            <span class="chip ${x.height ? 'cyan' : 'warn'}">${x.height ? '已入链 #' + x.height : '待入块'}</span></div>
          <div class="s">${esc(x.from_addr)} → ${esc(x.to_addr)} · ${esc(fmtTs(x.sent_at))}</div>
        </div>`).join('') || '<div class="hint">没有邮件。用上面的写信框给另一个门牌号发一封试试。</div>'}
      ${m ? `<label style="margin-top:14px">正在看：${esc(m.subject || '')}</label>
        <div class="item"><div class="s" style="white-space:pre-wrap;color:#e8eefc">${esc(m.body_text || '')}</div></div>
        <div class="kv"><span>发件</span><b>${esc(m.from_addr)}</b></div>
        <div class="kv"><span>收件</span><b>${esc(m.to_addr)}</b></div>
        <div class="kv"><span>正文摘要</span><b class="mono">${esc(short(m.body_digest, 28))}</b></div>
        <div class="kv"><span>链上高度</span><b>${m.height ? '#' + m.height : '待入块'}</b></div>
        <div class="kv"><span>交易</span><b class="mono">${esc(short(m.txid, 24))}</b></div>
        <div class="kv"><span>审核</span><b>${esc((m.audit && m.audit.result) || 'pass')}</b></div>
        <div class="hint">把这封邮件正文重新算一次 ${esc((S.stats && S.stats.hash_alg || 'sm3').toUpperCase())}，
          得到的就是上面的「正文摘要」；它已经在块 #${m.height || '—'} 里。
          这就是「这封邮件确实在这个时刻存在过、且没被改过」的可验证说法。</div>` : ''}
    `;
    if (!addrs.length) $('btnSend').disabled = $('btnScan').disabled = true;
    $('btnScan').onclick = () => act('预审', async () => {
      const r = await api('/api/chain/mail/scan', {
        subject: $('mSub').value, body: $('mBody').value });
      const out = $('scanOut');
      const color = r.result === 'block' ? '#ffb3b3' : r.result === 'review' ? '#ffd98a' : '#9ff0cd';
      out.innerHTML = `<div class="hint" style="color:${color}">预审结论：${
        r.result === 'block' ? '阻断（不宜入链）' : r.result === 'review' ? '提示复核（含个人敏感信息）' : '通过'}${
        r.hits.length ? '<br>' + r.hits.map(h => esc(h.word || (h.kind + ' ' + h.masked))).join('、') : ''}</div>`;
    });
    const mb = $('mBatch');
    if (mb) mb.onchange = () => { S.batchMail = !!mb.checked; };
    $('btnSend').onclick = () => act('发送', async () => {
      const batch = !!S.batchMail;
      const r = await api('/api/chain/mail/send', {
        from: $('mFrom').value, to: $('mTo').value,
        subject: $('mSub').value, body: $('mBody').value, seal: !batch });
      toast(batch
        ? `已入池（待打包 ${r.pending ?? 1} 笔）—— 去「链」页签点出块，它们一起进下一块`
        : `已发送并入链 #${r.height}`, 'ok');
      $('mSub').value = ''; $('mBody').value = ''; $('scanOut').innerHTML = '';
      S.folder = 'sent';
      await refreshAll();
    });
    p.querySelectorAll('[data-folder]').forEach(b => {
      b.onclick = async () => { S.folder = b.dataset.folder; S.mail = null; await loadMail(); renderPanel(); };
    });
    $('btnReload').onclick = () => act('刷新', async () => { await loadMail(); renderPanel(); });
    p.querySelectorAll('[data-mail]').forEach(el => {
      el.onclick = async () => {
        const d = await api(`/api/chain/mail/${el.dataset.mail}?addr=${encodeURIComponent(S.myAddr)}`);
        S.mail = d; renderPanel();
      };
    });
  }

  function renderGovTab(p) {
    const c = S.comp;
    if (!c) { p.innerHTML = '<div class="hint">读取合规面板…</div>'; return; }
    const ok = c.items.filter(i => i.ok).length;
    p.innerHTML = `
      <div class="score">
        <div class="badge ${ok === c.items.length ? '' : 'part'}">${c.score}</div>
        <div>
          <b style="font-size:12px">${ok === c.items.length ? '当前项全部满足' : '还有 ' + (c.items.length - ok) + ' 项待补'}</b>
          <div class="hint" style="margin-top:2px">逐项都由代码事实推出，点「重新核对」会重算。</div>
        </div>
      </div>
      ${c.items.map(i => `
        <div class="chk">
          <i class="dot ${i.ok ? '' : 'no'}"></i>
          <div class="c"><b>${esc(i.label)}</b>
            <p>${esc(i.detail)}</p>
            <p class="rule">${esc(i.policy || '')}</p></div>
        </div>`).join('')}
      <label style="margin-top:14px">区块链信息服务备案号（回填后本项转绿，写入也会入链）</label>
      <input id="fNo" value="${esc(c.filing.filing_no || '')}" placeholder="例如 京网信备 110108xxxxxxxxxxxxx 号">
      <input id="fOp" value="${esc(c.filing.operator || '')}" placeholder="运营主体名称" style="margin-top:8px">
      <div class="row stretch">
        <button class="primary" id="btnFiling">保存并写链</button>
        <button id="btnGoReload">重新核对</button>
      </div>
      <div class="hint" style="margin-top:10px;line-height:1.7">
        <b style="color:#bfdbfe">这个号只能你去申请，我不替你编</b>：备案号由属地网信办核发，随便填一个
        数字会进链、也进不得监管系统的对账。三步拿到它 ——<br>
        ① 在「区块链信息服务备案管理系统」用主体信息注册账号；<br>
        ② 提交本服务的信息：服务名称「${esc(c.filing.service_name || 'AI Workbench 门牌号存证服务')}」、
        运营主体「${esc(c.filing.operator || '（未填）')}」、节点类型「${esc(c.filing.node_role || '全节点')}」、
        服务地域「${esc(c.filing.region || '中华人民共和国境内')}」、数据留存 ${c.filing.retention_days || 180} 天；<br>
        ③ 审核通过后拿到形如「京网信备 110108xxxxxxxxxxxxx 号」的编号，粘到上面输入框 →「保存并写链」。
      </div>
      <div class="hint">没有代币、没有挖矿、没有交易撮合：交易种类白名单 ${Object.keys(c.kinds).length} 种，
        全部是登记与摘要锚定。链上不放正文，邮件与附件原文只在这台机器上。</div>
    `;
    $('btnFiling').onclick = () => act('保存备案', async () => {
      await api('/api/chain/compliance/filing', {
        filing_no: $('fNo').value, operator: $('fOp').value });
      toast('备案信息已保存并写链', 'ok');
      await refreshAll();
    });
    $('btnGoReload').onclick = () => act('核对', async () => { await loadCompliance(); renderPanel(); });
  }

  async function act(label, fn) {
    if (S.busy) return;
    S.busy = true;
    try { await fn(); } catch (e) {
      toast(label + '失败：' + e.message, 'bad');
    } finally { S.busy = false; }
  }

  /* ------------------------------------------------------------ 数据 */
  async function loadChain() {
    const r = await api('/api/chain/blocks?limit=200');
    S.blocks = r.items || [];
    S.stats = await api('/api/chain/stats');
    rebuildChain();
    const s = S.stats;
    $('foot').innerHTML = `${(s.hash_alg || '').toUpperCase()} 摘要 · 高度 <b>${s.height}</b>
      · 待打包 <b>${s.pending}</b> · 门牌号 <b>${s.addresses}</b> · 邮件 <b>${s.mails}</b>
      · 渲染最近 ${S.blocks.length} 块（真实链数据，无演示假数据）`;
    toggleEmpty();
  }

  // R242：链高 0 时给一句人话 + 一个能点的出口，别让用户对着一片黑猜
  function toggleEmpty() {
    const ce = $('chainEmpty');
    if (!ce) return;
    ce.style.display = S.blocks.length === 0 ? 'flex' : 'none';
  }

  async function firstSeal() {
    const b = $('btnFirstSeal'), h = $('ceHint');
    if (!b) return;
    b.disabled = true; h.className = 'ceh'; h.textContent = '正在铸块…';
    try {
      const r = await api('/api/chain/seal', {});
      h.textContent = `已铸第 ${r.height} 块 · 封装 ${r.tx_count ?? (r.txs || []).length} 笔交易 · 摘要 ${String(r.hash || '').slice(0, 12)}…`;
      await refreshAll();
      setTab('chain');
      if (S.blocks.length) toast(`第 ${r.height} 块已上链`, 'ok');
    } catch (e) {
      h.className = 'ceh err';
      h.textContent = (/login_required/.test(e.message)
        ? '需要登录后出块：右下「设置 → 账号」登录一次即可'
        : '铸块失败：' + e.message);
    } finally {
      b.disabled = false;
    }
  }

  async function loadAddresses() {
    const r = await api('/api/chain/addresses?limit=200');
    S.addresses = r.items || [];
    if (!S.myAddr && S.addresses.length) S.myAddr = S.addresses[0].addr;
  }

  async function loadMail() {
    const q = S.myAddr ? '&addr=' + encodeURIComponent(S.myAddr) : '';
    const r = await api(`/api/chain/mail/list?folder=${S.folder}${q}`);
    S.mails = r.items || [];
  }

  async function loadCompliance() { S.comp = await api('/api/chain/compliance'); }

  async function loadNodes() {
    const r = await api('/api/chain/peers');
    S.node = r.me || null;
    S.peers = r.items || [];
    S.fork = r.fork || null;
    S.turn = await api('/api/chain/validators');
    try { S.gov = (await api('/api/chain/gov')).items || []; } catch (e) { S.gov = []; }
    try { S.live = await api('/api/chain/liveness'); } catch (e) { S.live = null; }
    rebuildNodes();
  }

  async function selectBlock(height) {
    S.selected = height;
    highlight(height);
    try {
      S.detail = await api('/api/chain/block/' + height);
      buildMerkle(S.detail);
      const m = blockMeshOf(height);
      if (m) {
        // 不猛拉近：保持能同时看到方块与它上方的 Merkle 树，只把视线中心挪过去
        V.target = m.position.clone().add(new THREE.Vector3(0, 1.6, 0));
        V.dist = Math.max(34, Math.min(V.dist, 60));
      }
      setTab('block');
    } catch (e) { toast(e.message, 'bad'); }
  }

  async function refreshAll() {
    await loadChain();
    await loadAddresses();
    await loadMail();
    await loadCompliance();
    await loadNodes();
    if (S.selected) {
      S.detail = await api('/api/chain/block/' + S.selected);
      buildMerkle(S.detail);
      highlight(S.selected);
    }
    renderPanel();
  }

  document.querySelectorAll('.tabs button').forEach(b => {
    b.onclick = () => setTab(b.dataset.tab);
  });

  // R242：空态里的两个出口
  const _bf = document.getElementById('btnFirstSeal');
  if (_bf) _bf.onclick = firstSeal;
  const _ba = document.getElementById('btnAddrTab');
  if (_ba) _ba.onclick = () => setTab('addr');

  // 给取证脚本用的只读钩子（不改变任何行为）：页面渲染的是哪几条真实数据，
  // 测试直接读这个对象，避免「截图看着像」这种无法证伪的验收。
  window.WBCHAIN = {
    blocks: () => S.blocks.map(b => b.height),
    picked: () => pickables.length,
    treeNodes: () => gTree.children.length,
    state: () => ({ tab: S.tab, selected: S.selected, stats: S.stats,
                    verified: S.verified, comp: S.comp,
                    addrs: S.addresses.map(a => a.addr),
                    mails: S.mails.map(m => m.id),
                    node: S.node, peers: S.peers.map(x => ({ id: x.peer_id, h: x.height, ahead: x.ahead })),
                    fork: S.fork, nodeMarkers: gNodes ? gNodes.children.length : 0,
                    liveness: (S.live || {}).items || [],
                    takeover: (S.live || {}).takeover || null,
                    gov: (S.gov || []).map(g => ({ id: g.proposal_id, target: g.target,
                      value: g.value, yes: g.yes, no: g.no, quorum: (g.quorum || []).length,
                      status: g.status, apply: g.apply_height, applied: g.applied_height,
                      ttl: g.ttl, expires: g.expires_height, left: g.left_blocks,
                      proposer: g.proposer, revoked: g.revoked_height })),
                    turn: S.turn ? { n: (S.turn.validators || []).length,
                                     next: S.turn.next_height,
                                     expected: S.turn.expected_proposer,
                                     mine: S.turn.my_turn } : null }),
    select: h => selectBlock(h),
    tab: t => setTab(t),
    sync: () => api('/api/chain/sync', {}),
    addPeer: (url, tok) => api('/api/chain/peer/add', { url, peer_token: tok || '',
      self_url: (location.origin || '').replace(/\/$/, '') }),
  };

  (async () => {
    initGL();
    try {
      await refreshAll();
      setTab('chain');
      window.WBCHAIN.ready = true;    // 首屏（含节点层）加载完才置位，取证脚本据此再切页签
    } catch (e) {
      $('foot').textContent = '链数据读取失败：' + e.message;
    }
  })();
})();
