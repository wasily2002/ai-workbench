/* 加工仿真（R175）。
 *
 * 中间那把刀是按后端算出来的真实参数走的：n / vf / ap / ae 都来自 /api/machining，
 * 料也不是贴一张"被切过"的假图 —— 顶面是一个逐顶点的高度场，刀走到哪里、切到多深，
 * 那里的顶点就降到多深。铣平面、开槽、钻、锯、刻，用的是同一套去除逻辑，只是刀形和轨迹不同。
 */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const SCALE = 0.001;                 // mm → m
  const MAT_COLOR = {
    wood_pine: 0xb59567, wood_oak: 0xa9885c, mdf: 0xb9b2a4,
    alu6061: 0xb9c2cc, brass: 0xc9a44e, steel_q235: 0x8c929a,
    steel_45: 0x878d95, ss304: 0xa6adb6, acrylic: 0x9fb8c8, marble: 0xdcd8ce,
  };

  let S = {mat: 'wood_pine', L: 600, W: 400, T: 20, proc: 'cnc_face', vf: 1200,
           depth: 20, dia: 12, points: [], kerf: 2};
  let plan = null;

  /* ---------------- three ---------------- */
  const cv = $('cv');
  const renderer = new THREE.WebGLRenderer({canvas: cv, antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  if ('outputEncoding' in renderer && THREE.sRGBEncoding !== undefined) renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x070c16);

  const camera = new THREE.PerspectiveCamera(38, 1, 0.005, 40);
  const target = new THREE.Vector3(0, 0.01, 0);
  const orbit = {theta: -0.9, phi: 0.62, dist: 1.35};

  scene.add(new THREE.HemisphereLight(0xdfe9ff, 0x1b2436, 0.55));
  const key = new THREE.DirectionalLight(0xffffff, 1.05);
  key.position.set(0.8, 1.4, 0.9);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.bias = -0.00012;
  key.shadow.normalBias = 0.0012;      // 不设这两个，平坦料面会满屏麻点（自阴影走样）
  key.shadow.camera.left = -0.55; key.shadow.camera.right = 0.55;
  key.shadow.camera.top = 0.55; key.shadow.camera.bottom = -0.55;
  key.shadow.camera.updateProjectionMatrix();
  scene.add(key);
  const fill = new THREE.DirectionalLight(0x9fc2ff, 0.5);
  fill.position.set(-1, 0.7, -0.6);
  scene.add(fill);

  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(6, 6),
    new THREE.MeshStandardMaterial({color: 0x121a29, roughness: 0.95, metalness: 0.0})
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -0.002;
  floor.receiveShadow = true;
  scene.add(floor);

  /* ---------------- 毛坯：高度场 ---------------- */
  // 格距要够细：锯路只有 1.2 mm，网格太粗就采不到，锯缝会"看不见"
  const NX = 240, NZ = 160;
  let heights = null;         // 每个顶点的顶面高度（mm）
  let topMesh = null, sideMesh = null, geo = null;
  let bodyMat = null;

  function buildStock() {
    if (topMesh) { scene.remove(topMesh); topMesh.geometry.dispose(); }
    if (sideMesh) { scene.remove(sideMesh); sideMesh.geometry.dispose(); sideMesh = null; }

    heights = new Float32Array(NX * NZ);
    heights.fill(S.T);

    geo = new THREE.PlaneGeometry(1, 1, NX - 1, NZ - 1);
    // 平面默认在 XY，转到 XZ；同时把顶点坐标换成 mm → m 的世界尺度
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const ix = i % NX, iz = Math.floor(i / NX);
      const x = (ix / (NX - 1) - 0.5) * S.L * SCALE;
      const z = (iz / (NZ - 1) - 0.5) * S.W * SCALE;
      pos.setXYZ(i, x, S.T * SCALE, z);
    }
    geo.computeVertexNormals();
    // 顶点色：新切削面比原材料亮一档（真实铣过的面就是发白、有刀纹），
    // 这样"这块料真被削过"是一眼能看出来的，不靠贴图伪装。
    const cols = new Float32Array(pos.count * 3);
    cols.fill(1.0);
    geo.setAttribute('color', new THREE.BufferAttribute(cols, 3));

    bodyMat = new THREE.MeshStandardMaterial({
      color: MAT_COLOR[S.mat] || 0xb9b2a4,
      roughness: S.mat === 'alu6061' || S.mat === 'ss304' ? 0.42 : 0.82,
      metalness: ['alu6061', 'brass', 'steel_q235', 'steel_45', 'ss304'].includes(S.mat) ? 0.55 : 0.02,
      vertexColors: true,
      flatShading: false,
    });
    // 顶面纹理：白底，雕刻时按扫描进度把字形画上去
    if (!carveTexCanvas) {
      carveTexCanvas = document.createElement('canvas');
      carveTexCanvas.width = 512; carveTexCanvas.height = 342;
      carveTex = new THREE.CanvasTexture(carveTexCanvas);
      if (THREE.sRGBEncoding !== undefined) carveTex.encoding = THREE.sRGBEncoding;
      carveTex.anisotropy = 4;
    }
    const tcx = carveTexCanvas.getContext('2d');
    tcx.fillStyle = '#ffffff';
    tcx.fillRect(0, 0, carveTexCanvas.width, carveTexCanvas.height);
    carveTex.needsUpdate = true;
    bodyMat.map = carveTex;
    bodyMat.needsUpdate = true;

    topMesh = new THREE.Mesh(geo, bodyMat);
    topMesh.castShadow = true;
    topMesh.receiveShadow = false;   // 料面不接收自投影，否则平坦面上全是自阴影麻点
    scene.add(topMesh);

    // 侧面：一个跟最低高度走的盒子，避免高度场边缘露出「纸片」
    // 高度要略低于顶面（-0.2 mm）：和顶面齐平会 Z-fighting，从上看会看到盒子的顶盖而不是带纹理的加工面
    const hMin = S.T * SCALE - 0.0002;
    const side = new THREE.BoxGeometry(S.L * SCALE, hMin, S.W * SCALE);
    sideMesh = new THREE.Mesh(side, new THREE.MeshStandardMaterial({
      color: new THREE.Color(MAT_COLOR[S.mat] || 0xb9b2a4).multiplyScalar(0.72),
      roughness: 0.85, metalness: bodyMat.metalness,
    }));
    sideMesh.position.y = hMin / 2;
    sideMesh.castShadow = true;
    scene.add(sideMesh);

    fitCamera();
  }

  let userZoomed = false;
  function fitCamera() {
    // 按「把整块料装进画面」算距离，而不是拿最长边乘个系数：
    // 中栏是竖长的，横向视野比纵向窄，必须按 aspect 分别算再取大值。
    const fov = camera.fov * Math.PI / 180;
    const needV = S.W * SCALE / (2 * Math.tan(fov / 2));
    const needH = S.L * SCALE / (2 * Math.tan(fov / 2) * Math.max(camera.aspect, 0.3));
    orbit.dist = Math.max(0.35, Math.max(needV, needH) * 1.55);
    target.set(0, S.T * SCALE * 0.5, 0);
  }

  /* 切一刀：把 (x,z) 半径 r 内的顶点降到 yTop（mm）。平底刀=统一降，锥刀=按半径插值。 */
  function cutAt(xmm, zmm, yTopmm, rmm, conical) {
    const halfL = S.L / 2, halfW = S.W / 2;
    const cellL = S.L / (NX - 1), cellW = S.W / (NZ - 1);
    // 刀半径小于格距时（锯路 0.6 mm、刻刀 0.5 mm）至少影响一条顶点带，否则削了个寂寞
    const rUse = Math.max(rmm, Math.max(cellL, cellW) * 0.75);
    const gx = (xmm + halfL) / S.L * (NX - 1);
    const gz = (zmm + halfW) / S.W * (NZ - 1);
    const gr = rUse / cellL + 1.5;
    const pos = geo.attributes.position;
    const col = geo.attributes.color;
    let touched = false;
    const i0 = Math.max(0, Math.floor(gx - gr)), i1 = Math.min(NX - 1, Math.ceil(gx + gr));
    const j0 = Math.max(0, Math.floor(gz - gr)), j1 = Math.min(NZ - 1, Math.ceil(gz + gr));
    for (let j = j0; j <= j1; j++) {
      for (let i = i0; i <= i1; i++) {
        const idx = j * NX + i;
        const vx = (i / (NX - 1) - 0.5) * S.L;
        const vz = (j / (NZ - 1) - 0.5) * S.W;
        const d = Math.hypot(vx - xmm, vz - zmm);
        if (d > rUse) continue;
        let y = yTopmm;
        if (conical) y = yTopmm + (rUse > 0 ? (rUse - d) / rUse * 1.2 : 0);  // V 刀：中间深、边缘浅
        if (y < heights[idx]) { heights[idx] = Math.max(0, y); touched = true; }
        if (touched) {
          pos.setY(idx, heights[idx] * SCALE);
          const c = heights[idx] < S.T - 0.05 ? 1.12 : 1.0;   // 削过的地方略发白（新切削面）
          col.setXYZ(idx, c, c, c);
        }
      }
    }
    if (touched) { geo.attributes.position.needsUpdate = true; geo.attributes.color.needsUpdate = true; }
    return touched;
  }

  /* 雕刻不能只是"划几道扫描线"：真实刻字出来的是字形。
     所以先把文字用离屏 canvas 画成二值位图，走刀扫到哪一行，就把那一行里
     属于字形笔画的顶点削下去 —— 扫完板上就是字，而不是一片划痕。 */
  let carveMask = null, carveZ = null, carveArea = null;
  // 顶面纹理：每块料都贴一张"已加工面"的 canvas。雕刻时按扫描进度把字形画上去 ——
  // 0.8 mm 的槽在 600 mm 的板上只有 1 个像素深，纯靠几何看不出字，必须同时给纹理。
  let carveTexCanvas = null, carveTex = null, carveFull = null, carveDrawnRow = 0;

  function buildCarveMask(text) {
    // 画布直接代表刻字区（aw × ah mm），不画整块板 —— 后面贴图时再缩到板面中央
    const w = 240, h = 80;
    const c2 = document.createElement('canvas');
    c2.width = w; c2.height = h;
    const c = c2.getContext('2d');
    c.fillStyle = '#000'; c.fillRect(0, 0, w, h);
    c.fillStyle = '#fff';
    c.textAlign = 'center'; c.textBaseline = 'middle';
    c.font = 'bold 58px "Noto Sans SC","Microsoft YaHei",sans-serif';
    c.fillText(text, w / 2, h / 2, w * 0.94);

    // 同一套字形再画一份"木头上的刻痕"（贴图用）：深褐笔画 + 一圈描边
    // 描边是必要的：60 mm 高的字在整屏视角里只有十几个像素，不描边笔画会被 mip 糊掉
    const f = document.createElement('canvas');
    f.width = w; f.height = h;
    const fc = f.getContext('2d');
    fc.fillStyle = '#ffffff'; fc.fillRect(0, 0, w, h);
    fc.textAlign = 'center'; fc.textBaseline = 'middle';
    fc.font = 'bold 58px "Noto Sans SC","Microsoft YaHei",sans-serif';
    fc.lineWidth = 5; fc.strokeStyle = '#2b1a0a'; fc.strokeText(text, w / 2, h / 2, w * 0.94);
    fc.fillStyle = '#241404'; fc.fillText(text, w / 2, h / 2, w * 0.94);
    carveFull = f;

    const d = c.getImageData(0, 0, w, h).data;
    const data = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i++) data[i] = d[i * 4] > 110 ? 1 : 0;
    // 裁掉上下的空白行：字在画布中间，若不裁，刀要先在空白区扫好几秒才刻到字
    let r0 = h, r1 = 0;
    for (let j = 0; j < h; j++) {
      for (let i = 0; i < w; i++) {
        if (data[j * w + i]) { if (j < r0) r0 = j; if (j > r1) r1 = j; break; }
      }
    }
    if (r1 <= r0) { r0 = 0; r1 = h - 1; }
    return {w, h, data, r0, r1};
  }

  // 网格比字形笔画粗（格距 2.5 mm，笔画约 1.5 mm），所以不能拿 mask 去采样顶点，
  // 必须反过来：每个顶点都去 mask 里查自己的 ±2 格邻域，只要有笔画就削下去 ——
  // 等价于把字形膨胀半格，字才连得起来、不出现断笔。
  function revealCarve(zNow) {
    if (!carveMask || !carveArea) return;
    const {w, h, data, r0, r1} = carveMask;
    const aw = carveArea[0], ah = carveArea[1];
    const zOfRow = (r) => -ah / 2 + (r / (h - 1)) * ah;
    const za = zOfRow(r0), zb = zOfRow(r1);
    const p = Math.min(1, Math.max(0, (zNow - za) / ((zb - za) || 1)));
    const jDraw = Math.round(r0 + p * (r1 - r0));
    if (carveZ != null && jDraw <= carveZ) return;
    carveZ = jDraw;
    const pos = geo.attributes.position, col = geo.attributes.color;
    let touched = false;
    for (let j = r0; j <= jDraw; j++) {
      const zmm = zOfRow(j);
      for (let i = 0; i < w; i++) {
        if (!data[j * w + i]) continue;
        const xmm = -aw / 2 + (i / (w - 1)) * aw;
        const gi = Math.round((xmm + S.L / 2) / S.L * (NX - 1));
        const gj = Math.round((zmm + S.W / 2) / S.W * (NZ - 1));
        if (gi < 1 || gi >= NX - 1 || gj < 1 || gj >= NZ - 1) continue;
        for (let dj = -1; dj <= 1; dj++) {
          for (let di = -1; di <= 1; di++) {
            const idx = (gj + dj) * NX + (gi + di);
            const y = S.T - 0.8;
            if (y < heights[idx]) {
              heights[idx] = y;
              pos.setY(idx, y * SCALE);
              col.setXYZ(idx, 1.6, 1.55, 1.45);   // 刻口露白茬
              touched = true;
            }
          }
        }
      }
    }
    // 纹理同步：把刻到的那几行画到板面中央（0.8 mm 深坑靠几何看不出来，靠这个看）
    if (carveTexCanvas && carveFull) {
      const tc = carveTexCanvas.getContext('2d');
      const TW = carveTexCanvas.width, TH = carveTexCanvas.height;
      const dw = aw / S.L * TW, dh = ah / S.W * TH;
      const dx = (TW - dw) / 2, dy = (TH - dh) / 2;
      const srcH = Math.max(1, jDraw + 1);
      tc.drawImage(carveFull, 0, 0, w, srcH, dx, dy, dw, dh * srcH / h);
      if (carveTex) carveTex.needsUpdate = true;
    }
    if (touched) { pos.needsUpdate = true; col.needsUpdate = true; geo.computeVertexNormals(); }
    drawMini();
  }

  /* ---------------- 工作面俯视放大（细节窗） ---------------- */
  // 600 mm 的板在整屏视角里，0.8 mm 的刻槽只占 1 个像素 —— 所以必须给一个俯视细节窗，
  // 这也是真实 CAM 软件的常规做法（仿真 + 局部放大），不是给游戏加的装饰。
  const mini = $('mini'), mctx = mini ? mini.getContext('2d') : null;

  function drawMini() {
    if (!mctx) return;
    if (!carveMask || !carveArea || carveZ == null) { mini.classList.remove('on'); return; }
    mini.classList.add('on');
    const W = mini.width, H = mini.height;
    const aw = carveArea[0], ah = carveArea[1];
    const x0 = 6, y0 = 20, ww = W - 12, hh = H - 28;
    mctx.clearRect(0, 0, W, H);
    mctx.fillStyle = '#0b1424'; mctx.fillRect(0, 0, W, H);
    // 料面
    const base = '#' + (MAT_COLOR[S.mat] || 0xb9b2a4).toString(16).padStart(6, '0');
    mctx.fillStyle = base; mctx.fillRect(x0, y0, ww, hh);
    // 已刻部分
    const rows = carveZ + 1;
    if (rows > 0) {
      mctx.drawImage(carveFull, 0, 0, carveMask.w, rows,
                     x0, y0, ww, rows / carveMask.h * hh);
    }
    // 刀位十字
    const cx = x0 + (toolPos.x / aw + 0.5) * ww;
    const cy = y0 + (toolPos.y / ah + 0.5) * hh;
    mctx.strokeStyle = 'rgba(255,90,90,.9)';
    mctx.lineWidth = 1;
    mctx.beginPath();
    mctx.moveTo(cx - 5, cy); mctx.lineTo(cx + 5, cy);
    mctx.moveTo(cx, cy - 5); mctx.lineTo(cx, cy + 5);
    mctx.stroke();
    // 说明
    mctx.fillStyle = '#9fc0ff';
    mctx.font = '11px "Noto Sans SC",sans-serif';
    mctx.fillText('工作面俯视 · ' + aw + '×' + ah + ' mm', x0, 14);
    mctx.strokeStyle = 'rgba(120,160,220,.35)';
    mctx.strokeRect(x0, y0, ww, hh);
  }

  /* ---------------- 刀具 ---------------- */
  let toolGroup = null;
  function buildTool(kind, dia) {
    if (toolGroup) { scene.remove(toolGroup); toolGroup = null; }
    const g = new THREE.Group();
    const steel = new THREE.MeshStandardMaterial({color: 0xd7dde6, roughness: 0.32, metalness: 0.9});
    const dark = new THREE.MeshStandardMaterial({color: 0x39424f, roughness: 0.5, metalness: 0.7});
    const r = Math.max(dia / 2, 0.4) * SCALE;

    if (kind === 'mill') {
      const fl = new THREE.Mesh(new THREE.CylinderGeometry(r, r, 0.055, 16), steel);
      fl.position.y = 0.0275;
      g.add(fl);
      const shank = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.35, r * 1.35, 0.05, 16), dark);
      shank.position.y = 0.08;
      g.add(shank);
      // 刀齿：几片螺旋薄板，看得出在转
      for (let k = 0; k < 4; k++) {
        const t = new THREE.Mesh(new THREE.BoxGeometry(r * 0.28, 0.05, r * 0.20), steel);
        t.position.set(Math.cos(k * Math.PI / 2) * r * 0.86, 0.028, Math.sin(k * Math.PI / 2) * r * 0.86);
        t.rotation.y = k * Math.PI / 2;
        g.add(t);
      }
      g.userData.spin = true;
    } else if (kind === 'drill') {
      const body = new THREE.Mesh(new THREE.CylinderGeometry(r, r, 0.06, 14), steel);
      body.position.y = 0.036;
      g.add(body);
      const tip = new THREE.Mesh(new THREE.ConeGeometry(r, 0.016, 14), steel);
      tip.position.y = 0.004;
      tip.rotation.x = Math.PI;
      g.add(tip);
      g.userData.spin = true;
    } else if (kind === 'saw') {
      // 锯片要有明显露出：真实锯片直径远大于板厚，埋在料里就看不见在干什么
      const blade = new THREE.Mesh(new THREE.BoxGeometry(0.0016, 0.11, S.W * SCALE * 1.15), steel);
      blade.position.y = 0.055;
      g.add(blade);
      // 锯齿
      const n = 26;
      for (let k = 0; k < n; k++) {
        const tooth = new THREE.Mesh(new THREE.ConeGeometry(0.0016, 0.006, 4), steel);
        tooth.position.set(0, 0.003, -S.W * SCALE * 0.55 + k * (S.W * SCALE * 1.1 / (n - 1)));
        tooth.rotation.x = Math.PI;
        g.add(tooth);
      }
      g.userData.spin = false;
      g.userData.recip = true;          // 锯是往复，不是旋转
    } else if (kind === 'carve' || kind === 'laser') {
      // 刻刀真实直径 0.3–1 mm，按真实尺寸画在 600 mm 的板上就是一根看不见的线。
      // 显示半径抬到 2 mm 让它可辨，HUD 上标的仍是真实刀径。
      const rMin = Math.max(r, 0.002);
      const cone = new THREE.Mesh(new THREE.ConeGeometry(rMin * 1.6, 0.024, 10), steel);
      cone.position.y = 0.012;
      cone.rotation.x = Math.PI;
      g.add(cone);
      const holder = new THREE.Mesh(new THREE.CylinderGeometry(rMin, rMin * 0.7, 0.06, 10), dark);
      holder.position.y = 0.054;
      g.add(holder);
      g.userData.spin = kind !== 'laser';
      if (kind === 'laser') {
        const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.0004, 0.0004, 0.03, 6),
          new THREE.MeshBasicMaterial({color: 0xff5a5a, transparent: true, opacity: 0.55}));
        beam.position.y = -0.005;
        g.add(beam);
      }
    } else {
      const pad = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.8, r * 1.8, 0.012, 18), dark);
      pad.position.y = 0.006;
      g.add(pad);
      g.userData.spin = true;
    }
    // 主轴套：从刀柄一直往上伸出画面，让人一眼看出这是台机床在干活，不是玩具在飘
    const spindle = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.016, 0.30, 14),
      new THREE.MeshStandardMaterial({color: 0x2b3441, roughness: 0.55, metalness: 0.6}));
    spindle.position.y = 0.20;
    g.add(spindle);
    g.userData.kind = kind;
    toolGroup = g;
    scene.add(g);
    if (toolGroup) toolGroup.position.set(0, 0, 0);
  }

  /* ---------------- 轨迹播放 ---------------- */
  let segs = [], segIdx = 0, segT = 0, playing = false, speed = 1, lastMs = 0;
  let toolPos = {x: 0, y: 0, z: 0};

  function setPath(pts) {
    segs = [];
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const len = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
      if (len > 1e-6) segs.push({a, b, len});
    }
    segIdx = 0; segT = 0;
    toolPos = {x: pts[0][0], y: pts[0][1], z: pts[0][2]};
    if (toolGroup) toolGroup.position.set(toolPos.x * SCALE, (S.T + toolPos.z) * SCALE, toolPos.y * SCALE);
    // 真实进给 800 mm/min 表示这条 600 mm 的料要走 45 s —— 演示里没人愿意等。
    // 按「整条轨迹约 9 s 走完」自动定倍速，HUD 上标真实进给与倍速，不假装是 1:1 实时。
    const total = segs.reduce((s, x) => s + x.len, 0);
    const vf = Math.max(S.vf, 30);
    speed = Math.max(1, Math.min(240, Math.round(total * 60 / (vf * 6))));
    $('speed').textContent = speed + '×';
  }

  function tick(dt) {
    if (!playing || !segs.length) return;
    const vf = Math.max(S.vf, 30);                      // mm/min
    const adv = vf * speed * dt / 60;                     // mm 这一帧走多远
    let remain = adv;
    let guard = 0;
    while (remain > 0 && segIdx < segs.length && guard++ < 4000) {
      const s = segs[segIdx];
      const left = s.len - segT;
      if (remain < left) {
        segT += remain;
        remain = 0;
      } else {
        remain -= left;
        segIdx += 1;
        segT = 0;
      }
      const t = segIdx >= segs.length ? 1 : segT / s.len;
      const p = segs[Math.min(segIdx, segs.length - 1)];
      const x = p.a[0] + (p.b[0] - p.a[0]) * t;
      const y = p.a[1] + (p.b[1] - p.a[1]) * t;
      const z = p.a[2] + (p.b[2] - p.a[2]) * t;
      toolPos = {x, y, z};
      const kind = toolGroup ? toolGroup.userData.kind : 'mill';
      if (z < 0.01) {
        if (kind === 'carve' && carveMask && carveArea) {
          // 按扫描线显影字形，而不是整片削下去
          revealCarve(y);
        } else {
          // 刀尖在料内：料真的被削掉
          const rmm = (kind === 'saw' ? (S.kerf || 2) : Math.max(S.dia, 1)) / 2;
          const yTop = S.T + z;                    // z 是负的（切入），顶面降到 T+z
          cutAt(x, y, yTop, kind === 'saw' ? rmm : Math.max(rmm, 0.5), kind === 'carve');
        }
      }
      if (toolGroup) toolGroup.position.set(x * SCALE, (S.T + z) * SCALE, y * SCALE);
    }
    if (segIdx >= segs.length) {
      playing = false;
      if (toolGroup && toolGroup.userData.kind === 'carve' && carveMask && carveArea) revealCarve(carveArea[1] / 2);
      $('play').textContent = '▶ 重走';
      $('spin').textContent = '走刀完成';
    }
    const pct = Math.min(100, (segIdx / Math.max(1, segs.length)) * 100);
    $('prog').style.width = pct.toFixed(1) + '%';
    updateHud();
  }

  function updateHud() {
    const mm = (v) => (v >= 0 ? '+' : '') + v.toFixed(2);
    $('hud').innerHTML =
      '<div><span class="k">刀位</span><b>X ' + toolPos.x.toFixed(1) + '  Z ' + toolPos.y.toFixed(1) +
      '  切深 ' + (-toolPos.z).toFixed(2) + ' mm</b></div>' +
      '<div><span class="k">工艺</span><b>' + (S.procName || S.proc) + '</b></div>' +
      '<div><span class="k">进给</span><b>' + S.vf + ' mm/min · ' + speed + '× </b></div>' +
      '<div><span class="k">层 / 段</span><b>' + (plan && plan.steps ? '' : '') + segIdx + ' / ' + segs.length + '</b></div>';
  }

  /* ---------------- 交互：轨道 ---------------- */
  let drag = null;
  cv.addEventListener('pointerdown', (e) => { drag = {x: e.clientX, y: e.clientY}; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener('pointermove', (e) => {
    if (!drag) return;
    orbit.theta -= (e.clientX - drag.x) * 0.006;
    orbit.phi = Math.max(0.18, Math.min(1.45, orbit.phi - (e.clientY - drag.y) * 0.005));
    drag = {x: e.clientX, y: e.clientY};
  });
  cv.addEventListener('pointerup', () => { drag = null; });
  cv.addEventListener('wheel', (e) => {
    e.preventDefault();
    userZoomed = true;
    orbit.dist = Math.max(0.12, Math.min(6, orbit.dist * (1 + Math.sign(e.deltaY) * 0.1)));
  }, {passive: false});

  function updateCamera() {
    const r = orbit.dist;
    camera.position.set(
      target.x + r * Math.sin(orbit.phi) * Math.cos(orbit.theta),
      target.y + r * Math.cos(orbit.phi),
      target.z + r * Math.sin(orbit.phi) * Math.sin(orbit.theta)
    );
    camera.lookAt(target);
  }

  function resize() {
    const w = cv.clientWidth || 800, h = cv.clientHeight || 460;
    if (cv.width !== w || cv.height !== h) {
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      if (!userZoomed) fitCamera();      // 栏宽变了要重算，否则中栏一变窄料就出框
    }
  }

  let tPrev = performance.now();
  function loop(now) {
    const dt = Math.min(0.2, (now - tPrev) / 1000);
    tPrev = now;
    resize();
    if (playing) tick(dt);
    if (toolGroup && toolGroup.userData.spin && playing) {
      toolGroup.rotation.y += dt * 22;
    }
    if (toolGroup && toolGroup.userData.recip && playing) {
      toolGroup.position.y += Math.sin(now / 90) * 0.0012;
    }
    updateCamera();
    renderer.render(scene, camera);
    requestAnimationFrame(loop);
  }

  /* ---------------- 后端 ---------------- */
  async function jget(u) { const r = await fetch(u); return r.ok ? r.json() : null; }
  async function jpost(u, b) {
    const r = await fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
    return r.ok ? r.json() : null;
  }

  async function fillCatalog() {
    const d = await jget('/api/machining/catalog');
    if (!d) { $('msg').textContent = '材料库接口无响应'; return; }
    $('mat').innerHTML = d.mats.map((m) =>
      '<option value="' + m.key + '">' + m.name + '（vc ' + m.vc[0] + '–' + m.vc[1] + ' m/min）</option>'
    ).join('');
    $('mat').value = S.mat;
  }

  /* ---------------- 工序链 ---------------- */
  function renderPlan(p) {
    plan = p;
    const steps = p.steps || [];
    $('sum').innerHTML = '共 <b>' + steps.length + '</b> 道工序 · 纯切削 <b>' + (p.total_min || 0) +
      '</b> min ≈ ' + (p.total_h || 0) + ' h · ' + p.mat_name;
    $('steps').innerHTML = steps.map((s, i) =>
      '<div class="step" data-i="' + i + '">' +
      '<div class="t"><b>' + (i + 1) + '. ' + (s.label || s.proc) + '</b><span>' +
      (s.time_min != null ? s.time_min + ' min' : '') + '</span></div>' +
      '<div class="p">' + params(s) + '</div>' +
      (s.why ? '<div class="w">' + s.why + '</div>' : '') +
      '</div>').join('');
    $('steps').querySelectorAll('.step').forEach((el) => {
      el.onclick = () => selectStep(+el.dataset.i);
    });
    $('notes').textContent = (p.notes || []).join(' · ');
    if (steps.length) selectStep(0);
  }

  function params(s) {
    const bits = [];
    if (s.tool) bits.push(s.tool);
    if (s.dia != null) bits.push('Ø' + s.dia + ' mm');
    if (s.n != null) bits.push(s.n + ' r/min');
    if (s.vf != null) bits.push('vf ' + s.vf + ' mm/min');
    if (s.ap != null) bits.push('ap ' + s.ap + ' mm');
    if (s.ae != null) bits.push('ae ' + s.ae + ' mm');
    if (s.mrr_cm3 != null) bits.push('MRR ' + s.mrr_cm3 + ' cm³/min');
    if (s.feed_mm_min != null) bits.push('进给 ' + s.feed_mm_min + ' mm/min');
    if (s.kerf != null) bits.push('锯路 ' + s.kerf + ' mm');
    if (s.depth != null) bits.push('深 ' + s.depth + ' mm');
    if (s.ra != null) bits.push('Ra ' + s.ra + ' μm');
    if (s.tol != null) bits.push('±' + s.tol + ' mm');
    return bits.join(' · ') || '—';
  }

  async function selectStep(i) {
    const s = plan && plan.steps[i];
    if (!s) return;
    document.querySelectorAll('.step').forEach((el) => el.classList.toggle('on', +el.dataset.i === i));
    const kind = s.kind || 'mill';
    S.proc = s.proc; S.procName = s.label;
    S.vf = s.vf || s.feed_mm_min || 800;
    S.dia = s.dia || (kind === 'saw' ? (s.kerf || 2) : 6);
    S.kerf = s.kerf != null ? s.kerf : (kind === 'saw' ? S.dia : 0);
    // 切穿类工艺（锯/激光/水刀/线切割）就是要切到底；铣削按 ap 叠加分层
    const through = ['saw', 'laser', 'waterjet', 'edm'].includes(kind);
    S.depth = s.depth != null ? s.depth
      : (through ? S.T : Math.min(S.T, (s.ap || 1) * 3));
    buildTool(kind === 'lathe' ? 'mill' : kind, S.dia);
    if (kind !== 'carve') { userZoomed = false; fitCamera(); }   // 从刻字近景切回全景

    // 复位毛坯再走这一刀
    heights.fill(S.T);
    const pos = geo.attributes.position;
    const col = geo.attributes.color;
    for (let k = 0; k < pos.count; k++) { pos.setY(k, S.T * SCALE); col.setXYZ(k, 1, 1, 1); }
    geo.attributes.position.needsUpdate = true;
    geo.attributes.color.needsUpdate = true;
    geo.computeVertexNormals();
    if (carveTexCanvas && carveTex) {
      const tc0 = carveTexCanvas.getContext('2d');
      tc0.fillStyle = '#ffffff';
      tc0.fillRect(0, 0, carveTexCanvas.width, carveTexCanvas.height);
      carveTex.needsUpdate = true;
    }
    segs = []; playing = false;
    $('play').textContent = '▶ 走刀';
    $('prog').style.width = '0%';

    // 刻字时先把文字烧成字形位图（走刀按扫描线显影，板上真出字）
    carveZ = null;
    if (kind === 'carve') {
      // 只取"刻字/雕刻"之后写的那段字，别把前面"铣平面、开槽"当成要刻的内容
      const txt = $('prompt').value || '';
      const m = txt.match(/刻[字花图号]?\s*[:：]?\s*([^\s、，,。；;]{1,12})/);
      let raw = (m ? m[1] : '').replace(/[、，,\s]+/g, ' ').trim();
      if (raw.length < 2) raw = '';       // 只捕到「字/图/花」这种词头，当没写，用默认字
      carveMask = buildCarveMask(raw || '加工仿真');
    } else {
      carveMask = null;
    }

    const p = await jpost('/api/machining/path', {
      mat: S.mat, proc: s.proc, L: S.L, W: S.W, T: S.T,
      dia: S.dia, ap: s.ap || 1, ae: s.ae || S.dia, depth: S.depth,
    });
    carveArea = (p && p.area) || null;
    if (p && p.points && p.points.length && kind === 'carve' && carveMask && carveArea) {
      // 刀只在有字的那几行之间扫（真实刻字也是空程快移后从第一行开刻）
      const ah = carveArea[1], h = carveMask.h;
      const zRow = (r) => -ah / 2 + (r / (h - 1)) * ah;
      const za = zRow(carveMask.r0), zb = zRow(carveMask.r1);
      p.points.forEach((pt) => {
        const t = (pt[1] + ah / 2) / ah;
        pt[1] = za + Math.max(0, Math.min(1, t)) * (zb - za);
      });
    }
    if (p && p.points && p.points.length) {
      setPath(p.points);
      $('spin').textContent = '已就绪 · ' + p.points.length + ' 个刀位点';
      $('why').textContent = s.why || '';
      if (kind === 'carve') {
        // 刻字细节只有毫米级，全景看不出来：自动俯视拉近到字上，跟干活时凑近看一样。
        // 置 userZoomed=true，免得 resize 里的自动取景把距离又拉回全景。
        userZoomed = true;
        orbit.phi = 0.42; orbit.theta = -1.15;
        orbit.dist = 0.90;           // 视野约 340 mm，刚好装下 300×100 的刻字区
        target.set(0, S.T * SCALE, 0);
      }
    } else {
      // 折弯/车削这类没有铣削刀路的，如实说，不假装有
      $('spin').textContent = (p && p.detail) || '这种工艺没有走刀轨迹（例如折弯、车削），不画假刀路';
      segs = [];
    }
    updateHud();
  }

  /* ---------------- 事件 ---------------- */
  $('go').onclick = async () => {
    S.mat = $('mat').value;
    S.L = Math.max(20, +$('L').value || 600);
    S.W = Math.max(20, +$('W').value || 400);
    S.T = Math.max(0.5, +$('T').value || 20);
    const prompt = $('prompt').value.trim();
    $('msg').textContent = '正在按材料与工艺算参数…';
    const p = await jpost('/api/machining/plan', {mat: S.mat, L: S.L, W: S.W, T: S.T, prompt});
    if (!p || !p.ok) { $('msg').textContent = '生成失败：' + ((p && (p.detail || p.error)) || '接口无响应'); return; }
    buildStock();
    renderPlan(p);
    $('msg').textContent = '已按 ' + p.mat_name + ' 的实际切削速度生成 ' + p.steps.length + ' 道工序';
  };

  $('play').onclick = () => {
    if (!segs.length) return;
    if (!playing) { playing = true; $('play').textContent = '⏸ 暂停'; lastMs = performance.now(); }
    else { playing = false; $('play').textContent = '▶ 继续'; }
  };
  $('reset').onclick = () => {
    playing = false;
    $('play').textContent = '▶ 走刀';
    $('prog').style.width = '0%';
    heights.fill(S.T);
    const pos = geo.attributes.position;
    const col = geo.attributes.color;
    for (let k = 0; k < pos.count; k++) { pos.setY(k, S.T * SCALE); col.setXYZ(k, 1, 1, 1); }
    geo.attributes.position.needsUpdate = true;
    geo.attributes.color.needsUpdate = true;
    geo.computeVertexNormals();
    if (carveTexCanvas && carveTex) {
      const tc0 = carveTexCanvas.getContext('2d');
      tc0.fillStyle = '#ffffff';
      tc0.fillRect(0, 0, carveTexCanvas.width, carveTexCanvas.height);
      carveTex.needsUpdate = true;
    }
    if (segs.length) setPath(segs.map((x) => x.a).concat([segs[segs.length - 1].b]));
  };
  $('speed').onclick = () => {
    speed = speed >= 8 ? 1 : speed * 2;
    $('speed').textContent = speed + '×';
  };
  $('stepBtn').onclick = () => {
    if (!segs.length) return;
    playing = false;
    // 走完一段就停：推进到下一段的起点
    segIdx = Math.min(segs.length, segIdx + 1);
    if (segIdx >= segs.length) { $('spin').textContent = '已到最后一段'; return; }
    const s = segs[segIdx];
    toolPos = {x: s.a[0], y: s.a[1], z: s.a[2]};
    if (s.a[2] < 0.01) {
      const kind = toolGroup ? toolGroup.userData.kind : 'mill';
      const rmm = Math.max(S.dia, 1) / 2;
      cutAt(s.a[0], s.a[1], S.T + s.a[2], rmm, kind === 'carve');
    }
    if (toolGroup) toolGroup.position.set(s.a[0] * SCALE, (S.T + s.a[2]) * SCALE, s.a[1] * SCALE);
    $('prog').style.width = (segIdx / segs.length * 100).toFixed(1) + '%';
    updateHud();
  };

  $('export').onclick = () => {
    if (!plan) { $('msg').textContent = '先生成工序链'; return; }
    const lines = [];
    lines.push('# 加工工艺卡 · ' + plan.mat_name + ' ' + S.L + '×' + S.W + '×' + S.T + ' mm');
    lines.push('');
    lines.push('- 生成：AI 工作台 R175 加工仿真');
    lines.push('- 说明：时间为纯切削时间，不含装夹/换刀/测量；实际报 ×1.3–1.6');
    lines.push('- 精度：该工艺常规可达值');
    lines.push('');
    lines.push('| # | 工序 | 刀具 | 参数 | 时间 | 可达 Ra | 公差 |');
    lines.push('|---|---|---|---|---|---|---|');
    plan.steps.forEach((s, i) => {
      lines.push('| ' + (i + 1) + ' | ' + (s.label || s.proc) + ' | ' + (s.tool || '') + ' | ' +
        params(s).replace(/\|/g, '/') + ' | ' + (s.time_min != null ? s.time_min + ' min' : '') + ' | ' +
        (s.ra != null ? s.ra + ' μm' : '') + ' | ' + (s.tol != null ? '±' + s.tol + ' mm' : '') + ' |');
    });
    lines.push('');
    lines.push('合计纯切削：' + plan.total_min + ' min（' + plan.total_h + ' h）');
    lines.push('');
    (plan.notes || []).forEach((n) => lines.push('- ' + n));
    const blob = new Blob([lines.join('\n')], {type: 'text/markdown;charset=utf-8'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = '工艺卡-' + plan.mat_name + '-' + S.L + 'x' + S.W + 'x' + S.T + '.md';
    a.click();
    URL.revokeObjectURL(a.href);
  };

  document.querySelectorAll('#feats button').forEach((b) => {
    b.onclick = () => {
      b.classList.toggle('on');
      const on = Array.from(document.querySelectorAll('#feats button.on')).map((x) => x.dataset.f);
      $('prompt').value = on.join('、');
    };
  });

  /* ---------------- 启动 ---------------- */
  // 取证用出口：外部能读到当前材料、工序链、以及高度场被削掉了多少（证明料真被削）
  window.__mach = {
    scene, renderer,
    // 诊断用：把顶面纹理整张填成某色，验证 map 是否真的上屏
    fillTest: (c) => {
      if (!carveTexCanvas) return false;
      const tc = carveTexCanvas.getContext('2d');
      tc.fillStyle = c || '#ff0000';
      tc.fillRect(0, 0, carveTexCanvas.width, carveTexCanvas.height);
      if (carveTex) carveTex.needsUpdate = true;
      return true;
    },
    dbg: () => ({
      hasMap: !!(bodyMat && bodyMat.map),
      mapSize: bodyMat && bodyMat.map ? [bodyMat.map.image.width, bodyMat.map.image.height] : null,
      uv: geo ? geo.attributes.uv.count : 0,
      vcol: !!(bodyMat && bodyMat.vertexColors),
      hasUv2: !!(geo && geo.attributes.uv2),
      texCanvasNDC: (() => {
        if (!bodyMat || !bodyMat.map || !bodyMat.map.image) return null;
        const c = bodyMat.map.image.getContext('2d');
        const d = c.getImageData(0, Math.floor(c.canvas.height * 0.5), c.canvas.width, 1).data;
        let dark = 0;
        for (let i = 0; i < d.length; i += 4) if (d[i] < 150) dark++;
        return {w: c.canvas.width, darkPx: dark};
      })(),
    }),
    get state() { return {mat: S.mat, L: S.L, W: S.W, T: S.T, proc: S.proc,
                          vf: S.vf, dia: S.dia, segs: segs.length, segIdx, playing}; },
    get plan() { return plan; },
    heights: () => Array.from(heights || []),
    carve: () => ({mask: !!carveMask, area: carveArea, z: carveZ,
                   hit: carveMask ? carveMask.data.reduce((a, b) => a + b, 0) : 0}),
    carveStat: () => {
      if (!heights) return null;
      let n = 0, i0 = 1e9, i1 = -1, j0 = 1e9, j1 = -1;
      for (let j = 0; j < NZ; j++) for (let i = 0; i < NX; i++) {
        if (S.T - heights[j * NX + i] > 0.3) {
          n++; if (i < i0) i0 = i; if (i > i1) i1 = i;
          if (j < j0) j0 = j; if (j > j1) j1 = j;
        }
      }
      return {n, i0, i1, j0, j1, NX, NZ};
    },
    removed: () => {
      if (!heights) return {frac: 0, avg: 0, maxDepth: 0};
      let n = 0, sum = 0, maxd = 0;
      for (let i = 0; i < heights.length; i++) {
        const d = S.T - heights[i];
        if (d > 0.01) { n++; sum += d; if (d > maxd) maxd = d; }
      }
      return {frac: +(n / heights.length * 100).toFixed(2),
              avg: +(n ? sum / n : 0).toFixed(2), maxDepth: +maxd.toFixed(2)};
    },
    minY: () => heights ? +Math.min.apply(null, heights).toFixed(2) : null,
  };

  fillCatalog().then(() => {
    S.mat = $('mat').value;
    buildStock();
    buildTool('mill', 12);
    updateHud();
    requestAnimationFrame(loop);
    // 首屏直接给一条最常见的工序链，不用先点按钮才知道这页在干什么
    $('go').click();
  });
})();
