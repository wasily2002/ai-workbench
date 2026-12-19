// vr.js —— WebXR 沉浸式模式（不引入新引擎，three r128 原生 XR）
/* global THREE */
export function createVr(ctx) {
  let session = null;
  let saved = null;

  function forward() {
    return new THREE.Vector3(-Math.sin(ctx.player.camYaw), 0, -Math.cos(ctx.player.camYaw));
  }

  return {
    name: 'vr',
    label: 'VR',
    async enter() {
      if (!navigator.xr) throw new Error('WebXR 不可用（需要 https 或 localhost + 支持 XR 的浏览器）');
      const supported = await navigator.xr.isSessionSupported('immersive-vr').catch(() => false);
      if (!supported) throw new Error('当前设备不支持 immersive-vr');
      const renderer = ctx.app3d && ctx.app3d.renderer;
      if (!renderer) throw new Error('renderer 缺失');
      session = await navigator.xr.requestSession('immersive-vr', {
        optionalFeatures: ['local-floor', 'bounded-floor'],
      });
      renderer.xr.enabled = true;
      await renderer.xr.setSession(session);
      saved = { start: ctx.app3d.start, stop: ctx.app3d.stop };
      ctx.app3d.stop();
      renderer.setAnimationLoop(() => {
        const dt = 0.016;
        ctx.app3d.step(dt);
        // 相机跟随玩家眼位
        ctx.camera.position.set(ctx.player.pos.x, ctx.player.eyeHeight, ctx.player.pos.z);
        renderer.render(ctx.scene, ctx.camera);
      });
      session.addEventListener('selectstart', () => {
        const f = forward().multiplyScalar(6);
        const p = ctx.player.pos;
        ctx.player.pos.set(p.x + f.x, 0, p.z + f.z);
      });
      session.addEventListener('end', () => {
        renderer.setAnimationLoop(null);
        renderer.xr.enabled = false;
        session = null;
        if (saved && saved.start) saved.start();
      });
      if (ctx.player) ctx.player.mesh.visible = false;
    },
    update() { /* XR 帧由 setAnimationLoop 驱动 */ },
    onInput() {},
    exit() {
      if (session) { session.end().catch(() => {}); session = null; }
      if (ctx.player) ctx.player.mesh.visible = true;
    },
  };
}
