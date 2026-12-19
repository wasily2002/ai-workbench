// scene.js —— 渲染器 / 相机 / 天空 / 星空 / 光照 / 帧循环
/* global THREE */

export function createScene(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setSize(innerWidth, innerHeight);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  scene.fog = new THREE.FogExp2(0x050b18, 0.0016);

  const camera = new THREE.PerspectiveCamera(58, innerWidth / innerHeight, 0.4, 6000);
  camera.position.set(0, 26, 40);

  scene.add(new THREE.HemisphereLight(0x9ec3ff, 0x101c2e, 1.05));
  const sun = new THREE.DirectionalLight(0xe6f0ff, 1.35);
  sun.position.set(180, 260, 120);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  const sc = sun.shadow.camera;
  sc.left = -260; sc.right = 260; sc.top = 260; sc.bottom = -260; sc.near = 1; sc.far = 900;
  sun.shadow.bias = -0.0006;
  scene.add(sun);

  // 天空：渐变穹顶
  const skyGeo = new THREE.SphereGeometry(3200, 32, 20);
  const skyMat = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: {
      top: { value: new THREE.Color(0x03060f) },
      mid: { value: new THREE.Color(0x0b2440) },
      bot: { value: new THREE.Color(0x02040a) },
    },
    vertexShader: `varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: `
      varying vec3 vP; uniform vec3 top; uniform vec3 mid; uniform vec3 bot;
      void main(){
        float h = normalize(vP).y;
        vec3 c = mix(bot, mid, smoothstep(-0.15, 0.35, h));
        c = mix(c, top, smoothstep(0.25, 0.9, h));
        gl_FragColor = vec4(c, 1.0);
      }`,
  });
  scene.add(new THREE.Mesh(skyGeo, skyMat));

  // 星空
  const starCount = 2200;
  const pos = new Float32Array(starCount * 3);
  const col = new Float32Array(starCount * 3);
  for (let i = 0; i < starCount; i++) {
    const th = Math.random() * Math.PI * 2;
    const ph = Math.acos(0.15 + Math.random() * 0.85);
    const r = 2400 + Math.random() * 500;
    pos[i * 3] = r * Math.sin(ph) * Math.cos(th);
    pos[i * 3 + 1] = r * Math.cos(ph) * 0.9 + 60;
    pos[i * 3 + 2] = r * Math.sin(ph) * Math.sin(th);
    const b = 0.55 + Math.random() * 0.45;
    col[i * 3] = 0.78 * b; col[i * 3 + 1] = 0.88 * b; col[i * 3 + 2] = b;
  }
  const starGeo = new THREE.BufferGeometry();
  starGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  starGeo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  const stars = new THREE.Points(starGeo, new THREE.PointsMaterial({
    size: 6, sizeAttenuation: true, vertexColors: true, transparent: true,
    opacity: 0.95, depthWrite: false, fog: false,
  }));
  scene.add(stars);

  // 远处行星剪影
  const moon = new THREE.Mesh(
    new THREE.SphereGeometry(140, 32, 24),
    new THREE.MeshBasicMaterial({ color: 0x1d3a5f, fog: false })
  );
  moon.position.set(-900, 320, -1200);
  scene.add(moon);
  const moonHalo = new THREE.Sprite(new THREE.SpriteMaterial({
    map: radialTexture('140,190,255'), transparent: true, opacity: 0.5,
    depthWrite: false, blending: THREE.AdditiveBlending, fog: false,
  }));
  moonHalo.scale.set(900, 900, 1);
  moonHalo.position.copy(moon.position);
  scene.add(moonHalo);

  const updates = [];
  const clock = new THREE.Clock();
  let running = true;

  function resize() {
    renderer.setSize(innerWidth, innerHeight);
    camera.aspect = innerWidth / innerHeight;
    camera.updateProjectionMatrix();
  }
  addEventListener('resize', resize);

  function step(dt) {
    const t = clock.elapsedTime;
    for (const fn of updates) fn(dt, t);
    stars.rotation.y = t * 0.004;
  }

  function loop() {
    const dt = Math.min(0.05, clock.getDelta());
    step(dt);
    renderer.render(scene, camera);
    if (running) requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);

  return {
    renderer, scene, camera, sun,
    onFrame(fn) { updates.push(fn); },
    step,
    start() { if (!running) { running = true; clock.getDelta(); requestAnimationFrame(loop); } },
    stop() { running = false; },
  };
}

export function radialTexture(rgb = '120,200,255') {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  const rg = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  rg.addColorStop(0, `rgba(${rgb},0.95)`);
  rg.addColorStop(0.4, `rgba(${rgb},0.30)`);
  rg.addColorStop(1, `rgba(${rgb},0)`);
  g.fillStyle = rg;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

/** 生成文字标签精灵（屏幕尺寸恒定由调用方按距离缩放） */
export function makeLabel(text, color = '#dbeafe', size = 26) {
  const pad = 10;
  const c = document.createElement('canvas');
  const g = c.getContext('2d');
  g.font = `600 ${size}px "Noto Sans SC", system-ui, sans-serif`;
  const w = Math.ceil(g.measureText(text).width) + pad * 2;
  c.width = w; c.height = size + pad * 2;
  const g2 = c.getContext('2d');
  g2.font = `600 ${size}px "Noto Sans SC", system-ui, sans-serif`;
  g2.fillStyle = 'rgba(3,8,18,0.58)';
  g2.fillRect(0, 0, c.width, c.height);
  g2.fillStyle = color;
  g2.textBaseline = 'middle';
  g2.fillText(text, pad, c.height / 2);
  const tex = new THREE.CanvasTexture(c);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false }));
  sp.userData.bw = c.width; sp.userData.bh = c.height;
  sp.userData.label = true;
  return sp;
}
