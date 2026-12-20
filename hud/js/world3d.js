/* AI Workbench 三维世界（第一人称）
 * ------------------------------------------------------------------
 * 目标：像 CS / 迷你世界那样在世界里走动 —— WASD 移动、空格跳、C 蹲、
 * Shift 跑、E 交互、F 放下；能走进建筑物；图书馆里能把书从架上拿下来、
 * 打开、像真书一样翻页（带翻页声）。
 *
 * 设计约束
 * - 不引外网 CDN：three 用本地 /static/vendor/three.min.js，声音全部用
 *   WebAudio 现场合成（脚步/跳跃/落地/拿起/翻页/界面），不带音频素材。
 * - 分辨率可调：渲染缩放 0.5–2.0，配合阴影开关、可见距离，形成"流畅/标准/精细"档。
 * - 键位全部可改：写 localStorage(wb_world_settings)，Esc 打开设置。
 * ------------------------------------------------------------------ */
(function () {
  'use strict';

  // ---------------------------------------------------------------- 设置
  const DEFAULT_SETTINGS = {
    keys: {
      forward: 'KeyW', back: 'KeyS', left: 'KeyA', right: 'KeyD',
      jump: 'Space', crouch: 'KeyC', sprint: 'ShiftLeft',
      interact: 'KeyE', drop: 'KeyF', settings: 'Escape', view: 'KeyV',
    },
    sens: 1.0,          // 鼠标灵敏度倍数
    fov: 78,            // 视野
    renderScale: 1.0,   // 渲染缩放（分辨率精细度）
    shadows: true,      // 阴影
    volume: 0.7,        // 音量
    invertY: false,
    view: 'first',      // first | third（第一人称 / 第三人称）
  };
  const KEY_LABELS = {
    forward: '前进', back: '后退', left: '左移', right: '右移', jump: '跳跃',
    crouch: '蹲下（按住）', sprint: '奔跑（按住）', interact: '交互 / 拿起',
    drop: '放下 / 放回', settings: '设置 / 暂停', view: '切换视角',
  };
  const SKEY = 'wb_world_settings';
  let cfg = loadSettings();

  function loadSettings() {
    try {
      const raw = JSON.parse(localStorage.getItem(SKEY) || '{}');
      return {
        ...DEFAULT_SETTINGS, ...raw,
        keys: { ...DEFAULT_SETTINGS.keys, ...(raw.keys || {}) },
      };
    } catch (e) { return JSON.parse(JSON.stringify(DEFAULT_SETTINGS)); }
  }
  function saveSettings() {
    try { localStorage.setItem(SKEY, JSON.stringify(cfg)); } catch (e) { /* 隐私模式 */ }
  }
  function keyName(code) {
    return code.replace(/^Key/, '').replace(/^Digit/, '').replace('ShiftLeft', 'Shift')
      .replace('ShiftRight', '右 Shift').replace('ControlLeft', 'Ctrl').replace('ControlRight', '右 Ctrl');
  }

  // ---------------------------------------------------------------- 声音（WebAudio 合成）
  const Audio = {
    ctx: null, master: null, ready: false,
    init() {
      if (this.ready) return;
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      this.ctx = new AC();
      this.master = this.ctx.createGain();
      this.master.gain.value = cfg.volume;
      this.master.connect(this.ctx.destination);
      this.ready = true;
    },
    resume() { if (this.ctx && this.ctx.state === 'suspended') this.ctx.resume(); },
    setVolume(v) { if (this.master) this.master.gain.value = v; },
    noise(dur) {
      const n = Math.max(1, Math.floor(this.ctx.sampleRate * dur));
      const buf = this.ctx.createBuffer(1, n, this.ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n);
      const src = this.ctx.createBufferSource();
      src.buffer = buf;
      return src;
    },
    _env(node, peak, attack, decay) {
      const g = this.ctx.createGain();
      const t = this.ctx.currentTime;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(Math.max(0.0002, peak), t + attack);
      g.gain.exponentialRampToValueAtTime(0.0001, t + attack + decay);
      node.connect(g); g.connect(this.master);
      return g;
    },
    step(run) {
      if (!this.ready) return;
      const src = this.noise(0.11);
      const bp = this.ctx.createBiquadFilter();
      bp.type = 'bandpass'; bp.frequency.value = run ? 1200 : 900; bp.Q.value = 0.9;
      src.connect(bp);
      this._env(bp, run ? 0.055 : 0.038, 0.004, 0.09);
      src.start();
    },
    jump() {
      if (!this.ready) return;
      const o = this.ctx.createOscillator();
      o.type = 'sine';
      o.frequency.setValueAtTime(240, this.ctx.currentTime);
      o.frequency.exponentialRampToValueAtTime(420, this.ctx.currentTime + 0.13);
      this._env(o, 0.045, 0.01, 0.14); o.start(); o.stop(this.ctx.currentTime + 0.2);
    },
    land() {
      if (!this.ready) return;
      const src = this.noise(0.16);
      const lp = this.ctx.createBiquadFilter();
      lp.type = 'lowpass'; lp.frequency.value = 380;
      src.connect(lp); this._env(lp, 0.075, 0.004, 0.14); src.start();
    },
    pick() {
      if (!this.ready) return;
      [660, 990].forEach((f, i) => {
        const o = this.ctx.createOscillator();
        o.type = 'triangle'; o.frequency.value = f;
        const t = this.ctx.currentTime + i * 0.07;
        const g = this.ctx.createGain();
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(0.05, t + 0.01);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.12);
        o.connect(g); g.connect(this.master);
        o.start(t); o.stop(t + 0.14);
      });
    },
    drop() {
      if (!this.ready) return;
      const o = this.ctx.createOscillator();
      o.type = 'triangle';
      o.frequency.setValueAtTime(420, this.ctx.currentTime);
      o.frequency.exponentialRampToValueAtTime(200, this.ctx.currentTime + 0.12);
      this._env(o, 0.04, 0.01, 0.12); o.start(); o.stop(this.ctx.currentTime + 0.16);
    },
    /* 纸质翻页：两段带通噪声 + 轻微衰减，听感接近纸页划过 */
    page(dir) {
      if (!this.ready) return;
      const now = this.ctx.currentTime;
      const src = this.noise(0.34);
      const bp = this.ctx.createBiquadFilter();
      bp.type = 'bandpass'; bp.Q.value = 0.7;
      bp.frequency.setValueAtTime(dir > 0 ? 1400 : 900, now);
      bp.frequency.exponentialRampToValueAtTime(dir > 0 ? 520 : 1500, now + 0.3);
      src.connect(bp);
      const g = this.ctx.createGain();
      g.gain.setValueAtTime(0.0001, now);
      g.gain.exponentialRampToValueAtTime(0.085, now + 0.045);
      g.gain.exponentialRampToValueAtTime(0.012, now + 0.16);
      g.gain.exponentialRampToValueAtTime(0.055, now + 0.22);
      g.gain.exponentialRampToValueAtTime(0.0001, now + 0.33);
      bp.connect(g); g.connect(this.master);
      src.start(now);
    },
    click() {
      if (!this.ready) return;
      const o = this.ctx.createOscillator();
      o.type = 'square'; o.frequency.value = 880;
      this._env(o, 0.02, 0.004, 0.05); o.start(); o.stop(this.ctx.currentTime + 0.08);
    },
  };

  // ---------------------------------------------------------------- DOM
  const $ = (id) => document.getElementById(id);
  const canvas = $('scene');
  const hud = $('hud');
  const hintEl = $('hint');
  const holdEl = $('hold');
  const statEl = $('stat');
  const startEl = $('start');
  const pauseEl = $('pause');
  const readEl = $('reader');
  const crossEl = $('cross');

  // ---------------------------------------------------------------- 三维场景
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.outputEncoding = THREE.LinearEncoding;  // 线性直出：深色才够深，避免泛白
  renderer.shadowMap.enabled = cfg.shadows;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x060b16);
  scene.fog = new THREE.Fog(0x060b16, 26, 78);

  const camera = new THREE.PerspectiveCamera(cfg.fov, 1, 0.05, 400);
  camera.rotation.order = 'YXZ';

  // 灯光：半球环境 + 一盏带阴影的"月光" + 图书馆内部暖光
  const hemi = new THREE.HemisphereLight(0x9ec3ff, 0x0a1020, 0.95);
  scene.add(hemi);
  const moon = new THREE.DirectionalLight(0xbcd6ff, 1.3);
  moon.position.set(18, 26, 12);
  moon.castShadow = cfg.shadows;
  moon.shadow.mapSize.set(2048, 2048);
  moon.shadow.camera.left = -30; moon.shadow.camera.right = 30;
  moon.shadow.camera.top = 30; moon.shadow.camera.bottom = -30;
  moon.shadow.camera.far = 90;
  moon.shadow.bias = -0.0006;
  scene.add(moon);

  const world = new THREE.Group();
  scene.add(world);

  const colliders = [];      // {minX,maxX,minY,maxY,minZ,maxZ}
  const interactables = [];  // {mesh, kind, ...}

  function addCollider(x1, x2, y1, y2, z1, z2) {
    colliders.push({ minX: Math.min(x1, x2), maxX: Math.max(x1, x2), minY: Math.min(y1, y2), maxY: Math.max(y1, y2), minZ: Math.min(z1, z2), maxZ: Math.max(z1, z2) });
  }

  const MAT = {
    floor: new THREE.MeshStandardMaterial({ color: 0x1c2437, roughness: 0.95, metalness: 0.05 }),
    plaza: new THREE.MeshStandardMaterial({ color: 0x1a2133, roughness: 0.85 }),
    wall: new THREE.MeshStandardMaterial({ color: 0x27334f, roughness: 0.8 }),
    wallLit: new THREE.MeshStandardMaterial({ color: 0x35486e, roughness: 0.7 }),
    glass: new THREE.MeshStandardMaterial({ color: 0x2f6bff, roughness: 0.2, metalness: 0.3, transparent: true, opacity: 0.35 }),
    wood: new THREE.MeshStandardMaterial({ color: 0x6b4a2f, roughness: 0.85 }),
    floorWood: new THREE.MeshStandardMaterial({ color: 0x3c2b1c, roughness: 0.92 }),
    lampWarm: new THREE.MeshStandardMaterial({ color: 0xffd9a0, emissive: 0xffd9a0, emissiveIntensity: 1.2, roughness: 0.5 }),
    woodDark: new THREE.MeshStandardMaterial({ color: 0x3f2c1d, roughness: 0.9 }),
    metal: new THREE.MeshStandardMaterial({ color: 0x8fa3c4, roughness: 0.35, metalness: 0.75 }),
    glow: new THREE.MeshStandardMaterial({ color: 0x2f6bff, emissive: 0x2f6bff, emissiveIntensity: 1.6, roughness: 0.4 }),
    book: new THREE.MeshStandardMaterial({ color: 0xc0552f, roughness: 0.7 }),
    pages: new THREE.MeshStandardMaterial({ color: 0xf2ecd8, roughness: 0.9 }),
  };

  function box(w, h, d, mat, x, y, z, opts) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(x, y, z);
    m.castShadow = !!(opts && opts.cast !== false);
    m.receiveShadow = true;
    world.add(m);
    if (opts && opts.solid !== false) {
      addCollider(x - w / 2, x + w / 2, y - h / 2, y + h / 2, z - d / 2, z + d / 2);
    }
    return m;
  }

  function textTexture(text, color) {
    const c = document.createElement('canvas');
    c.width = 512; c.height = 128;
    const g = c.getContext('2d');
    g.fillStyle = 'rgba(0,0,0,0)'; g.fillRect(0, 0, c.width, c.height);
    g.font = 'bold 64px "Noto Sans SC",system-ui,sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillStyle = color || '#cfe0ff';
    g.fillText(text, c.width / 2, c.height / 2 + 4);
    const t = new THREE.CanvasTexture(c);
    t.encoding = THREE.LinearEncoding;
    return t;
  }

  function sign(text, x, y, z, w, h, rotY) {
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ map: textTexture(text), transparent: true }));
    mesh.position.set(x, y, z);
    if (rotY) mesh.rotation.y = rotY;
    world.add(mesh);
    return mesh;
  }

  // ---- 地面与广场
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(160, 160), MAT.floor);
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  world.add(ground);

  const glowSoft = new THREE.MeshStandardMaterial({
    color: 0x2f6bff, emissive: 0x2f6bff, emissiveIntensity: 0.5, roughness: 0.6,
  });
  for (let i = -3; i <= 3; i++) {
    box(70, 0.015, 0.05, glowSoft, 0, 0.008, i * 6, { solid: false, cast: false });
    box(0.05, 0.015, 70, glowSoft, i * 6, 0.008, 0, { solid: false, cast: false });
  }
  // 广场中央光带
  box(24, 0.02, 24, MAT.plaza, 0, 0.006, 0, { solid: false, cast: false });

  // ---- 图书馆（z 正方向，正面朝广场，门洞可走进）
  function buildLibrary() {
    const cx = 0, cz = 12, W = 18, D = 14, H = 4.6, t = 0.3;
    const halfW = W / 2, halfD = D / 2;

    // 地板（抬高 2cm 区分室内）
    box(W, 0.04, D, MAT.floorWood, cx, 0.02, cz, { solid: false, cast: false });
    // 后墙 / 左右墙
    box(W, H, t, MAT.wall, cx, H / 2, cz + halfD, {});
    box(t, H, D, MAT.wall, cx - halfW, H / 2, cz, {});
    box(t, H, D, MAT.wall, cx + halfW, H / 2, cz, {});
    // 前墙：中间留 3.0m 门洞（两段墙 + 门楣）
    const doorW = 3.0, segW = (W - doorW) / 2;
    box(segW, H, t, MAT.wall, cx - (doorW / 2 + segW / 2), H / 2, cz - halfD, {});
    box(segW, H, t, MAT.wall, cx + (doorW / 2 + segW / 2), H / 2, cz - halfD, {});
    box(doorW, H - 3.0, t, MAT.wall, cx, 3.0 + (H - 3.0) / 2, cz - halfD, {});
    // 门框光带 + 匾额（匾额朝 -z，室外才看得见）
    box(doorW + 0.5, 0.12, 0.12, MAT.glow, cx, 3.02, cz - halfD - 0.2, { solid: false, cast: false });
    sign('图书馆', cx, 3.45, cz - halfD - 0.19, 3.6, 0.8, Math.PI);
    // 外墙竖向光缝 + 壁柱，避免一面大白墙
    for (const sx of [-1, 1]) {
      for (let i = 0; i < 3; i++) {
        const x = cx + sx * (1.9 + i * 2.4);
        box(0.28, H - 0.4, 0.24, MAT.wallLit, x, (H - 0.4) / 2 + 0.1, cz - halfD - 0.12, {});
        box(0.07, H - 1.4, 0.06, MAT.glow, x + 0.16, (H - 1.4) / 2 + 0.5, cz - halfD - 0.28, { solid: false, cast: false });
      }
    }
    // 屋顶（挡住天空，室内才有"屋顶"感）
    box(W + 0.7, 0.3, D + 0.7, MAT.wallLit, cx, H + 0.15, cz, {});
    // 门前台阶（0.14 一阶，可踩上去）
    box(doorW + 0.8, 0.14, 0.7, MAT.plaza, cx, 0.07, cz - halfD - 0.55, {});
    box(doorW + 1.4, 0.07, 1.1, MAT.plaza, cx, 0.035, cz - halfD - 0.95, {});
    // 室内暖光
    [[cx - 5, cz - 3], [cx + 5, cz - 3], [cx - 5, cz + 4], [cx + 5, cz + 4]].forEach(([lx, lz]) => {
      const l = new THREE.PointLight(0xffd9a8, 0.9, 18, 2);
      l.position.set(lx, 3.6, lz);
      scene.add(l);
      box(1.4, 0.06, 0.3, MAT.glow, lx, 4.3, lz, { solid: false, cast: false });
    });

    // ---- 书架：左墙 4 组、右墙 4 组、后墙通长一排、厅中两座矮架
    // axis: 'z' = 书架长度沿 z（靠左右墙），'x' = 长度沿 x（靠后墙）；facing 指书脊朝向
    const shelves = [];
    function shelfUnit(x, z, facing, opts) {
      const o = opts || {};
      const w = 0.44, d = o.d || 3.0, h = o.h || 2.4, rows = o.rows || 4, base = o.base || 0;
      const axisX = o.axis === 'x';
      // 统一用「长度 u / 进深 v」描述，再按 axis 映射到世界坐标
      const B = (len, dep, hgt, mat, u, v, y, extra) => (axisX
        ? box(len, hgt, dep, mat, x + u, y, z + v, extra || { solid: false })
        : box(dep, hgt, len, mat, x + v, y, z + u, extra || { solid: false }));
      // 背板（靠墙那侧）
      B(d, 0.06, h, MAT.woodDark, 0, -facing * 0.19, base + h / 2, {});
      // 两侧立板
      B(0.06, w, h, MAT.wood, -d / 2 + 0.03, 0, base + h / 2);
      B(0.06, w, h, MAT.wood, d / 2 - 0.03, 0, base + h / 2);
      // 踢脚 + 顶冠
      B(d, w + 0.04, 0.14, MAT.woodDark, 0, 0, base + 0.07);
      B(d + 0.06, w + 0.1, 0.1, MAT.wood, 0, 0, base + h - 0.05);
      // 竖向中立板（约每 1m 一道）
      const segs = Math.max(1, Math.round(d / 1.0));
      for (let k = 1; k < segs; k++) {
        B(0.05, w - 0.04, h - 0.2, MAT.wood, -d / 2 + k * d / segs, 0, base + (h - 0.2) / 2 + 0.14);
      }
      if (axisX) addCollider(x - d / 2, x + d / 2, 0, base + h, z - w / 2 - 0.02, z + w / 2 + 0.02);
      else addCollider(x - w / 2 - 0.02, x + w / 2 + 0.02, 0, base + h, z - d / 2, z + d / 2);
      const pitch = (h - 0.3) / rows;
      for (let r = 0; r < rows; r++) {
        const y = base + 0.16 + r * pitch;
        B(d - 0.08, w - 0.02, 0.05, MAT.wood, 0, 0, y);
        shelves.push({ x, z, y: y + 0.025, facing, axisX, d: d - 0.1, span: pitch });
      }
    }
    // 左右墙各 4 组，通到近天花板
    for (let i = 0; i < 4; i++) {
      shelfUnit(cx - halfW + 0.72, cz - 5.1 + i * 3.4, 1, { h: 2.6, rows: 4, d: 3.1 });
      shelfUnit(cx + halfW - 0.72, cz - 5.1 + i * 3.4, -1, { h: 2.6, rows: 4, d: 3.1 });
    }
    // 后墙通长一排（长度沿 x，书脊朝 -z 面向室内）
    shelfUnit(cx, cz + halfD - 0.32, -1, { h: 2.9, rows: 5, d: 11.0, axis: 'x' });
    // 厅中两座背靠背矮架（不挡视线，可绕行）
    [[cx - 4.4, cz - 4.0], [cx + 4.4, cz - 4.0]].forEach(([x, z]) => {
      shelfUnit(x, z, 1, { h: 1.9, rows: 3, d: 2.4 });
      shelfUnit(x, z, -1, { h: 1.9, rows: 3, d: 2.4 });
      box(0.52, 0.06, 2.5, MAT.woodDark, x, 1.93, z, { solid: false });
    });

    // 阅读台（2.6 × 1.1，桌面 0.76）+ 两把椅子 + 摊开的书 + 台灯
    const tz = cz + 2.4;
    box(2.6, 0.08, 1.1, MAT.wood, cx, 0.76, tz, {});
    [[-1.15, -0.42], [1.15, -0.42], [-1.15, 0.42], [1.15, 0.42]].forEach(([dx, dz]) => {
      box(0.08, 0.72, 0.08, MAT.woodDark, cx + dx, 0.36, tz + dz, { solid: false });
    });
    // 摊开的书
    box(0.3, 0.02, 0.42, MAT.pages, cx - 0.13, 0.81, tz, { solid: false });
    box(0.3, 0.02, 0.42, MAT.pages, cx + 0.13, 0.81, tz, { solid: false });
    box(0.06, 0.03, 0.42, MAT.woodDark, cx, 0.81, tz, { solid: false });
    // 摞着的三本书
    [0, 1, 2].forEach((i) => {
      box(0.34, 0.05, 0.26, i % 2 ? MAT.book : MAT.woodDark, cx + 0.95, 0.82 + i * 0.05, tz - 0.25, { solid: false });
    });
    // 椅子（坐板 + 靠背 + 四条腿），两侧各一把
    function chair(x, z, back) {
      box(0.46, 0.06, 0.44, MAT.wood, x, 0.45, z, {});
      box(0.46, 0.5, 0.06, MAT.wood, x, 0.72, z + back * 0.19, { solid: false });
      [[-0.19, -0.18], [0.19, -0.18], [-0.19, 0.18], [0.19, 0.18]].forEach(([dx, dz]) => {
        box(0.05, 0.45, 0.05, MAT.woodDark, x + dx, 0.22, z + dz, { solid: false });
      });
    }
    chair(cx - 0.85, tz + 0.95, 1);
    chair(cx + 0.85, tz - 0.95, -1);
    // 台灯（放在桌角）
    const lampLight = new THREE.PointLight(0xffe6bf, 1.1, 9, 2);
    lampLight.position.set(cx - 1.0, 1.35, tz - 0.3);
    scene.add(lampLight);
    box(0.06, 0.5, 0.06, MAT.metal, cx - 1.0, 1.05, tz - 0.3, { solid: false, cast: false });
    box(0.26, 0.14, 0.26, MAT.lampWarm, cx - 1.0, 1.32, tz - 0.3, { solid: false, cast: false });

    return shelves;
  }
  const shelfSpots = buildLibrary();

  // ---- 两栋可进入的附属建筑
  function buildHall(cx, cz, label, color) {
    const W = 9, D = 8, H = 3.8, t = 0.3, doorW = 2.6;
    box(W, 0.04, D, MAT.plaza, cx, 0.02, cz, { solid: false, cast: false });
    box(W, H, t, MAT.wall, cx, H / 2, cz + D / 2, {});
    box(t, H, D, MAT.wall, cx - W / 2, H / 2, cz, {});
    box(t, H, D, MAT.wall, cx + W / 2, H / 2, cz, {});
    const segW = (W - doorW) / 2;
    box(segW, H, t, MAT.wall, cx - (doorW / 2 + segW / 2), H / 2, cz - D / 2, {});
    box(segW, H, t, MAT.wall, cx + (doorW / 2 + segW / 2), H / 2, cz - D / 2, {});
    box(doorW, H - 2.6, t, MAT.wall, cx, 2.6 + (H - 2.6) / 2, cz - D / 2, {});
    box(doorW + 0.4, 0.1, 0.1, new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 1.4 }),
      cx, 2.62, cz - D / 2 + 0.02, { solid: false, cast: false });
    sign(label, cx, 2.95, cz - D / 2 - 0.19, 3.2, 0.8, Math.PI);
    box(W + 0.6, 0.28, D + 0.6, MAT.wallLit, cx, H + 0.14, cz, {});  // 屋顶
    const l = new THREE.PointLight(0x9ec3ff, 0.8, 14, 2);
    l.position.set(cx, 3.2, cz);
    scene.add(l);
    // 室内几件家具（证明不是空壳）
    box(2.2, 0.75, 1.0, MAT.wood, cx - 1.4, 0.38, cz + 1.6, {});
    box(0.9, 0.9, 0.9, MAT.metal, cx + 1.8, 0.45, cz + 2.0, {});
    box(0.6, 1.6, 0.6, MAT.glow, cx + 3.2, 0.8, cz - 1.2, {});
  }
  buildHall(-16, 6, '议事厅', 0x38bdf8);
  buildHall(16, 6, '工坊', 0x34d399);

  // ---- 广场装饰：灯柱、长椅、集装箱、中央方尖碑
  [[-8, -6], [8, -6], [-8, -14], [8, -14]].forEach(([x, z]) => {
    box(0.16, 3.2, 0.16, MAT.metal, x, 1.6, z, {});
    const l = new THREE.PointLight(0x8fb4ff, 0.55, 12, 2);
    l.position.set(x, 3.2, z);
    scene.add(l);
    box(0.34, 0.12, 0.34, MAT.glow, x, 3.18, z, { solid: false, cast: false });
  });
  // 长椅（坐板 + 靠背）
  function bench(x, z, rotY) {
    const g = box(3.0, 0.12, 0.7, MAT.wood, x, 0.45, z, {});
    box(2.6, 0.1, 0.5, MAT.wood, x, 0.78, z + 0.36, {});
    [[-1.3, 0], [1.3, 0]].forEach(([dx]) => box(0.1, 0.42, 0.6, MAT.woodDark, x + dx, 0.22, z, { solid: false }));
    return g;
  }
  bench(-4, -4); bench(4, -4);
  box(0.9, 0.9, 0.9, MAT.woodDark, 3.2, 0.45, -3.4, {});
  box(0.9, 0.9, 0.9, MAT.woodDark, 3.2, 1.35, -3.4, {});
  // 中央方尖碑（带发光缝）
  box(1.2, 5.0, 1.2, MAT.wallLit, 0, 2.5, -12, {});
  box(0.12, 4.2, 0.12, MAT.glow, 0.62, 2.6, -12, { solid: false, cast: false });
  box(0.12, 4.2, 0.12, MAT.glow, -0.62, 2.6, -12, { solid: false, cast: false });
  sign('AI WORKBENCH', 0, 6.2, -22.2, 10, 2.5, Math.PI);

  // ---------------------------------------------------------------- 书
  const BOOK_DATA = [
    {
      title: '合规清单 · 玩具出口',
      body: `合规清单（出口版）

一、欧盟
CE 标识、EN71-1/2/3 机械物理与化学、REACH SVHC。
玩具安全指令 2009/48/EC 的符合性声明与技术文件须保存十年。

二、美国
ASTM F963 与 CPSIA 总铅、邻苯二甲酸酯限值。
7 岁以下需警示语与可追溯标签。

三、沙特
SABER 两阶段：PCoC（一年有效）+ 每批次 SCoC；
GCC 玩具法规 BD-131704-01 与 G-Mark；阿英双语标签。

四、内部动作
样机阶段锁定材料声明；量产前完成第三方报告；
每批次出货归档 SCoC，账本留痕。`,
    },
    {
      title: 'MES 数据模型',
      body: `MES 数据模型（摘要）

工单 work_order
  id, part_no, qty, due_at, route_id, state
工序 operation
  id, wo_id, seq, machine_id, setup_min, run_min, state
设备 machine
  id, code, capacity, state, last_maint_at
报工报料 production_log
  id, op_id, qty_ok, qty_ng, operator, ts

状态机
  待排产 → 已排产 → 加工中 → 报检 → 完工 / 返工
每次状态迁移写一条事件，幂等键 (wo_id, state, seq)。

约束：报工数量不得超过剩余数量；断电重启后按事件回放恢复。`,
    },
    {
      title: '会议纪要 12-20',
      body: `会议纪要 · 2026-12-20

议题一：工作台文件查看
结论：查看器做成插件能力声明，前端只按 mode 渲染；
缺插件由后端协商后自动安装，安装留痕可回溯。

议题二：世界漫游
结论：第一人称，可进建筑；图书馆能取书翻阅；
分辨率可调（渲染缩放 0.5–2.0）。

议题三：下一步
1) 三维世界接入真实文档内容；
2) 账本事件补齐"取书/还书"；
3) 移动端触屏摇杆。`,
    },
    {
      title: '报价规则说明',
      body: `报价规则（机械加工）

材料费 = 毛重 × 单价 × (1 + 损耗率)
工时费 = Σ(工序工时 × 设备费率)
表面处理按面积或件数二选一
管理费 = (材料 + 工时) × 12%
毛利按批量阶梯：1–10 件 35%，11–50 件 28%，50 件以上 22%

边界：单件重量超过 80kg 需另计吊装；
交期压缩到 7 天内加价 15%。

口径：报价单一经上传即冻结版本，改价生成新版本，旧版本可追溯。`,
    },
    {
      title: '世界账本白皮书',
      body: `可验证世界账本

每条事件：
  body = {actor, event_type, payload, seq, ts, world_id}
  hash = sha256(prev_hash + body)

签名：
  ES256 对 wb-event:<world_id>:<seq>:<hash> 签名，
  公钥由节点 DID 承载，did:wb:<base64url>。

校验：
  拉取事件链 → 逐条重算 hash → 校验 prev_hash 衔接 → 验签。
  任何一条被改动，后续全部对不上。

现状：
  演示库 3900+ 条历史事件已重建并补签，覆盖率 100%。`,
    },
    {
      title: '节点接口约定',
      body: `节点互通约定（v1）

发现
  GET /api/node/info     节点 DID、版本、能力
握手
  POST /api/node/handshake  交换公钥与租户摘要
同步
  GET /api/sync/pull?since=seq
  POST /api/sync/apply
世界
  GET /api/worlds/{id}/events?since=

约定
1. 一切跨节点数据都带 world_id 与 seq；
2. 冲突按 LWW + 账本裁剪，不静默丢弃；
3. 新增字段必须可选，老节点忽略即可；
4. 鉴权只用 Bearer + 节点签名，不传明文凭据。`,
    },
  ];

  const bookMeshes = [];
  // 几何体按尺寸缓存（几百本书共用，避免每个书柜一上来就建上千个 BufferGeometry）
  const bookGeoCache = new Map();
  function bookGeo(w, h, d) {
    const k = w.toFixed(3) + '|' + h.toFixed(3) + '|' + d.toFixed(3);
    if (!bookGeoCache.has(k)) bookGeoCache.set(k, new THREE.BoxGeometry(w, h, d));
    return bookGeoCache.get(k);
  }
  const bookMatCache = new Map();
  function bookMat(color) {
    if (!bookMatCache.has(color)) {
      const m = new THREE.MeshStandardMaterial({ color, roughness: 0.78 });
      // BoxGeometry 材质顺序 px,nx,py,ny,pz,nz：顶面用书页白，像真书的切口
      bookMatCache.set(color, [m, m, MAT.pages, m, m, m]);
    }
    return bookMatCache.get(color);
  }
  function makeBookMesh(data, w, h, d, withPages) {
    const g = new THREE.Group();
    const body = new THREE.Mesh(bookGeo(w, h, d), bookMat(data.color || 0xc0552f));
    body.castShadow = true; body.receiveShadow = true;
    g.add(body);
    if (withPages) {
      // 书页（前后各露一点白边）
      const pages = new THREE.Mesh(bookGeo(w * 0.96, h * 0.94, d * 0.7), MAT.pages);
      pages.position.z = d * 0.12;
      g.add(pages);
    }
    g.userData.book = data;
    return g;
  }

  // 把书摆上书架：每层按格子宽度排满，书脊朝过道
  (function placeBooks() {
    let idx = 0;
    const colors = [0x7a3b2c, 0x1b2f52, 0x24443a, 0x5a4520, 0x2e2e36, 0x4a2a46, 0x1c3f52, 0x65302a];
    shelfSpots.forEach((spot) => {
      const d = spot.d || 2.9;
      const n = Math.max(3, Math.floor(d / 0.34));
      const step = d / n;
      const bh = Math.min(0.42, (spot.span || 0.55) - 0.07);
      for (let k = 0; k < n; k++) {
        const data = BOOK_DATA[idx % BOOK_DATA.length];
        const hh = bh * (0.82 + ((idx * 37) % 13) / 13 * 0.18);   // 高度略有差异，像真的书架
        const b = makeBookMesh({ ...data, color: colors[idx % colors.length] }, 0.29, hh, 0.075);
        const u = -d / 2 + step * (k + 0.5);
        if (spot.axisX) {
          b.position.set(spot.x + u, spot.y + hh / 2 + 0.005, spot.z + spot.facing * 0.1);
          b.rotation.y = 0;
        } else {
          b.position.set(spot.x + spot.facing * 0.1, spot.y + hh / 2 + 0.005, spot.z + u);
          b.rotation.y = spot.facing > 0 ? Math.PI / 2 : -Math.PI / 2;
        }
        b.rotation.z = 0.012 * ((idx * 7) % 3 - 1);
        world.add(b);
        b.userData.kind = 'book';
        b.userData.home = { pos: b.position.clone(), rot: b.rotation.clone() };
        interactables.push({ mesh: b, kind: 'book', data });
        bookMeshes.push(b);
        idx++;
      }
    });
  })();

  // ---------------------------------------------------------------- 玩家
  const player = {
    pos: new THREE.Vector3(0, 0, -9),
    vel: new THREE.Vector3(),
    yaw: Math.PI, pitch: 0,
    onGround: true,
    crouch: false,
    sprint: false,
    height: 1.78,
    eye: 1.62,
  };
  let prevFootY = 0, stepDist = 0;

  function playerBox() {
    const h = player.crouch ? 1.15 : 1.78;
    const eye = player.crouch ? 1.02 : 1.62;
    return { h, eye, r: 0.32 };
  }

  function collideAxis(axis, delta) {
    const { h, r } = playerBox();
    const feet = player.pos.y, head = feet + h;
    for (const c of colliders) {
      if (c.maxY <= feet + 0.35 || c.minY >= head) continue; // 可以踩上去 / 不在身体高度
      const px = player.pos.x, pz = player.pos.z;
      if (px + r <= c.minX || px - r >= c.maxX || pz + r <= c.minZ || pz - r >= c.maxZ) continue;
      if (axis === 'x') {
        player.pos.x = delta > 0 ? c.minX - r : c.maxX + r;
        player.vel.x = 0;
      } else {
        player.pos.z = delta > 0 ? c.minZ - r : c.maxZ + r;
        player.vel.z = 0;
      }
    }
  }

  function groundAt(x, z, feet) {
    let g = 0;
    const { r } = playerBox();
    for (const c of colliders) {
      if (c.maxY > feet + 0.36) continue;
      if (x + r <= c.minX || x - r >= c.maxX || z + r <= c.minZ || z - r >= c.maxZ) continue;
      if (c.maxY > g) g = c.maxY;
    }
    return g;
  }

  // ---------------------------------------------------------------- 输入
  const keys = Object.create(null);
  let locked = false;
  let forceActive = false;  // 指针锁不可用时的兜底（自动化验收）
  let softActive = true;
  let unlockGuard = 0;      // 主动解锁的时间戳：短时间内忽略 pointerlockchange，避免刚回游戏又被弹回菜单    // 进入世界后键盘始终可用：Esc 退出锁定、或浏览器拒绝重新锁定时仍能走
  let running = false;

  function isDown(action) { return !!keys[cfg.keys[action]]; }
  // 有指针锁、或已进入世界（软激活）、或调试强开，且不在菜单/阅读中
  const active = () => (locked || softActive || forceActive) && !paused && !reading;

  window.addEventListener('keydown', (e) => {
    if (reading) return; // 阅读时按键交给阅读器
    if (e.code === cfg.keys.settings) { togglePause(); e.preventDefault(); return; }
    keys[e.code] = true;
    // 拿 / 放：只在按下那一刻触发一次
    if (!e.repeat && e.code === cfg.keys.interact) {
      e.preventDefault();
      if (active() && hovered) pickUp(hovered);
      return;
    }
    if (!e.repeat && e.code === cfg.keys.drop) {
      e.preventDefault();
      if (active() && held) putBack();
      return;
    }
    if (!e.repeat && e.code === cfg.keys.view) {
      e.preventDefault();
      toggleView();
      return;
    }
    if ([cfg.keys.jump, cfg.keys.crouch].includes(e.code)) e.preventDefault();
  });
  window.addEventListener('keyup', (e) => { keys[e.code] = false; });
  window.addEventListener('blur', () => { for (const k in keys) keys[k] = false; });

  canvas.addEventListener('click', () => {
    if (reading || paused) return;
    if (!locked) tryLock();
  });
  document.addEventListener('pointerlockchange', () => {
    locked = document.pointerLockElement === canvas;
    crossEl.style.opacity = locked ? '1' : '.35';
    if (locked) { unlockGuard = 0; return; }
    // 我们自己 exitPointerLock 引起的事件（含延迟投递）不再弹菜单
    if (performance.now() - unlockGuard < 1200) return;
    if (running && !reading) showPause(true);
  });
  // 浏览器可能在 Esc 主动解锁后的冷却期内拒绝重新锁定
  document.addEventListener('pointerlockerror', () => {
    if (running && menuState === 'none') toast('鼠标未能锁定：点一下画面继续');
  });
  document.addEventListener('mousemove', (e) => {
    if (!locked || paused || reading) return;
    const s = 0.0022 * cfg.sens;
    player.yaw -= e.movementX * s;
    player.pitch -= (cfg.invertY ? -e.movementY : e.movementY) * s;
    player.pitch = Math.max(-1.45, Math.min(1.45, player.pitch));
  });

  // ---------------------------------------------------------------- 交互
  const ray = new THREE.Raycaster();
  ray.far = 3.4;
  let hovered = null;
  let held = null;      // {data, mesh(手持)}
  let reading = false;

  // 交互射线统一从玩家眼位发出（第三人称相机在后，用相机射线会先打到后脑/墙面）
  function eyeRay() {
    const cp = Math.cos(player.pitch);
    ray.ray.origin.set(player.pos.x, player.pos.y + player.eye, player.pos.z);
    ray.ray.direction.set(-Math.sin(player.yaw) * cp, Math.sin(player.pitch), -Math.cos(player.yaw) * cp).normalize();
    return ray;
  }

  function updateHover() {
    if (!active()) { setHint(''); hovered = null; return; }
    eyeRay();
    const meshes = interactables.filter((it) => it.mesh.visible).map((it) => it.mesh);
    const hits = ray.intersectObjects(meshes, true);
    hovered = null;
    if (hits.length) {
      let o = hits[0].object;
      while (o && !o.userData.kind) o = o.parent;
      if (o) hovered = interactables.find((it) => it.mesh === o) || null;
    }
    if (hovered && hovered.kind === 'book') {
      setHint(`按 ${keyName(cfg.keys.interact)} 拿起《${hovered.data.title}》`);
    } else if (held) {
      setHint(`左键打开阅读 · ${keyName(cfg.keys.drop)} 放回书架`);
    } else {
      setHint('');
    }
  }
  function setHint(t) { hintEl.textContent = t || ''; hintEl.style.opacity = t ? '1' : '0'; }

  // ---------------------------------------------------------------- 手持书
  const heldGroup = new THREE.Group();
  heldGroup.position.set(0.30, -0.26, -0.5);
  heldGroup.rotation.set(0.15, -0.5, 0.08);
  heldGroup.visible = false;
  camera.add(heldGroup);
  scene.add(camera);

  function pickUp(item) {
    held = { data: item.data, shelfMesh: item.mesh };
    item.mesh.visible = false;
    heldGroup.clear();
    const m = makeBookMesh(item.data, 0.22, 0.30, 0.05, true);
    heldGroup.add(m);
    avatarBook.clear();
    avatarBook.add(makeBookMesh(item.data, 0.22, 0.30, 0.05, true));
    heldGroup.visible = true;
    Audio.pick();
    updateHold();
  }

  function putBack() {
    if (!held) return;
    held.shelfMesh.visible = true;
    held = null;
    heldGroup.visible = false;
    heldGroup.clear();
    avatarBook.visible = false;
    avatarBook.clear();
    Audio.drop();
    updateHold();
  }

  function updateHold() {
    holdEl.style.opacity = held ? '1' : '0';
    holdEl.textContent = held ? `手持《${held.data.title}》 · 左键阅读 · ${keyName(cfg.keys.drop)} 放回` : '';
  }

  // ---------------------------------------------------------------- 第三人称外观（身体 + 手持书）
  const avatar = new THREE.Group();
  avatar.visible = false;
  scene.add(avatar);
  const avatarBody = new THREE.Mesh(
    new THREE.CylinderGeometry(0.22, 0.26, 1.02, 16),
    new THREE.MeshStandardMaterial({ color: 0x24406f, roughness: 0.72, metalness: 0.08 }),
  );
  avatarBody.position.y = 0.86; avatarBody.castShadow = true;
  avatar.add(avatarBody);
  const avatarShoulders = new THREE.Mesh(
    new THREE.BoxGeometry(0.62, 0.16, 0.28),
    new THREE.MeshStandardMaterial({ color: 0x2f4f8f, roughness: 0.7, metalness: 0.1 }),
  );
  avatarShoulders.position.y = 1.34; avatarShoulders.castShadow = true;
  avatar.add(avatarShoulders);
  const avatarLegL = new THREE.Mesh(
    new THREE.CylinderGeometry(0.1, 0.09, 0.72, 10),
    new THREE.MeshStandardMaterial({ color: 0x1b2c4a, roughness: 0.85 }),
  );
  avatarLegL.position.set(-0.13, 0.36, 0); avatarLegL.castShadow = true;
  avatar.add(avatarLegL);
  const avatarLegR = avatarLegL.clone();
  avatarLegR.position.x = 0.13;
  avatar.add(avatarLegR);
  const avatarHead = new THREE.Mesh(
    new THREE.SphereGeometry(0.19, 20, 16),
    new THREE.MeshStandardMaterial({ color: 0xd8c8b4, roughness: 0.8 }),
  );
  avatarHead.position.y = 1.56; avatarHead.castShadow = true;
  avatar.add(avatarHead);
  const avatarVisor = new THREE.Mesh(
    new THREE.BoxGeometry(0.2, 0.05, 0.04),
    new THREE.MeshStandardMaterial({ color: 0x2f6bff, emissive: 0x2f6bff, emissiveIntensity: 1.2 }),
  );
  avatarVisor.position.set(0, 1.57, -0.18);
  avatar.add(avatarVisor);
  const avatarBook = new THREE.Group();
  avatarBook.position.set(0.26, 0.95, -0.22);
  avatarBook.rotation.set(0.1, -0.35, 0.12);
  avatarBook.visible = false;
  avatar.add(avatarBook);

  function toggleView(next) {
    const mode = next || (cfg.view === 'third' ? 'first' : 'third');
    cfg.view = mode; saveSettings();
    Audio.click(); syncSettingsUI();
    toast(mode === 'third'
      ? `第三人称视角 · 再按 ${keyName(cfg.keys.view)} 切回第一人称`
      : '第一人称视角');
  }

  // 第三人称相机避墙：点是否落在碰撞盒里
  function blockedAt(x, y, z, r) {
    for (const c of colliders) {
      if (y < c.minY - 0.1 || y > c.maxY + 0.1) continue;
      if (x + r <= c.minX || x - r >= c.maxX || z + r <= c.minZ || z - r >= c.maxZ) continue;
      return true;
    }
    return false;
  }

  // 左键：拿着书就打开阅读
  canvas.addEventListener('mousedown', (e) => {
    if (e.button !== 0 || reading || paused) return;
    if (held) openReader(held.data);
  });

  // ---------------------------------------------------------------- 阅读器（双页 + 翻页）
  const reader = {
    data: null, pages: [], idx: 0, busy: false,
  };

  function paginate(text, perPage) {
    const paras = String(text).split(/\n{1,}/);
    const pages = [];
    let cur = '';
    for (const p of paras) {
      if ((cur + '\n' + p).length > perPage && cur) { pages.push(cur); cur = p; }
      else cur = cur ? cur + '\n' + p : p;
    }
    if (cur) pages.push(cur);
    // 真实书：书翻开后，第一页在右侧（recto），左侧是环衬空白
    const seq = [''].concat(pages);
    const spreads = [];
    for (let i = 0; i < seq.length; i += 2) {
      spreads.push({ left: seq[i] || '', right: seq[i + 1] || '' });
    }
    return spreads;
  }

  function pageHtml(text, pageNo, total) {
    const body = text.split('\n').map((l) => l.trim()).filter(Boolean)
      .map((l, i) => (i === 0 && /^(一|二|三|四|五)/.test(l) ? `<h4>${l}</h4>` : `<p>${escapeHtml(l)}</p>`)).join('');
    const no = (pageNo > 0 && text.trim()) ? `<div class="pg-no">${pageNo} / ${total}</div>` : '';
    return `<div class="pg-body">${body || '<p class="pg-empty">（本页空白）</p>'}</div>${no}`;
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function renderSpread(withHeader) {
    const sp = reader.pages[reader.idx] || { left: '', right: '' };
    const total = Math.max(1, reader.pages.length * 2 - 1);
    if (withHeader) {
      $('read-title').textContent = reader.data ? reader.data.title : '';
      $('read-meta').textContent = `第 ${reader.idx + 1} / ${Math.max(1, reader.pages.length)} 开 · 拖动页角翻页 · ← → · Esc 合上`;
    }
    $('page-left').innerHTML = pageHtml(sp.left, reader.idx * 2, total);
    $('page-right').innerHTML = pageHtml(sp.right, reader.idx * 2 + 1, total);
  }

  function openReader(data) {
    reader.data = data;
    reader.pages = paginate(data.body || '（空书）', 170);
    reader.idx = 0;
    reading = true;
    if (document.pointerLockElement) { unlockGuard = performance.now(); document.exitPointerLock(); }
    renderSpread(true);
    readEl.classList.add('on');
    readEl.setAttribute('aria-hidden', 'false');
    Audio.page(1);
  }
  function closeReader() {
    reading = false;
    readEl.classList.remove('on');
    readEl.setAttribute('aria-hidden', 'true');
    Audio.click();
  }

  // 造一页可翻的“纸”：正面是翻走的页，背面是翻过来的页
  function buildLeaf(dir) {
    const nextIdx = reader.idx + dir;
    const cur = reader.pages[reader.idx];
    const nxt = reader.pages[nextIdx];
    const total = Math.max(1, reader.pages.length * 2 - 1);
    const leaf = document.createElement('div');
    leaf.className = 'leaf ' + (dir > 0 ? 'next' : 'prev');
    const front = dir > 0 ? pageHtml(cur.right, reader.idx * 2 + 1, total)
      : pageHtml(cur.left, reader.idx * 2, total);
    const back = dir > 0 ? pageHtml(nxt.left, nextIdx * 2, total)
      : pageHtml(nxt.right, nextIdx * 2 + 1, total);
    leaf.innerHTML = `<div class="face front">${front}</div><div class="face back">${back}</div>
      <div class="leaf-shade"></div>`;
    leaf.style.transition = 'none';
    leaf.style.transform = `rotateY(${dir > 0 ? 0 : -180}deg)`;
    $('book').appendChild(leaf);
    return leaf;
  }

  function leafAt(leaf, dir, p) {
    const ang = dir > 0 ? -180 * p : -180 + 180 * p;
    leaf.style.transform = `rotateY(${ang}deg)`;
    const s = leaf.querySelector('.leaf-shade');
    if (s) s.style.opacity = String(Math.sin(Math.PI * Math.min(1, p)) * 0.45);
  }

  // 翻页时先把目标页垫在下面，叶子盖住它，松手前就能看到新页
  function prerenderUnder(dir) {
    const nxt = reader.pages[reader.idx + dir];
    if (!nxt) return;
    const total = Math.max(1, reader.pages.length * 2 - 1);
    if (dir > 0) $('page-right').innerHTML = pageHtml(nxt.right, (reader.idx + dir) * 2 + 1, total);
    else $('page-left').innerHTML = pageHtml(nxt.left, (reader.idx + dir) * 2, total);
  }

  function commitLeaf(leaf, dir) {
    reader.idx += dir;
    renderSpread(true);
    leaf.remove();
  }

  function animateLeaf(leaf, dir, from, to, dur) {
    return new Promise((done) => {
      const t0 = performance.now();
      const ease = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
      const step = () => {
        const p = Math.min(1, (performance.now() - t0) / dur);
        leafAt(leaf, dir, from + (to - from) * ease(p));
        if (p < 1) requestAnimationFrame(step); else done();
      };
      requestAnimationFrame(step);
    });
  }

  async function turn(dir) {
    if (reader.busy) return;
    const nextIdx = reader.idx + dir;
    if (nextIdx < 0 || nextIdx >= reader.pages.length) return;
    reader.busy = true;
    const leaf = buildLeaf(dir);
    prerenderUnder(dir);
    Audio.page(dir);
    await animateLeaf(leaf, dir, 0, 1, 560);
    commitLeaf(leaf, dir);
    reader.busy = false;
  }
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  $('read-prev').onclick = () => turn(-1);
  $('read-next').onclick = () => turn(1);
  $('read-close').onclick = () => closeReader();

  // ------------------------------------------------- 拖动翻页（带手部动作）
  const handEl = $('hand');
  const drag = { on: false, dir: 0, leaf: null, x0: 0, p: 0, cover: null };

  function moveHand(x, y) {
    handEl.style.transform = `translate(${x - 14}px, ${y - 10}px) rotate(${drag.on ? -14 : -6}deg) scale(${drag.on ? 1.1 : 1})`;
  }
  function showHand(on) { handEl.classList.toggle('on', !!on); }

  $('book').addEventListener('pointerdown', (e) => {
    if (reader.busy || !reading) return;
    e.preventDefault();   // 拖的是纸，不要触发文字选区
    const r = $('book').getBoundingClientRect();
    const fy = (e.clientY - r.top) / r.height;
    const fx = (e.clientX - r.left) / r.width;
    if (fy < 0.45) return;                      // 上半页不抓，避免误触正文
    const dir = fx > 0.5 ? 1 : -1;
    if (reader.idx + dir < 0 || reader.idx + dir >= reader.pages.length) return;
    drag.on = true; drag.dir = dir; drag.x0 = e.clientX; drag.p = 0;
    drag.leaf = buildLeaf(dir);
    prerenderUnder(dir);   // 被翻走的页下面先垫上新页，避免出现空白块
    reader.busy = true;
    leafAt(drag.leaf, dir, 0);
    $('book').setPointerCapture(e.pointerId);
    showHand(true); handEl.classList.add('grab');
    moveHand(e.clientX, e.clientY);
    Audio.click();
  });

  window.addEventListener('pointermove', (e) => {
    if (!reading) return;
    moveHand(e.clientX, e.clientY);
    if (!drag.on || !drag.leaf) return;
    const r = $('book').getBoundingClientRect();
    const span = Math.max(160, r.width * 0.52);
    const raw = drag.dir > 0 ? (drag.x0 - e.clientX) : (e.clientX - drag.x0);
    drag.p = Math.max(0, Math.min(1, raw / span));
    leafAt(drag.leaf, drag.dir, drag.p);
  });

  async function endDrag() {
    if (!drag.on) return;
    const { leaf, dir, p } = drag;
    drag.on = false; drag.leaf = null; drag.p = 0;
    handEl.classList.remove('grab');
    if (p >= 0.3) {
      Audio.page(dir);
      await animateLeaf(leaf, dir, p, 1, 180 + (1 - p) * 260);
      commitLeaf(leaf, dir);
    } else {
      await animateLeaf(leaf, dir, p, 0, 160 + p * 200);
      leaf.remove();
      renderSpread(false);   // 取消：还原成当前这一开
    }
    reader.busy = false;
  }
  window.addEventListener('pointerup', endDrag);
  window.addEventListener('pointercancel', endDrag);

  $('reader').addEventListener('pointerleave', () => { if (!drag.on) showHand(false); });
  $('reader').addEventListener('pointerenter', () => { if (reading) showHand(true); });

  window.addEventListener('keydown', (e) => {
    if (!reading) return;
    if (e.code === 'ArrowLeft' || e.code === 'KeyA') { e.preventDefault(); turn(-1); }
    else if (e.code === 'ArrowRight' || e.code === 'KeyD') { e.preventDefault(); turn(1); }
    else if (e.code === 'Escape') { e.preventDefault(); closeReader(); }
  });

  // ---------------------------------------------------------------- 游戏菜单 / 系统设置（仿 CS：Esc 出菜单，再 Esc 回游戏）
  let paused = false;
  let menuState = 'none';   // 'none' | 'menu' | 'settings'

  function setMenu(state) {
    menuState = state;
    paused = state !== 'none';
    pauseEl.classList.toggle('on', paused);
    $('pause-main').style.display = state === 'menu' ? '' : 'none';
    $('pause-settings').style.display = state === 'settings' ? 'block' : 'none';
    if (paused) {
      if (document.pointerLockElement) { unlockGuard = performance.now(); document.exitPointerLock(); }
      syncSettingsUI();
    }
  }
  function resumeGame() {
    unlockGuard = performance.now();
    setMenu('none');
    Audio.click();
    softActive = true;
    tryLock();
    setTimeout(() => tryLock(true), 320);   // Esc 退出后浏览器有冷却期，静默重试
    setTimeout(() => tryLock(true), 1100);
    setTimeout(() => {
      if (!locked && menuState === 'none') toast('鼠标未锁定：点一下画面继续转视角（WASD 现在就能走）');
    }, 1700);
  }
  // 请求指针锁；被拒绝不抛错，靠 active() 的软激活兜底
  function tryLock(quiet) {
    if (document.pointerLockElement === canvas) return;
    try {
      const p = canvas.requestPointerLock();
      if (p && typeof p.catch === 'function') p.catch(() => { if (!quiet) toast('鼠标未能锁定：点一下画面继续'); });
    } catch (e) { if (!quiet) toast('鼠标未能锁定：点一下画面继续'); }
  }
  function showPause(on) { setMenu(on ? 'menu' : 'none'); }
  function togglePause() {
    if (reading) { closeReader(); return; }
    if (menuState === 'settings') { setMenu('menu'); return; }   // 设置里按 Esc 回上一级
    if (menuState === 'menu') { resumeGame(); return; }          // 菜单里按 Esc 回游戏
    setMenu('menu');                                             // 游戏中按 Esc 出菜单
  }

  function syncSettingsUI() {
    $('s-scale').value = String(cfg.renderScale);
    $('s-scale-val').textContent = cfg.renderScale.toFixed(2) + '×';
    $('s-fov').value = String(cfg.fov);
    $('s-fov-val').textContent = cfg.fov + '°';
    $('s-sens').value = String(cfg.sens);
    $('s-sens-val').textContent = cfg.sens.toFixed(2) + '×';
    $('s-vol').value = String(cfg.volume);
    $('s-vol-val').textContent = Math.round(cfg.volume * 100) + '%';
    $('s-shadow').checked = !!cfg.shadows;
    $('s-invert').checked = !!cfg.invertY;
    $('s-third').checked = cfg.view === 'third';
    const box = $('keys');
    box.innerHTML = Object.keys(KEY_LABELS).map((a) =>
      `<div class="krow"><span>${KEY_LABELS[a]}</span>
        <button class="kbtn" data-act="${a}">${escapeHtml(keyName(cfg.keys[a]))}</button></div>`).join('');
    box.querySelectorAll('.kbtn').forEach((b) => {
      b.onclick = () => {
        b.textContent = '按新键…';
        b.classList.add('listening');
        const once = (ev) => {
          ev.preventDefault();
          const code = ev.code === 'Escape' ? 'Escape' : ev.code;
          cfg.keys[b.dataset.act] = code;
          saveSettings();
          b.classList.remove('listening');
          syncSettingsUI();
          window.removeEventListener('keydown', once, true);
        };
        window.addEventListener('keydown', once, true);
      };
    });
  }

  function applyRenderScale() {
    const w = canvas.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || window.innerHeight;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const ratio = Math.max(0.4, Math.min(2, dpr * cfg.renderScale));
    renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.fov = cfg.fov;
    camera.updateProjectionMatrix();
    $('res-info').textContent = `${Math.round(w * ratio)} × ${Math.round(h * ratio)}`;
  }

  $('s-scale').oninput = (e) => {
    cfg.renderScale = parseFloat(e.target.value); saveSettings(); syncSettingsUI(); applyRenderScale();
  };
  $('s-fov').oninput = (e) => {
    cfg.fov = parseInt(e.target.value, 10); saveSettings(); syncSettingsUI(); applyRenderScale();
  };
  $('s-sens').oninput = (e) => { cfg.sens = parseFloat(e.target.value); saveSettings(); syncSettingsUI(); };
  $('s-vol').oninput = (e) => {
    cfg.volume = parseFloat(e.target.value); saveSettings(); syncSettingsUI(); Audio.setVolume(cfg.volume);
  };
  $('s-shadow').onchange = (e) => {
    cfg.shadows = e.target.checked; saveSettings();
    renderer.shadowMap.enabled = cfg.shadows;
    moon.castShadow = cfg.shadows;
    scene.traverse((o) => { if (o.material) o.material.needsUpdate = true; });
  };
  $('s-invert').onchange = (e) => { cfg.invertY = e.target.checked; saveSettings(); };
  $('s-third').onchange = (e) => toggleView(e.target.checked ? 'third' : 'first');

  // 设置分页签：画面 / 操作 / 音频 / 键位（不滚动，一屏放得下）
  function selectTab(name) {
    const root = $('pause-settings');
    root.querySelectorAll('#set-tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    root.querySelectorAll('.tabpane').forEach((p) => p.classList.toggle('on', p.dataset.pane === name));
  }
  $('set-tabs').querySelectorAll('button').forEach((b) => { b.onclick = () => { selectTab(b.dataset.tab); Audio.click(); }; });
  $('s-reset').onclick = () => {
    cfg = JSON.parse(JSON.stringify(DEFAULT_SETTINGS));
    saveSettings(); syncSettingsUI(); applyRenderScale();
    Audio.setVolume(cfg.volume);
    toast('已恢复默认设置');
  };
  $('preset-low').onclick = () => preset(0.6, false);
  $('preset-mid').onclick = () => preset(1.0, true);
  $('preset-high').onclick = () => preset(1.6, true);
  function preset(scale, shadow) {
    cfg.renderScale = scale; cfg.shadows = shadow;
    saveSettings(); syncSettingsUI(); applyRenderScale();
    renderer.shadowMap.enabled = shadow; moon.castShadow = shadow;
  }
  $('btn-resume').onclick = () => resumeGame();
  $('set-close').onclick = () => resumeGame();
  $('btn-start').onclick = () => {
    Audio.init(); Audio.resume(); Audio.click();
    startEl.classList.remove('on');
    running = true;
    softActive = true;
    tryLock();
    toast('WASD 走动 · 空格跳 · C 蹲 · E 拿书 · Esc 游戏菜单');
  };

  // 菜单 / 设置之间的切换
  function setPauseView() { setMenu('menu'); }
  $('btn-open-settings').onclick = () => { setMenu('settings'); syncSettingsUI(); };
  $('btn-back').onclick = () => setMenu('menu');
  $('btn-open-settings-start') && ($('btn-open-settings-start').onclick = () => {
    startEl.classList.remove('on');
    setMenu('settings');
  });
  // 开始页的「先看设置」
  window.WBWorldOpenSettings = () => {
    startEl.classList.remove('on');
    setMenu('settings');
  };

  function toast(msg) {
    const t = document.createElement('div');
    t.className = 'wtoast';
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 3200);
  }

  // ---------------------------------------------------------------- 主循环
  const clock = new THREE.Clock();
  let fpsAcc = 0, fpsN = 0, fpsShow = 0;

  function update(dt) {
    const box = playerBox();
    const speed = player.crouch ? 2.1 : (player.sprint ? 7.2 : 4.3);
    let ix = 0, iz = 0;
    if (active()) {
      if (isDown('forward')) iz -= 1;
      if (isDown('back')) iz += 1;
      if (isDown('left')) ix -= 1;
      if (isDown('right')) ix += 1;
      player.crouch = isDown('crouch');
      player.sprint = isDown('sprint') && !player.crouch;
    } else {
      player.crouch = false; player.sprint = false;
    }
    const len = Math.hypot(ix, iz) || 1;
    ix /= len; iz /= len;
    // 把输入转到世界方向
    const sin = Math.sin(player.yaw), cos = Math.cos(player.yaw);
    const wx = ix * cos + iz * sin;
    const wz = -ix * sin + iz * cos;
    const accel = player.onGround ? 46 : 12;
    player.vel.x += (wx * speed - player.vel.x) * Math.min(1, accel * dt / speed || 0);
    player.vel.z += (wz * speed - player.vel.z) * Math.min(1, accel * dt / speed || 0);
    if (!ix && !iz) {
      const damp = player.onGround ? 12 : 2;
      player.vel.x -= player.vel.x * Math.min(1, damp * dt);
      player.vel.z -= player.vel.z * Math.min(1, damp * dt);
    }

    // 跳
    if (active() && isDown('jump') && player.onGround && !player.crouch) {
      player.vel.y = 7.0;
      player.onGround = false;
      Audio.jump();
    }

    // 重力
    player.vel.y -= 22 * dt;
    if (player.vel.y < -40) player.vel.y = -40;

    // 水平分轴推进 + 碰撞
    const dx = player.vel.x * dt, dz = player.vel.z * dt;
    player.pos.x += dx; collideAxis('x', dx);
    player.pos.z += dz; collideAxis('z', dz);

    // 垂直
    prevFootY = player.pos.y;
    player.pos.y += player.vel.y * dt;
    const g = groundAt(player.pos.x, player.pos.z, Math.max(prevFootY, player.pos.y) + 0.35);
    if (player.pos.y <= g) {
      if (!player.onGround && player.vel.y < -3) Audio.land();
      player.pos.y = g;
      player.vel.y = 0;
      player.onGround = true;
    } else {
      player.onGround = false;
    }

    // 走动声：按走过的距离触发
    if (player.onGround) {
      const d = Math.hypot(dx, dz);
      stepDist += d;
      const interval = player.sprint ? 1.7 : (player.crouch ? 1.6 : 1.95);
      if (stepDist > interval) { stepDist = 0; Audio.step(player.sprint); }
    }

    // 相机
    player.height = box.h; player.eye = box.eye;
    const third = cfg.view === 'third' && !reading;
    if (third) {
      const head = new THREE.Vector3(player.pos.x, player.pos.y + box.eye, player.pos.z);
      const cp = Math.cos(player.pitch);
      const dir = new THREE.Vector3(-Math.sin(player.yaw) * cp, Math.sin(player.pitch), -Math.cos(player.yaw) * cp);
      const back = player.crouch ? 2.4 : 3.4;
      let dist = back;
      const probe = new THREE.Vector3();
      for (let d = 0.7; d <= back; d += 0.15) {
        probe.copy(head).addScaledVector(dir, -d);
        if (probe.y < 0.4) { dist = d; break; }
        if (blockedAt(probe.x, probe.y, probe.z, 0.22)) { dist = Math.max(0.7, d - 0.3); break; }
        dist = d;
      }
      camera.position.copy(head).addScaledVector(dir, -dist);
      // 过肩偏移：向右上轻推，身体不挡准星
      camera.position.x += Math.cos(player.yaw) * 0.42;
      camera.position.z -= Math.sin(player.yaw) * 0.42;
      camera.position.y = Math.max(0.4, camera.position.y + 0.12);
    } else {
      camera.position.set(player.pos.x, player.pos.y + player.eye, player.pos.z);
    }
    camera.rotation.set(player.pitch, player.yaw, 0);

    // 第三人称可见身体与手持书
    avatar.visible = third && running;
    if (avatar.visible) {
      avatar.position.copy(player.pos);
      avatar.rotation.y = player.yaw;
      avatar.scale.y = player.crouch ? 0.82 : 1;
      avatarBook.visible = !!held;
      heldGroup.visible = false;
    } else if (held && !reading) {
      heldGroup.visible = true;
    }

    // 手持书轻微跟随呼吸
    if (heldGroup.visible) {
      const t = performance.now() / 1000;
      heldGroup.position.y = -0.26 + Math.sin(t * 1.6) * 0.004;
      heldGroup.rotation.z = 0.08 + Math.sin(t * 1.1) * 0.01;
    }

    updateHover();
  }

  function loop() {
    requestAnimationFrame(loop);
    const dt = Math.min(0.05, clock.getDelta());
    if (running) update(dt);
    renderer.render(scene, camera);

    fpsAcc += dt; fpsN++;
    if (fpsAcc > 0.5) {
      fpsShow = Math.round(fpsN / fpsAcc);
      fpsAcc = 0; fpsN = 0;
      const p = player.pos;
      statEl.textContent = `${fpsShow} FPS · 位置 ${p.x.toFixed(1)}, ${p.z.toFixed(1)}`
        + (player.crouch ? ' · 蹲伏' : '') + (player.sprint ? ' · 奔跑' : '')
        + (p.y > 0.2 ? ' · 高处' : '');
    }
  }

  // ---------------------------------------------------------------- 尺寸
  function onResize() { applyRenderScale(); }
  window.addEventListener('resize', onResize);
  applyRenderScale();
  syncSettingsUI();
  $('hud').classList.add('ready');
  setMenu('none');
  loop();

  // ---------------------------------------------------------------- 调试钩子（无头截图/自测用）
  window.__WBWORLD__ = {
    teleport(x, z, yawDeg, pitchDeg) {
      player.pos.set(x, 0, z);
      player.vel.set(0, 0, 0);
      if (yawDeg != null) player.yaw = yawDeg * Math.PI / 180;
      if (pitchDeg != null) player.pitch = pitchDeg * Math.PI / 180;
    },
    start() { startEl.classList.remove('on'); running = true; },
    force(on) { forceActive = !!on; return forceActive; },
    probe() {
      ray.setFromCamera({ x: 0, y: 0 }, camera);
      ray.far = 200;
      const ms = interactables.filter((it) => it.mesh.visible).map((it) => it.mesh);
      const hits = ray.intersectObjects(ms, true);
      const all = ray.intersectObjects(scene.children, true);
      ray.far = 3.4;
      return {
        dir: ray.ray.direction.toArray().map((v) => +v.toFixed(2)),
        interactables: interactables.length, meshes: ms.length, hits: hits.length,
        allHits: all.length,
        allFirst: all[0] ? { d: +all[0].distance.toFixed(2), name: all[0].object.type } : null,
        first: hits[0] ? { d: +hits[0].distance.toFixed(2), y: +hits[0].point.y.toFixed(2) } : null,
        cam: camera.position.toArray().map((v) => +v.toFixed(2)),
        hovered: hovered ? hovered.data.title : null,
      };
    },
    key(code, down) {
      keys[code] = !!down;
      return true;
    },
    openBookAt(i) { pickUp({ data: BOOK_DATA[i % BOOK_DATA.length], mesh: bookMeshes[i] }); openReader(BOOK_DATA[i % BOOK_DATA.length]); },
    turn(dir) { return turn(dir); },
    state() {
      return {
        pos: [player.pos.x, player.pos.y, player.pos.z],
        yaw: player.yaw, pitch: player.pitch,
        locked, reading, paused, running, forceActive, menuState,
        view: cfg.view, avatar: avatar.visible,
        eye: player.eye, crouch: player.crouch,
        camY: +camera.position.y.toFixed(3),
        hint: hintEl.textContent,
        held: held ? held.data.title : null,
        settings: cfg,
        fps: fpsShow,
      };
    },
    settings() { return cfg; },
  };
})();
