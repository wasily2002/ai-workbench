// fps.js —— 第一人称（眼高 3.4，隐藏化身）
export function createFps(ctx) {
  return {
    name: 'fps',
    label: 'FPS 视角',
    enter() {
      ctx.player.setViewMode('fps');
      ctx.player.mesh.visible = false;
      if (ctx.camera) { ctx.camera.fov = 72; ctx.camera.updateProjectionMatrix(); }
      if (ctx.hud && ctx.hud.setCrosshair) ctx.hud.setCrosshair(true);
    },
    update(dt) {
      ctx.player.updateCamera && ctx.player.updateCamera(dt, ctx.buildings, ctx.camera);
    },
    onInput(input) {
      const l = input.takeLook();
      ctx.player.camYaw -= l.x;
      ctx.player.camPitch = Math.max(-0.6, Math.min(1.0, ctx.player.camPitch + l.y));
    },
    exit() {
      ctx.player.mesh.visible = true;
      if (ctx.hud && ctx.hud.setCrosshair) ctx.hud.setCrosshair(false);
    },
  };
}
