# -*- coding: utf-8 -*-
"""矢量底图策略修正：在线直连 CDN，本机只做后台攒缓存；断网/显式开关才切本机。

实测本机代理首次取一张 z12 要 1.4–25s，浏览器等不起 → 大片空白。
所以 vecLocal 的判定改成「用户要离线」且「服务活着」，并用 vwarm 在后台把当前视野存下来。
"""
import io
import sys

P = r"C:\Users\Administrator\AppData\Local\VastHub\web-update\map-engine.js"
s = io.open(P, encoding="utf-8").read()

START = "  // ---------- 矢量图块本机缓存 ----------"
END = "  function ofmPatch(st, t) {"
i, j = s.find(START), s.find(END)
if i < 0 or j < 0 or j < i:
    print("block anchors missing")
    sys.exit(1)

BLOCK = '''  // ---------- 矢量图块本机缓存 ----------
  // 策略（实测得出）：在线时浏览器直连 OpenFreeMap，本机只在后台悄悄攒 .pbf；
  // 只有「断网」或用户显式打开「优先本机缓存」时才把源换到 127.0.0.1:8793/native/vtile。
  // 原因：本机代理首次回源一张 z12 要 1.4–25s，直接拿它当主源，视口里几十张一起等就是一片黑。
  const VEC_LOCAL_KEY = "vast_vecoffline";
  const vecBase = () => (window.AM_NATIVE || "http://127.0.0.1:8793");
  const vecTileUrl = () => vecBase() + "/native/vtile?z={z}&x={x}&y={y}";
  let vecSvcOk = false;
  let vecLocal = false;
  const vecWantLocal = () => {
    try { if (localStorage.getItem(VEC_LOCAL_KEY) === "1") return true; } catch (e) {}
    return (typeof navigator !== "undefined") && navigator.onLine === false;
  };
  function vecSync(local) {
    if (local === vecLocal) return false;
    vecLocal = local;
    if (ofmMode() && map) { vectorApplied = false; ofmApply(theme); }
    try { if (cb && cb.tileTag) cb.tileTag(); } catch (e) {}
    return true;
  }
  function vecLocalProbe() {
    let p = null;
    try { p = fetch(vecBase() + "/native/vstat", { cache: "no-store" }); } catch (e) { p = null; }
    if (!p) { vecSvcOk = false; return; }
    p.then(function (r) { return r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status)); })
      .then(function (j) {
        vecSvcOk = !!(j && j.ok);
        vecSync(vecSvcOk && vecWantLocal());
      })
      .catch(function () { vecSvcOk = false; });
  }
  // 后台攒缓存：地图停稳后把当前视野（z 与 z+1）在服务端存下来，离线时才有图可看
  let vecWarmT = 0, vecWarmAt = 0;
  function vecWarm() {
    if (!map || !vecSvcOk) return;
    if (Date.now() - vecWarmAt < 4000) return;
    vecWarmAt = Date.now();
    try {
      const z = Math.round(map.getZoom());
      const c = map.getCenter();
      const n = 1 << z;
      const x = Math.floor((c.lng + 180) / 360 * n);
      const s2 = Math.sin(c.lat * Math.PI / 180);
      const y = Math.floor((0.5 - Math.log((1 + s2) / (1 - s2)) / (4 * Math.PI)) * n);
      fetch(vecBase() + "/native/vwarm?z=" + z + "&x=" + x + "&y=" + y + "&r=1", { cache: "no-store" }).catch(function () {});
    } catch (e) {}
  }
  const vectorLocal = () => !!(vecLocal && ofmMode());

'''
s = s[:i] + BLOCK + s[j:]

# 在线/离线切换时重新判定
anchor = "    vecLocalProbe();"
if anchor in s:
    s = s.replace(anchor, '''    vecLocalProbe();
    if (!mount._netBound) {
      mount._netBound = true;
      try {
        window.addEventListener("online", function () { vecLocalProbe(); });
        window.addEventListener("offline", function () { vecLocalProbe(); });
      } catch (e) {}
    }''', 1)

# moveend 时预热（saveView 那个监听后面补一个）
old_me = '    map.on("moveend", saveView);'
if old_me in s:
    s = s.replace(old_me, '    map.on("moveend", function () { saveView(); vecWarm(); });\n    map.on("load", function () { setTimeout(vecWarm, 2500); });', 1)

io.open(P, "w", encoding="utf-8").write(s)
print("patched engine vector-cache policy")
