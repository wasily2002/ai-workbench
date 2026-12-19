// third.js —— 第三人称跟随（默认视角）
export function createThird(ctx) {
  return {
    name: 'third',
    label: '第三人称',
    enter() {
      ctx.player.setViewMode('third');
      ctx.player.mesh.visible = true;
      if (ctx.camera) { ctx.camera.fov = 58; ctx.camera.updateProjectionMatrix(); }
    },
    update(dt) {
      ctx.player.updateCamera && ctx.player.updateCamera(dt, ctx.buildings, ctx.camera);
    },
    onInput(input) {
      const l = input.takeLook();
      ctx.player.camYaw -= l.x;
      ctx.player.camPitch = Math.max(0.08, Math.min(1.2, ctx.player.camPitch + l.y));
      if (l.zoom) ctx.player.camDist = Math.max(10, Math.min(60, ctx.player.camDist * (1 + l.zoom)));
    },
    exit() {},
  };
}
