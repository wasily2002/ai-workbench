/**
 * 网络系统：把本地 Transform 变化按固定频率发给串流通道（WebSocket），
 * 并应用远端 authority 下发的状态。
 */
export class NetworkSystem {
  constructor({ url, worldId, interval = 100 } = {}) {
    this.priority = 20;
    this.url = url; this.worldId = worldId; this.interval = interval;
    this.acc = 0; this.ws = null; this.remote = new Map();
  }
  connect(token) {
    if (!this.url || typeof WebSocket === 'undefined') return this;
    const u = new URL(this.url);
    if (token) u.searchParams.set('token', token);
    this.ws = new WebSocket(u.toString());
    this.ws.addEventListener('message', (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'state' && msg.entities) {
          for (const [id, tr] of Object.entries(msg.entities)) this.remote.set(Number(id), tr);
        }
      } catch (_) { /* 忽略非法帧 */ }
    });
    return this;
  }
  update(ecs, dt) {
    for (const [id, tr] of this.remote) {
      const comp = ecs.get(id, 'Transform');
      if (comp) { comp.position = { ...tr }; }
    }
    this.acc += dt * 1000;
    if (this.acc < this.interval) return;
    this.acc = 0;
    if (!this.ws || this.ws.readyState !== 1) return;
    const entities = {};
    for (const e of ecs.entities) {
      const tr = ecs.get(e, 'Transform');
      if (tr) entities[e] = tr.position;
    }
    this.ws.send(JSON.stringify({ type: 'state', world: this.worldId, entities }));
  }
}
export default NetworkSystem;
