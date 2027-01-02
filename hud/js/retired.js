/* R242：从菜单撤下的页面，进来给一条「这页是什么、搬去哪了」的说明条。
 * R244：加工仿真不在这里了 —— 那一页连同后端（CNC 材料/工艺/机床/刀路）已整体删除，
 *       老链接由 app/main.py 的 /hud/machining.html 路由 307 到首页。
 * R263：驾驶舱(index) / 微观(micro) / 意识体(entity) 三页已**物理删除**，老链接由 app/main.py
 *       各自 307 走（首页 / 首页 / 门牌号链），所以这里不再给它们留说明条；
 *       这份 RETIRED 现在只剩「文件还在、只是不进菜单」的页。
 */
(function () {
  var RETIRED = {
    // R251：crm.html 已连同 crm.js / app/crm_api.py 一起删除，老链接由 /hud/crm.html 路由 307 到邮件页，
    // 所以这里不再需要它的说明条。
    'universe.html': ['星图（2D 宇宙视图）已并入「我的世界」里的「星图」场景，不再单独占一个入口。', 'universe3d.html']
  };
  var path = location.pathname;
  var file = (path.split('/').pop() || '').split('?')[0];
  // `/hud/` 这种目录地址以前由 static 的 html=True 兜到 index.html（R263 起 index.html 已删，
  // 目录地址改由 app/main.py 的 /hud 路由 307 到首页），这里不再按 index 认。
  var r = RETIRED[file];
  if (!r) return;
  function paint() {
    if (document.getElementById('wbRetired')) return;
    var bar = document.createElement('div');
    bar.id = 'wbRetired';
    bar.style.cssText = 'position:fixed;left:0;right:0;top:0;z-index:9999;display:flex;gap:12px;' +
      'align-items:center;padding:9px 16px;font:13px/1.5 "Noto Sans SC",system-ui,sans-serif;' +
      'background:#111a2b;color:#cdd9ea;border-bottom:1px solid rgba(125,211,252,.28)';
    bar.innerHTML = '<span style="flex:1">' + r[0] + '</span>' +
      '<a href="/hud/' + r[1] + '" style="color:#7dd3fc;text-decoration:none;white-space:nowrap">去那边 →</a>';
    document.body.appendChild(bar);
    document.body.style.paddingTop = '38px';
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', paint);
  else paint();
})();
