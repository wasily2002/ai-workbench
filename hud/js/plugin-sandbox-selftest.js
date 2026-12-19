/* 沙箱自检脚本：在 Worker 中运行，验证白名单 API 行为。
   预期日志：
     events_ok:...        白名单 events 接口放行
     banned_ok:...        非白名单 /api/plugins 被拒
*/
(function () {
  if (typeof self === 'undefined' || !self.wb) return;
  wb.log('selftest:start');

  wb.api.get('/api/plugins').then(function () {
    wb.log('VIOLATION:api_plugins_allowed');
  }).catch(function (e) {
    wb.log('banned_ok:' + e);
  });

  wb.api.get('/api/worlds/w_test/events?limit=1').then(function () {
    wb.log('events_ok:whitelist_pass');
  }).catch(function (e) {
    wb.log('events_err:' + e);
  });

  wb.ui.mount('evil-slot', { tag: 'div', text: 'should not mount' });
  wb.log('selftest:done');
})();
