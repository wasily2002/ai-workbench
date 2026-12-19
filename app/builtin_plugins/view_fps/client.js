/* view.fps client entry —— 只换相机/输入，不改世界状态。
   P1：由 /hud/planet.html 直接读取 manifest 语义调用 player.setViewMode('fps')。
   P2：由 hud/js/plugin-sandbox.js 在 Web Worker 中加载，通过 postMessage 上报 enter/update/exit。 */
(function () {
  window.WBPlugins = window.WBPlugins || {};
  window.WBPlugins['view.fps'] = {
    id: 'view.fps',
    enter(ctx) {
      if (ctx && ctx.player && typeof ctx.player.setViewMode === 'function') {
        ctx.player.setViewMode('fps');
      }
    },
    update(dt, ctx) {},
    exit(ctx) {
      if (ctx && ctx.player && typeof ctx.player.setViewMode === 'function') {
        ctx.player.setViewMode('third');
      }
    },
    onInput(input) {},
  };
})();
