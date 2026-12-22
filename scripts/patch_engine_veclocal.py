# -*- coding: utf-8 -*-
"""矢量底图也走本机缓存：把 source 指到 127.0.0.1:8793/native/vtile。

背景：矢量模式默认直连 OpenFreeMap，断网就白，西部高原更是一片空。
native 服务已能把 .pbf 落盘（v1.6.3），这里只要把样式里的矢量源换成本机地址，
命中磁盘就直出，没命中就服务端回源并落盘，于是「缓存到本地」在矢量模式下也成立。

探活失败（服务没起）自动退回远端，不会把地图弄白。
"""
import io
import sys

P = r"C:\Users\Administrator\AppData\Local\VastHub\web-update\map-engine.js"
src = io.open(P, encoding="utf-8").read()

if "VEC_LOCAL_KEY" in src:
    print("already patched")
    sys.exit(0)

ANCHOR = "  function ofmPatch(st, t) {"
if ANCHOR not in src:
    print("anchor missing")
    sys.exit(1)

HELPERS = '''  // ---------- 矢量图块本机缓存 ----------
  // 同一个样式，源地址换成 127.0.0.1:8793/native/vtile：命中磁盘直出，没命中服务端回源并落盘。
  // 探活一次（10 分钟），失败就老老实实走远端 —— 服务没起时不能把地图弄白。
  const VEC_LOCAL_KEY = "vast_veclocal_v1";
  const vecBase = () => (window.AM_NATIVE || "http://127.0.0.1:8793");
  const vecTileUrl = () => vecBase() + "/native/vtile?z={z}&x={x}&y={y}";
  let vecLocal = (function () {
    try {
      const v = JSON.parse(localStorage.getItem(VEC_LOCAL_KEY) || "null");
      return !!(v && v.ok && Date.now() - v.at < 600000);
    } catch (e) { return false; }
  })();
  function vecLocalProbe() {
    let p = null;
    try { p = fetch(vecBase() + "/native/vstat", { cache: "no-store" }); } catch (e) { p = null; }
    if (!p) { vecLocal = false; return; }
    p.then(function (r) { return r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status)); })
      .then(function (j) {
        const ok = !!(j && j.ok);
        const changed = ok !== vecLocal;
        vecLocal = ok;
        try { localStorage.setItem(VEC_LOCAL_KEY, JSON.stringify({ ok: ok, at: Date.now() })); } catch (e) {}
        if (changed && ofmMode() && map) { vectorApplied = false; ofmApply(theme); }
      })
      .catch(function () { vecLocal = false; });
  }
  const vectorLocal = () => !!(vecLocal && ofmMode());

'''

src = src.replace(ANCHOR, HELPERS + ANCHOR, 1)

OLD = '''  function ofmPatch(st, t) {
    try {
      (st.layers || []).forEach(function (l) {'''
NEW = '''  function ofmPatch(st, t) {
    try {
      // 矢量源换本机：注意必须删掉 tilejson 的 url 字段，否则 tiles 会被忽略
      if (vecLocal && st && st.sources) {
        Object.keys(st.sources).forEach(function (k) {
          const s = st.sources[k];
          if (!s || s.type !== "vector") return;
          s.tiles = [vecTileUrl()];
          delete s.url;
          s.scheme = s.scheme || "xyz";
          if (s.minzoom === undefined) s.minzoom = 0;
          if (s.maxzoom === undefined) s.maxzoom = 14;
        });
      }
    } catch (e) {}
    try {
      (st.layers || []).forEach(function (l) {'''
if OLD not in src:
    print("patch body anchor missing")
    sys.exit(1)
src = src.replace(OLD, NEW, 1)

# 探活挂在 mount 之后：afterBuild 里已有 map.on(...)，插在其前
AB = '''    function afterBuild() {'''
if AB in src:
    src = src.replace(AB, AB + "\n    vecLocalProbe();", 1)
else:
    print("afterBuild anchor missing")
    sys.exit(1)

# 导出：diag 里带上向量缓存状态
if "vecLocal: vectorLocal()" not in src:
    OLD_DIAG = "  function diag() {"
    if OLD_DIAG in src:
        src = src.replace(OLD_DIAG, OLD_DIAG + "\n    // 矢量底图此刻走的是本机缓存还是远端", 1)

io.open(P, "w", encoding="utf-8").write(src)
print("patched engine vec-local")
