// index.js —— ViewMode 管理器：统一 enter / update / exit / onInput
// 用法：
//   const vm = new ViewModeManager({player, camera, scene, buildings, hud, app3d});
//   await vm.setMode('fps');   // fps | third | topdown | vr
//   app3d.onFrame(dt => vm.update(dt));
import { InputState } from './input.js';
import { createFps } from './fps.js';
import { createThird } from './third.js';
import { createTopdown } from './topdown.js';
import { createVr } from './vr.js';

const FACTORIES = { fps: createFps, third: createThird, topdown: createTopdown, vr: createVr };
const LABELS = { fps: 'FPS 视角', third: '第三人称', topdown: '俯视', vr: 'VR' };

export class ViewModeManager {
  constructor(ctx) {
    this.ctx = ctx;
    this.mode = null;
    this.instance = null;
    this.input = new InputState(ctx.canvas || document.getElementById('scene'));
    if (ctx.player) ctx.player.externalInput = true;
    this.errors = [];
    this.onChange = ctx.onChange || null;
  }

  static modes() { return Object.keys(FACTORIES); }
  static label(name) { return LABELS[name] || name; }

  register(name, factory) { FACTORIES[name] = factory; }

  async setMode(name) {
    const key = FACTORIES[name] ? name : 'fps';
    if (this.instance && this.instance.exit) {
      try { this.instance.exit(this.ctx); } catch (e) { console.warn('[viewmode] exit', e); }
    }
    const inst = FACTORIES[key](this.ctx);
    this.instance = inst;
    this.mode = key;
    try {
      await inst.enter(this.ctx);
    } catch (e) {
      this.errors.push({ mode: key, error: String(e && e.message || e) });
      console.warn('[viewmode] enter failed', key, e);
      if (key === 'vr') {
        // VR 进入失败自动回落到 FPS
        return this.setMode('fps');
      }
      throw e;
    }
    if (this.onChange) { try { this.onChange(key); } catch (e) { console.warn('[viewmode] onChange', e); } }
    return key;
  }

  update(dt) {
    if (!this.instance) return;
    if (this.instance.onInput) this.instance.onInput(this.input, dt);
    if (this.instance.update) this.instance.update(dt, this.ctx);
  }

  dispose() {
    if (this.instance && this.instance.exit) this.instance.exit(this.ctx);
    this.input.detach();
    this.instance = null;
  }
}

export { InputState };
