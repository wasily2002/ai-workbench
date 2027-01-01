/* 星尘收集 —— 世界游戏引擎（一个模板，多个宿主画布共用）
 * 宿主：hud/games.html（游戏工作台）、hud/planet.html（世界页弹窗里直接玩）
 * 用法：
 *   const eng = new WBStardust(canvas, hostEl);
 *   eng.start(cfg, { onTick(snap), onEnd(result) });
 *   eng.hurry();  eng.stop();  eng.state();
 * 约定：只有 running 时才吃键，并且走捕获阶段 + stopPropagation —— 星球页本身用 WASD 走人，
 *       不拦住的话在弹窗里玩游戏会顺手把星球上的角色也开走。
 */
(function () {
  const KEYMAP = {
    ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down',
    KeyA: 'left', KeyD: 'right', KeyW: 'up', KeyS: 'down',
  };
  const ACC = 520, VMAX = 300, PICK_R = 34;

  class WBStardust {
    constructor(canvas, host) {
      this.cv = canvas;
      this.host = host || canvas.parentElement;
      this.ctx = canvas.getContext('2d');
      this.keys = new Set();
      this.running = false;
      this.raf = 0;
      this.cfg = { duration_s: 30, orbs: 18, world_size: 1000 };
      this.onTick = null;
      this.onEnd = null;
      this.ship = { x: 0, z: 0, vx: 0, vz: 0 };
      this.orbs = [];
      this.left = 0;
      this.score = 0;
      this.last = 0;

      this._kd = (e) => {
        if (!this.running) return;
        const k = KEYMAP[e.code];
        if (!k) return;
        this.keys.add(k);
        e.preventDefault();
        e.stopPropagation();
      };
      this._ku = (e) => {
        const k = KEYMAP[e.code];
        if (k) this.keys.delete(k);
      };
      window.addEventListener('keydown', this._kd, true);
      window.addEventListener('keyup', this._ku, true);

      // 画布跟着宿主实测尺寸走（弹窗开关、窗口缩放、一屏锁定都会改高度）
      this._ro = new ResizeObserver(() => this.resize());
      this._ro.observe(this.host);
      this.resize();
    }

    resize() {
      const r = this.host.getBoundingClientRect();
      const w = Math.max(320, Math.round(r.width || this.cv.clientWidth));
      const h = Math.max(240, Math.round(r.height || this.cv.clientHeight));
      if (this.cv.width !== w || this.cv.height !== h) { this.cv.width = w; this.cv.height = h; }
      if (!this.running) this.draw();
    }

    start(cfg, hooks) {
      this.cfg = Object.assign({ duration_s: 30, orbs: 18, world_size: 1000 }, cfg || {});
      this.onTick = (hooks && hooks.onTick) || null;
      this.onEnd = (hooks && hooks.onEnd) || null;
      this.resize();
      this.spawn(this.cfg.orbs);
      this.left = this.cfg.duration_s;
      this.score = 0;
      this.last = performance.now();
      this.running = true;
      this.tick();
      return this.state();
    }

    spawn(n) {
      this.orbs = [];
      for (let i = 0; i < n; i++) {
        this.orbs.push({
          x: (Math.random() - 0.5) * this.cfg.world_size * 0.86,
          z: (Math.random() - 0.5) * this.cfg.world_size * 0.86,
          ph: Math.random() * 6.28, got: false,
        });
      }
      this.ship = { x: 0, z: 0, vx: 0, vz: 0 };
    }

    // 只读：给取证脚本缩短一局，不改变计分口径（结算仍按 cfg.duration_s 记 duration_ms）
    hurry() { if (this.running) this.left = Math.min(this.left, 0.4); }

    stop() {
      this.running = false;
      cancelAnimationFrame(this.raf);
      this.keys.clear();
    }

    state() {
      return {
        running: this.running,
        left: Number(this.left.toFixed(2)),
        score: this.score,
        orbs: this.orbs.length,
        got: this.orbs.filter(o => o.got).length,
        ship: { x: Math.round(this.ship.x), z: Math.round(this.ship.z) },
      };
    }

    tick() {
      cancelAnimationFrame(this.raf);
      const step = (now) => {
        const dt = Math.min(0.05, (now - this.last) / 1000);
        this.last = now;
        if (this.running) {
          this.left -= dt;
          if (this.left <= 0) { this.left = 0; this.finish(); return; }
          this.physics(dt);
        }
        this.draw();
        this.raf = requestAnimationFrame(step);
      };
      this.raf = requestAnimationFrame(step);
    }

    physics(dt) {
      let ax = 0, az = 0;
      if (this.keys.has('left')) ax -= 1;
      if (this.keys.has('right')) ax += 1;
      if (this.keys.has('up')) az -= 1;
      if (this.keys.has('down')) az += 1;
      const L = Math.hypot(ax, az) || 1;
      this.ship.vx += (ax / L) * ACC * dt;
      this.ship.vz += (az / L) * ACC * dt;
      const sp = Math.hypot(this.ship.vx, this.ship.vz);
      if (sp > VMAX) { this.ship.vx *= VMAX / sp; this.ship.vz *= VMAX / sp; }
      if (!ax && !az) { this.ship.vx *= Math.pow(0.02, dt); this.ship.vz *= Math.pow(0.02, dt); }
      this.ship.x += this.ship.vx * dt;
      this.ship.z += this.ship.vz * dt;
      const half = this.cfg.world_size / 2;
      this.ship.x = Math.max(-half, Math.min(half, this.ship.x));
      this.ship.z = Math.max(-half, Math.min(half, this.ship.z));
      for (const o of this.orbs) {
        if (o.got) continue;
        if (Math.hypot(o.x - this.ship.x, o.z - this.ship.z) < PICK_R) { o.got = true; this.score++; }
      }
      if (this.onTick) this.onTick(this.state());
    }

    proj(x, z) {
      const k = Math.min(this.cv.width, this.cv.height) / (this.cfg.world_size * 1.08);
      return [this.cv.width / 2 + x * k, this.cv.height / 2 + z * k];
    }

    draw() {
      const ctx = this.ctx, cv = this.cv, size = this.cfg.world_size;
      ctx.clearRect(0, 0, cv.width, cv.height);
      const step = size / 8;
      ctx.strokeStyle = 'rgba(96,165,250,.10)';
      ctx.lineWidth = 1;
      const cx = this.proj(0, 0)[0], cy = this.proj(0, 0)[1];
      const halfPx = Math.min(cv.width, cv.height) / (size * 1.08) * (size / 2);
      for (let i = -4; i <= 4; i++) {
        const off = (i * step) * Math.min(cv.width, cv.height) / (size * 1.08);
        ctx.beginPath(); ctx.moveTo(cx + off, cy - halfPx); ctx.lineTo(cx + off, cy + halfPx); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(cx - halfPx, cy + off); ctx.lineTo(cx + halfPx, cy + off); ctx.stroke();
      }
      const tt = performance.now() / 1000;
      for (const o of this.orbs) {
        if (o.got) continue;
        const [x, y] = this.proj(o.x, o.z);
        const pulse = 0.75 + 0.25 * Math.sin(tt * 2.4 + o.ph);
        const g = ctx.createRadialGradient(x, y, 0, x, y, 16 * pulse);
        g.addColorStop(0, 'rgba(125,211,252,.95)');
        g.addColorStop(0.45, 'rgba(56,189,248,.45)');
        g.addColorStop(1, 'rgba(56,189,248,0)');
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.arc(x, y, 16 * pulse, 0, 6.283); ctx.fill();
      }
      const [px, py] = this.proj(this.ship.x, this.ship.z);
      ctx.save();
      ctx.translate(px, py);
      ctx.rotate(Math.atan2(this.ship.vz, this.ship.vx));
      ctx.fillStyle = '#e6f1ff';
      ctx.beginPath(); ctx.moveTo(14, 0); ctx.lineTo(-9, 8); ctx.lineTo(-5, 0); ctx.lineTo(-9, -8); ctx.closePath(); ctx.fill();
      ctx.restore();
      ctx.strokeStyle = 'rgba(56,189,248,.45)';
      ctx.beginPath(); ctx.arc(px, py, 22, 0, 6.283); ctx.stroke();
    }

    finish() {
      this.running = false;
      this.keys.clear();
      const res = { score: this.score, orbs: this.orbs.length, got: this.orbs.filter(o => o.got).length,
                    duration_ms: Math.round(this.cfg.duration_s * 1000) };
      this.draw();
      if (this.onEnd) this.onEnd(res);
      return res;
    }
  }

  window.WBStardust = WBStardust;
})();
