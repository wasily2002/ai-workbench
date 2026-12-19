// topdown.js —— 俯视/战术视角（相机在天上跟随，角色仍可见）
/* global THREE */
export function createTopdown(ctx) {
  const state = { yaw: 0, pitch: 1.05, dist: 120, target: new THREE.Vector3() };
  return {
    name: 'topdown',
    label: '俯视',
    enter() {
      ctx.player.mesh.visible = true;
      ctx.player.camYaw = 0;
      if (ctx.camera) { ctx.camera.fov = 44; ctx.camera.updateProjectionMatrix(); }
    },
    update(dt) {
      const p = ctx.player.pos;
      state.target.lerp(new THREE.Vector3(p.x, 2, p.z), 1 - Math.pow(0.0008, dt));
      const cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
      const cx = state.target.x + Math.sin(state.yaw) * cp * state.dist;
      const cy = state.target.y + sp * state.dist;
      const cz = state.target.z + Math.cos(state.yaw) * cp * state.dist;
      ctx.camera.position.lerp(new THREE.Vector3(cx, cy, cz), 1 - Math.pow(0.001, dt));
      ctx.camera.lookAt(state.target);
    },
    onInput(input) {
      const l = input.takeLook();
      state.yaw -= l.x * 1.2;
      state.pitch = Math.max(0.5, Math.min(1.4, state.pitch + l.y));
      if (l.zoom) state.dist = Math.max(60, Math.min(260, state.dist * (1 + l.zoom)));
      ctx.player.camYaw = state.yaw;
    },
    exit() { ctx.player.camYaw = 0; },
  };
}
