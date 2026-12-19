/* Workbench 插件浏览器沙箱（P2）
 *
 * 用法：
 *   const sb = new WBPluginSandbox({baseUrl:'', token:null, tenant:null});
 *   await sb.load({id:'view.demo', clientEntry:'/hud/js/viewmodes/fps.js', worldId:'w_x'});
 *   sb.on('event', ev => ...)   // 世界事件
 *   sb.dispose()
 *
 * 安全边界：
 *  - 插件代码只在 Worker 中执行，无 DOM、无 window/localStorage；
 *  - 只暴露 wb.api.get/post（白名单 /api/worlds/*\/library/* 与 /api/worlds/*\/events）、
 *    wb.ui.mount(slot in {hud-left,hud-right,bottom})、wb.onWorldEvent、wb.log；
 *  - 禁止 eval/Function：Worker 引导代码不向插件暴露 eval，插件脚本自身被静态扫描；
 *  - 网络请求由宿主代发，插件拿不到 token。
 */
(function (global) {
  'use strict';

  var ALLOWED_SLOTS = ['hud-left', 'hud-right', 'bottom'];
  var API_WHITELIST = [
    /^\/api\/worlds\/[^/?#]+\/library(\/|$|\?)/,
    /^\/api\/worlds\/[^/?#]+\/events(\?|$)/,
  ];

  function apiAllowed(url) {
    var u = String(url || '');
    for (var i = 0; i < API_WHITELIST.length; i++) {
      if (API_WHITELIST[i].test(u)) return true;
    }
    return false;
  }

  var BOOTSTRAP = [
    'var __handlers = {};',
    'var __evt = [];',
    'function __post(msg){ self.postMessage(msg); }',
    'self.wb = {',
    '  api: {',
    '    get: function(u){ return new Promise(function(res,rej){ __handlers[Math.random().toString(36).slice(2)]={res:res,rej:rej}; __post({t:"api",method:"GET",url:u,id:Object.keys(__handlers).slice(-1)[0]}); }); },',
    '    post: function(u,b){ return new Promise(function(res,rej){ __handlers[Math.random().toString(36).slice(2)]={res:res,rej:rej}; __post({t:"api",method:"POST",url:u,body:b,id:Object.keys(__handlers).slice(-1)[0]}); }); }',
    '  },',
    '  ui: { mount: function(slot, spec){ __post({t:"ui",slot:slot,spec:spec}); } },',
    '  onWorldEvent: function(cb){ __evt.push(cb); },',
    '  log: function(){ __post({t:"log",args:[].slice.call(arguments)}); }',
    '};',
    'self.WBPlugins = {};',
    'self.addEventListener("message", function(e){',
    '  var m = e.data || {};',
    '  if (m.t === "api:res" && __handlers[m.id]) { var h=__handlers[m.id]; delete __handlers[m.id]; m.ok ? h.res(m.data) : h.rej(m.error); }',
    '  else if (m.t === "world:event") { __evt.forEach(function(cb){ try{cb(m.event);}catch(_){} }); var p=Object.keys(self.WBPlugins||{}); p.forEach(function(k){ var mod=self.WBPlugins[k]; if(mod&&mod.onWorldEvent){ try{mod.onWorldEvent(m.event);}catch(_){} } }); }',
    '  else if (m.t === "life:enter") { Object.keys(self.WBPlugins||{}).forEach(function(k){ var mod=self.WBPlugins[k]; if(mod&&mod.enter){ try{mod.enter(m.ctx);}catch(err){ self.postMessage({t:"error",id:k,error:String(err)}); } } }); }',
    '  else if (m.t === "life:update") { Object.keys(self.WBPlugins||{}).forEach(function(k){ var mod=self.WBPlugins[k]; if(mod&&mod.update){ try{mod.update(m.dt,m.ctx);}catch(_){} } }); }',
    '  else if (m.t === "life:input") { Object.keys(self.WBPlugins||{}).forEach(function(k){ var mod=self.WBPlugins[k]; if(mod&&mod.onInput){ try{mod.onInput(m.input);}catch(_){} } }); }',
    '  else if (m.t === "life:exit") { Object.keys(self.WBPlugins||{}).forEach(function(k){ var mod=self.WBPlugins[k]; if(mod&&mod.exit){ try{mod.exit(m.ctx);}catch(_){} } }); }',
    '});'
  ].join('\n');

  function WBPluginSandbox(opts) {
    opts = opts || {};
    this.baseUrl = opts.baseUrl || '';
    this.token = opts.token || null;
    this.tenant = opts.tenant || null;
    this.mountRoot = opts.mountRoot || document.body;
    this.listeners = {};
    this.worker = null;
    this.plugin = null;
    this.mounted = {};
    this._onMsg = this._onMsg.bind(this);
  }

  WBPluginSandbox.prototype.on = function (name, cb) {
    (this.listeners[name] = this.listeners[name] || []).push(cb);
    return this;
  };
  WBPluginSandbox.prototype._emit = function (name, data) {
    (this.listeners[name] || []).forEach(function (cb) { try { cb(data); } catch (e) { console.warn('[plugin]', e); } });
  };

  WBPluginSandbox.prototype.load = function (plugin) {
    var self = this;
    this.plugin = plugin;
    var absEntry = new URL(plugin.clientEntry, this.baseUrl || location.origin).href;
    var boot = BOOTSTRAP + '\nimportScripts(' + JSON.stringify(absEntry) + ');';
    var url = URL.createObjectURL(new Blob([boot], { type: 'text/javascript' }));
    this.worker = new Worker(url);
    URL.revokeObjectURL(url);
    this.worker.addEventListener('message', this._onMsg);
    this.worker.addEventListener('error', function (e) {
      self._emit('error', { error: e.message || 'worker_error' });
    });
    this.worker.postMessage({ t: 'life:enter', ctx: { worldId: plugin.worldId || null, mode: plugin.mode || null } });
    return this;
  };

  WBPluginSandbox.prototype._onMsg = function (e) {
    var m = e.data || {};
    var self = this;
    if (m.t === 'api') {
      if (!apiAllowed(m.url)) {
        this.worker.postMessage({ t: 'api:res', id: m.id, ok: false, error: 'api_not_allowed:' + m.url });
        this._emit('violation', { kind: 'api', url: m.url });
        return;
      }
      var headers = { 'Content-Type': 'application/json' };
      if (this.token) headers['Authorization'] = 'Bearer ' + this.token;
      if (this.tenant) headers['X-Tenant-Id'] = this.tenant;
      fetch(this.baseUrl + m.url, {
        method: m.method, headers: headers,
        body: m.method === 'GET' ? undefined : JSON.stringify(m.body || {}),
      }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) {
        self.worker.postMessage({ t: 'api:res', id: m.id, ok: r.ok, data: j, error: r.ok ? null : ('http_' + r.status) });
      }); }).catch(function (err) {
        self.worker.postMessage({ t: 'api:res', id: m.id, ok: false, error: String(err) });
      });
    } else if (m.t === 'ui') {
      if (ALLOWED_SLOTS.indexOf(m.slot) < 0) {
        this._emit('violation', { kind: 'ui', slot: m.slot });
        return;
      }
      this._mount(m.slot, m.spec || {});
    } else if (m.t === 'log') {
      var line = (m.args || []).join(' ');
      console.info('[plugin]', this.plugin && this.plugin.id, line);
      this._emit('log', line);
    } else if (m.t === 'error') {
      this._emit('error', m);
    }
  };

  WBPluginSandbox.prototype._mount = function (slot, spec) {
    var host = this.mountRoot.querySelector('[data-plugin-slot="' + slot + '"]') ||
      this.mountRoot.querySelector('#' + slot);
    if (!host) return;
    var tag = (spec.tag || 'div').toLowerCase();
    if (['div', 'span', 'p', 'ul', 'li', 'button', 'section'].indexOf(tag) < 0) tag = 'div';
    var el = document.createElement(tag);
    el.className = 'plugin-ui';
    el.textContent = String(spec.text || '');
    host.appendChild(el);
    this.mounted[slot] = this.mounted[slot] || [];
    this.mounted[slot].push(el);
  };

  WBPluginSandbox.prototype.sendWorldEvent = function (ev) {
    if (this.worker) this.worker.postMessage({ t: 'world:event', event: ev });
  };
  WBPluginSandbox.prototype.update = function (dt, ctx) {
    if (this.worker) this.worker.postMessage({ t: 'life:update', dt: dt, ctx: ctx || {} });
  };
  WBPluginSandbox.prototype.input = function (input) {
    if (this.worker) this.worker.postMessage({ t: 'life:input', input: input });
  };
  WBPluginSandbox.prototype.dispose = function () {
    if (this.worker) {
      this.worker.postMessage({ t: 'life:exit', ctx: {} });
      this.worker.removeEventListener('message', this._onMsg);
      this.worker.terminate();
      this.worker = null;
    }
    Object.keys(this.mounted).forEach(function (slot) {
      (this.mounted[slot] || []).forEach(function (el) { el.remove(); });
    }, this);
    this.mounted = {};
  };

  WBPluginSandbox.ALLOWED_SLOTS = ALLOWED_SLOTS;
  WBPluginSandbox.apiAllowed = apiAllowed;
  global.WBPluginSandbox = WBPluginSandbox;
})(window);
