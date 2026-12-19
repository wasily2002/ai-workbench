/* 示例 client entry（view/asset 插件用；sim 插件也可留作 HUD 小组件）。
   运行环境：Web Worker（hud/js/plugin-sandbox.js），无 DOM、无 eval。
   可用 API 只有 wb.api.get/post（白名单）、wb.ui.mount(slot, {tag,text})、wb.onWorldEvent(cb)。 */
(function () {
  var mod = {
    id: 'sim.demo',
    enter: function (ctx) {
      if (typeof wb !== 'undefined') {
        wb.ui.mount('hud-right', { tag: 'div', text: '示例插件已挂载' });
      }
    },
    update: function (dt, ctx) {},
    exit: function (ctx) {},
    onInput: function (input) {},
    onWorldEvent: function (ev) {
      if (typeof wb !== 'undefined' && ev && ev.event_type === 'demo_tick') {
        wb.ui.mount('bottom', { tag: 'span', text: 'tick ' + (ev.payload && ev.payload.tick) });
      }
    },
  };
  if (typeof self !== 'undefined') self.WBPlugins = self.WBPlugins || {};
  if (typeof self !== 'undefined') self.WBPlugins[mod.id] = mod;
  if (typeof window !== 'undefined') {
    window.WBPlugins = window.WBPlugins || {};
    window.WBPlugins[mod.id] = mod;
  }
})();
