/**
 * LOD 系统：按摄像机距离切换层级，控制 draw call。
 * compound 上 LOD 组件：{ levels:[{maxDistance, kind}], active:0 }
 */
export class LODSystem {
  constructor(camera) { this.priority = 85; this.camera = camera; }
  update(ecs) {
    const cam = this.camera;
    if (!cam) return;
    for (const e of ecs.entities) {
      const lod = ecs.get(e, 'LOD');
      const tr = ecs.get(e, 'Transform');
      const mesh = ecs.get(e, 'Mesh');
      if (!lod || !tr || !mesh || !lod.levels?.length) continue;
      const dx = tr.position.x - cam.position.x;
      const dy = tr.position.y - cam.position.y;
      const dz = tr.position.z - cam.position.z;
      const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
      let idx = lod.levels.findIndex(l => dist <= l.maxDistance);
      if (idx < 0) idx = lod.levels.length - 1;
      if (idx !== lod.active) {
        lod.active = idx;
        mesh.kind = lod.levels[idx].kind || mesh.kind;
      }
    }
  }
}
export default LODSystem;
