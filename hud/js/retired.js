/* R242：从菜单撤下的五个页面（商机 / 星图 / 驾驶舱 / 微观 / 意识体）。
 * R244：加工仿真不在这里了 —— 那一页连同后端（CNC 材料/工艺/机床/刀路）已整体删除，
 *       老链接由 app/main.py 的 /hud/machining.html 路由 307 到首页。
 *
用户的原话是「这些是做什么的、是不是没啥用」，所以不是删文件，而是把入口撤掉、
页面保留（书签/直达链接还能打开），并在顶上老实写一句：这页是什么、搬到哪儿去了。
这样任何一条老链接点进来都不会看到「莫名其妙的仪表盘」，而是看到一句人话。
*/
(function () {
  var RETIRED = {
    // R251：crm.html 已连同 crm.js / app/crm_api.py 一起删除，老链接由 /hud/crm.html 路由 307 到邮件页，
    // 所以这里不再需要它的说明条。
    'universe.html': ['星图（2D 宇宙视图）已并入「我的世界」里的「星图」场景，不再单独占一个入口。', 'universe3d.html'],
    'index.html':    ['驾驶舱（地表开车 + 遥测仪表盘）和「我的世界」的地表场景是同一套东西，已从菜单撤下。', 'universe3d.html'],
    'micro.html':    ['微观（厘米级六轴机械臂抓放）已从菜单撤下：它是实验台，不是日常要用的功能。', 'model3d.html'],
    'entity.html':   ['意识体（给动物/人/车建 DID 身份）已从菜单撤下：身份登记走门牌号链，不再单独一页。', 'chain3d.html']
  };
  var path = location.pathname;
  var file = (path.split('/').pop() || '').split('?')[0];
  // `/hud/` 这种目录地址由 static 的 html=True 兜到 index.html，得按 index 认
  if (!file) file = 'index.html';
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
