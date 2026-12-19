// player.js —— 第三人称运动学控制器（角色 + 跟随相机 + 建筑碰撞）
/* global THREE */

const KEYMAP = {
  KeyW: 'up', ArrowUp: 'up', KeyS: 'down', ArrowDown: 'down',
  KeyA: 'left', ArrowLeft: 'left', KeyD: 'right', ArrowRight: 'right',
  ShiftLeft: 'sprint', ShiftRight: 'sprint', Space: 'brake',
};

export class Player {
  constructor(scene) {
    this.pos = new THREE.Vector3(0, 0, 46);
    this.vel = new THREE.Vector3();
    this.heading = 0;
    this.energy = 100;
    this.keys = new Set();
    this.camYaw = 0;            // 相机在角色 +z 后方，角色朝城市中心
    this.camPitch = 0.3;
    this.camDist = 34;
    this.viewMode = 'third';    // third | fps（由 view 插件切换）
    this.eyeHeight = 3.4;       // view_fps 眼高
    this.dragging = false;
    this._lastX = 0; this._lastY = 0;
    this.externalInput = false;   // ViewModeManager 接管输入时为 true

    const g = new THREE.Group();
    const body = new THREE.Mesh(
      (THREE.CapsuleGeometry ? new THREE.CapsuleGeometry(0.95, 1.8, 6, 12) : new THREE.CylinderGeometry(0.95, 0.95, 2.8, 12)),
      new THREE.MeshStandardMaterial({ color: 0x1e3a5f, emissive: 0x0b2a44, emissiveIntensity: 0.6, metalness: 0.4, roughness: 0.4 })
    );
    body.position.y = 1.75;
    body.castShadow = true;
    g.add(body);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.78, 16, 12),
      new THREE.MeshStandardMaterial({ color: 0x22405f, emissive: 0x123047, emissiveIntensity: 0.6, roughness: 0.5 }));
    head.position.set(0, 3.75, 0);
    head.castShadow = true;
    g.add(head);

    const visor = new THREE.Mesh(new THREE.BoxGeometry(1.05, 0.3, 0.22),
      new THREE.MeshStandardMaterial({ color: 0x7dd3fc, emissive: 0x22d3ee, emissiveIntensity: 1.8 }));
    visor.position.set(0, 3.85, 0.66);
    g.add(visor);

    const shoulders = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.35, 0.9),
      new THREE.MeshStandardMaterial({ color: 0x16233a, emissive: 0x0b3b57, emissiveIntensity: 0.5 }));
    shoulders.position.set(0, 3.1, 0);
    g.add(shoulders);

    const pack = new THREE.Mesh(new THREE.BoxGeometry(1.4, 1.6, 0.8),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, emissive: 0x1d4ed8, emissiveIntensity: 0.5 }));
    pack.position.set(0, 2.5, -1);
    g.add(pack);

    const ring = new THREE.Mesh(new THREE.RingGeometry(1.9, 2.35, 32),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.55, side: THREE.DoubleSide }));
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.08;
    g.add(ring);

    g.position.copy(this.pos);
    scene.add(g);
    this.mesh = g;
    this.ring = ring;

    this._bind();
  }

  _bind() {
    addEventListener('keydown', e => {
      if (this.externalInput) return;
      const k = KEYMAP[e.code];
      if (k) { this.keys.add(k); e.preventDefault(); }
    });
    addEventListener('keyup', e => {
      if (this.externalInput) return;
      const k = KEYMAP[e.code];
      if (k) { this.keys.delete(k); e.preventDefault(); }
    });
    addEventListener('blur', () => this.keys.clear());

    const cvs = document.getElementById('scene');
    cvs.addEventListener('mousedown', e => {
      if (this.externalInput) return;
      this.dragging = true; this._lastX = e.clientX; this._lastY = e.clientY;
      cvs.style.cursor = 'grabbing';
    });
    addEventListener('mousemove', e => {
      if (!this.dragging) return;
      const dx = e.clientX - this._lastX, dy = e.clientY - this._lastY;
      this._lastX = e.clientX; this._lastY = e.clientY;
      this.camYaw -= dx * 0.005;
      this.camPitch = Math.max(0.08, Math.min(1.2, this.camPitch + dy * 0.004));
    });
    addEventListener('mouseup', () => {
      this.dragging = false;
      if (cvs) cvs.style.cursor = 'grab';
    });
    cvs.addEventListener('wheel', e => {
      if (this.externalInput) return;
      e.preventDefault();
      this.camDist = Math.max(10, Math.min(60, this.camDist * (e.deltaY > 0 ? 1.1 : 0.9)));
    }, { passive: false });
  }

  get speed() { return Math.hypot(this.vel.x, this.vel.z); }

  setViewMode(mode) {
    this.viewMode = mode === 'fps' ? 'fps' : 'third';
    // fps 下视线接近水平（眼高看塔楼/核心），走位仍用 WASD
    this.camPitch = this.viewMode === 'fps' ? 0.22 : 0.3;
    return this.viewMode;
  }

  update(dt, buildings, camera) {
    this.updateBody(dt, buildings);
    this.updateCamera(dt, buildings, camera);
  }

  updateBody(dt, buildings, axis) {
    const k = this.keys;
    // 外部输入（ViewModeManager / InputState）优先：接管后本类不再监听键盘
    const ext = axis || null;
    const sprint = (ext ? !!ext.sprint : k.has('sprint')) && this.energy > 0;
    const accel = sprint ? 190 : 95;
    const maxSp = sprint ? 36 : 19;

    // 相机朝向为基准
    const fx = -Math.sin(this.camYaw), fz = -Math.cos(this.camYaw);
    const rx = -fz, rz = fx;
    let ax = 0, ay = 0;
    if (ext) {
      ax = ext.x || 0; ay = ext.y || 0;
    } else {
      if (k.has('up')) ay += 1;
      if (k.has('down')) ay -= 1;
      if (k.has('right')) ax += 1;
      if (k.has('left')) ax -= 1;
    }
    const len = Math.hypot(ax, ay);
    if (len > 0.001) {
      const nx = ax / len, ny = ay / len;
      const ix = fx * ny + rx * nx, iz = fz * ny + rz * nx;
      this.vel.x += ix * accel * dt;
      this.vel.z += iz * accel * dt;
    } else {
      this.vel.x *= Math.exp(-4.2 * dt);
      this.vel.z *= Math.exp(-4.2 * dt);
    }
    if (!ext && k.has('brake')) { this.vel.x *= Math.exp(-9 * dt); this.vel.z *= Math.exp(-9 * dt); }

    const sp = this.speed;
    if (sp > maxSp) { this.vel.x = this.vel.x / sp * maxSp; this.vel.z = this.vel.z / sp * maxSp; }

    this.pos.x += this.vel.x * dt;
    this.pos.z += this.vel.z * dt;

    // 建筑碰撞（圆形推开）
    for (const b of buildings) {
      const dx = this.pos.x - b.position.x, dz = this.pos.z - b.position.z;
      const d = Math.hypot(dx, dz);
      const minD = b.radius + 1.4;
      if (d < minD && d > 0.0001) {
        this.pos.x = b.position.x + dx / d * minD;
        this.pos.z = b.position.z + dz / d * minD;
        this.vel.multiplyScalar(0.3);
      }
    }
    // 城市边界
    const r = Math.hypot(this.pos.x, this.pos.z);
    if (r > 312) {
      const s = 312 / r;
      this.pos.x *= s; this.pos.z *= s;
      this.vel.multiplyScalar(0.4);
    }

    // 朝向
    if (sp > 0.6) {
      const target = Math.atan2(this.vel.x, this.vel.z);
      let diff = target - this.heading;
      while (diff > Math.PI) diff -= Math.PI * 2;
      while (diff < -Math.PI) diff += Math.PI * 2;
      this.heading += diff * Math.min(1, dt * 10);
    }
    this.mesh.position.set(this.pos.x, 0, this.pos.z);
    this.mesh.rotation.y = this.heading;
    this.ring.material.opacity = 0.35 + Math.min(0.4, sp / 60);

    // 能量
    if (sprint && len > 0.1) this.energy = Math.max(0, this.energy - 11 * dt);
    else this.energy = Math.min(100, this.energy + 9 * dt);

  }

  /** 相机：按 viewMode 切换第一/第三人称（ViewMode 也可直接接管相机） */
  updateCamera(dt, buildings, camera) {
    if (this.viewMode === 'fps') {
      const ex = this.pos.x, ez = this.pos.z, ey = this.eyeHeight;
      camera.position.lerp(new THREE.Vector3(ex, ey, ez), 1 - Math.pow(0.0001, dt));
      const cp = Math.cos(this.camPitch), sp2 = Math.sin(this.camPitch);
      camera.lookAt(
        ex - Math.sin(this.camYaw) * cp * 10,
        ey - sp2 * 10,
        ez - Math.cos(this.camYaw) * cp * 10);
      this.mesh.visible = false;
      return;
    }
    this.mesh.visible = true;
    const target = new THREE.Vector3(this.pos.x, 3.8, this.pos.z);
    const cd = this.camDist;
    const cx = target.x + Math.sin(this.camYaw) * Math.cos(this.camPitch) * cd;
    const cy = target.y + Math.sin(this.camPitch) * cd + 1.2;
    const cz = target.z + Math.cos(this.camYaw) * Math.cos(this.camPitch) * cd;
    let px = cx, py = cy, pz = cz;
    for (const b of buildings) {
      const h = b.height || 20;
      const d = Math.hypot(px - b.position.x, pz - b.position.z);
      if (d < b.radius + 3 && py < h + 6) py = h + 8;
    }
    camera.position.lerp(new THREE.Vector3(px, py, pz), 1 - Math.pow(0.0005, dt));
    camera.lookAt(target);
  }
}
