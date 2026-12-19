// input.js —— 输入抽象：键盘 / 鼠标拖拽 / 滚轮 / 手柄 / VR controller 统一成 InputState
/* 模式插件只读 InputState，不直接绑定 DOM。 */

const KEYMAP = {
  KeyW: 'up', ArrowUp: 'up', KeyS: 'down', ArrowDown: 'down',
  KeyA: 'left', ArrowLeft: 'left', KeyD: 'right', ArrowRight: 'right',
  ShiftLeft: 'sprint', ShiftRight: 'sprint', Space: 'brake',
  KeyE: 'interact',
};

export class InputState {
  constructor(canvas) {
    this.canvas = canvas || document.getElementById('scene');
    this.keys = new Set();
    this.lookX = 0; this.lookY = 0;
    this.zoom = 0;
    this.gamepad = { x: 0, y: 0, lookX: 0, lookY: 0, trigger: false };
    this.dragging = false;
    this._lx = 0; this._ly = 0;
    this.attached = false;
    this.attach();
  }

  attach() {
    if (this.attached) return;
    this.attached = true;
    this._onKeyDown = e => {
      const k = KEYMAP[e.code];
      if (k) { this.keys.add(k); e.preventDefault(); }
    };
    this._onKeyUp = e => {
      const k = KEYMAP[e.code];
      if (k) { this.keys.delete(k); e.preventDefault(); }
    };
    this._onBlur = () => this.keys.clear();
    this._onDown = e => {
      if (e.target && e.target.closest && e.target.closest('.dp, .hud, button, input')) return;
      this.dragging = true; this._lx = e.clientX; this._ly = e.clientY;
    };
    this._onMove = e => {
      if (!this.dragging) return;
      this.lookX += (e.clientX - this._lx) * 0.005;
      this.lookY += (e.clientY - this._ly) * 0.004;
      this._lx = e.clientX; this._ly = e.clientY;
    };
    this._onUp = () => { this.dragging = false; };
    this._onWheel = e => {
      if (e.target && e.target.closest && e.target.closest('.dp, .hud')) return;
      this.zoom += e.deltaY > 0 ? 0.1 : -0.1;
    };
    addEventListener('keydown', this._onKeyDown);
    addEventListener('keyup', this._onKeyUp);
    addEventListener('blur', this._onBlur);
    addEventListener('mousedown', this._onDown);
    addEventListener('mousemove', this._onMove);
    addEventListener('mouseup', this._onUp);
    addEventListener('wheel', this._onWheel, { passive: true });
  }

  detach() {
    if (!this.attached) return;
    removeEventListener('keydown', this._onKeyDown);
    removeEventListener('keyup', this._onKeyUp);
    removeEventListener('blur', this._onBlur);
    removeEventListener('mousedown', this._onDown);
    removeEventListener('mousemove', this._onMove);
    removeEventListener('mouseup', this._onUp);
    removeEventListener('wheel', this._onWheel);
    this.attached = false;
  }

  /** 手柄：左摇杆移动、右摇杆视角、RT 冲刺 */
  pollGamepad() {
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    const pad = pads && Array.from(pads).find(Boolean);
    if (!pad) return this.gamepad;
    const dead = v => (Math.abs(v) < 0.15 ? 0 : v);
    this.gamepad.x = dead(pad.axes[0] || 0);
    this.gamepad.y = dead(pad.axes[1] || 0);
    this.gamepad.lookX = dead(pad.axes[2] || 0);
    this.gamepad.lookY = dead(pad.axes[3] || 0);
    this.gamepad.trigger = !!(pad.buttons[7] && pad.buttons[7].value > 0.4);
    return this.gamepad;
  }

  takeLook() {
    const l = { x: this.lookX, y: this.lookY, zoom: this.zoom };
    this.lookX = 0; this.lookY = 0; this.zoom = 0;
    return l;
  }

  axis() {
    const gp = this.pollGamepad();
    let x = 0, y = 0;
    if (this.keys.has('up')) y += 1;
    if (this.keys.has('down')) y -= 1;
    if (this.keys.has('right')) x += 1;
    if (this.keys.has('left')) x -= 1;
    x += gp.x; y -= gp.y;
    return { x: Math.max(-1, Math.min(1, x)), y: Math.max(-1, Math.min(1, y)),
             sprint: this.keys.has('sprint') || gp.trigger };
  }
}

export { KEYMAP };
