/**
 * 动画系统：按 clip 数据插值 Transform。
 * clip = { name, duration, tracks:[{entity, from:{x,y,z}, to:{x,y,z}}] }
 */
export class AnimationSystem {
  constructor() { this.priority = 40; this.clips = []; }
  addClip(clip) { this.clips.push({ time: 0, loop: true, ...clip }); return this; }
  update(ecs, dt) {
    for (const clip of this.clips) {
      if (!clip.tracks || !clip.duration) continue;
      clip.time = (clip.time + dt) % (clip.loop === false ? clip.duration + 1 : clip.duration);
      const t = Math.min(1, clip.time / clip.duration);
      for (const tr of clip.tracks) {
        const comp = ecs.get(tr.entity, 'Transform');
        if (!comp) continue;
        comp.position.x = tr.from.x + (tr.to.x - tr.from.x) * t;
        comp.position.y = tr.from.y + (tr.to.y - tr.from.y) * t;
        comp.position.z = tr.from.z + (tr.to.z - tr.from.z) * t;
      }
    }
  }
}
export default AnimationSystem;
