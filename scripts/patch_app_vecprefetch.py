# -*- coding: utf-8 -*-
"""「缓存到本地」在矢量模式下改预取 .pbf 图块。

原来这条按钮只对栅格瓦片有意义；矢量底图上线后按钮仍发 kind=raster，
用户以为存了其实存的是另一套，断网照样白。
"""
import io
import sys

P = r"C:\Users\Administrator\AppData\Local\VastHub\web-update\app.js"
s = io.open(P, encoding="utf-8").read()

if 'kind: "vector"' in s or 'kind:"vector"' in s:
    print("already patched")
    sys.exit(0)

OLD = '''    const q = new URLSearchParams({
      lon0: bbox[0].toFixed(3), lat0: bbox[1].toFixed(3),
      lon1: bbox[2].toFixed(3), lat1: bbox[3].toFixed(3),
      z0: "3", z1: String(z1), src: (o.nsrc || "auto"),
    });'''
NEW = '''    // 矢量底图存的是 .pbf（服务端 /native/vtile 落盘到 D:\\VastHub-tiles\\_vector），
    // 和栅格那套 png 缓存不是一回事，所以这里要把 kind 带上。
    const isVec = (o.base || "vector") === "vector";
    if (isVec && z1 > 13) z1 = 13;
    const q = new URLSearchParams({
      lon0: bbox[0].toFixed(3), lat0: bbox[1].toFixed(3),
      lon1: bbox[2].toFixed(3), lat1: bbox[3].toFixed(3),
      z0: "3", z1: String(z1), src: (o.nsrc || "auto"),
      kind: isVec ? "vector" : "raster",
    });'''
if OLD not in s:
    print("q anchor missing")
    sys.exit(1)
s = s.replace(OLD, NEW, 1)

OLD2 = '''      amToast(`开始缓存到本地（${bbox[0].toFixed(1)}–${bbox[2].toFixed(1)}°E，到第 ${z1} 级，共 ${Number(j.count || 0).toLocaleString("zh-CN")} 张）`);'''
NEW2 = '''      amToast(isVec
        ? `开始缓存矢量图块（${bbox[0].toFixed(1)}–${bbox[2].toFixed(1)}°E，到第 ${z1} 级）`
        : `开始缓存到本地（${bbox[0].toFixed(1)}–${bbox[2].toFixed(1)}°E，到第 ${z1} 级，共 ${Number(j.count || 0).toLocaleString("zh-CN")} 张）`);'''
if OLD2 not in s:
    print("toast anchor missing")
    sys.exit(1)
s = s.replace(OLD2, NEW2, 1)

# 设置面板里「底图模式」的说明补一句实话
OLD3 = '''<div class="am-set-hint">矢量模式由引擎自己排版注记'''
NEW3 = '''<div class="am-set-hint">矢量模式同样会落盘：图块经本机 /native/vtile 缓存到 D:\\VastHub-tiles\\_vector，断网也能看（注记字体仍走远端）。矢量模式由引擎自己排版注记'''
if OLD3 in s:
    s = s.replace(OLD3, NEW3, 1)
else:
    print("hint anchor missing (skipped)")

# 统计行：把矢量缓存张数一起报
OLD4 = '''          <div class="am-set-row"><span id="am-nc-stat">统计中…</span><button class="am-tool" id="am-nc-clear">清空本地缓存</button></div>'''
NEW4 = '''          <div class="am-set-row"><span id="am-nc-stat">统计中…</span><span id="am-nc-vstat" class="am-set-hint" style="margin-left:8px"></span><button class="am-tool" id="am-nc-clear">清空本地缓存</button></div>'''
if OLD4 in s:
    s = s.replace(OLD4, NEW4, 1)

# 填充函数：顺带读 /native/vstat
OLD5 = '''  async function amNcClear() {'''
NEW5 = '''  // 矢量缓存单列一行：栅格统计里看不到 .pbf，用户会以为"点了没存"
  async function amNcVecStatFill() {
    const el = $("#am-nc-vstat");
    if (!el) return;
    try {
      const j = await (await fetch(AM_NATIVE + "/native/vstat", { cache: "no-store" })).json();
      el.textContent = j && j.ok
        ? `矢量图块 ${Number(j.tiles || 0).toLocaleString("zh-CN")} 张 · ${amFmtBytes(j.bytes || 0)}`
        : "";
    } catch (e) { el.textContent = ""; }
  }

  async function amNcClear() {'''
if OLD5 in s:
    s = s.replace(OLD5, NEW5, 1)

OLD6 = '''    amNcStatFill();
    try { amNativeStatFill(); } catch (e) {}'''
NEW6 = '''    amNcStatFill();
    try { amNcVecStatFill(); } catch (e) {}
    try { amNativeStatFill(); } catch (e) {}'''
if OLD6 in s:
    s = s.replace(OLD6, NEW6, 1)

io.open(P, "w", encoding="utf-8").write(s)
print("patched app.js for vector prefetch")
