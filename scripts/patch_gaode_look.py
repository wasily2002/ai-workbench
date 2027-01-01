# -*- coding: utf-8 -*-
"""高德观感改造：字号按级别放大、加 POI 分类图标层、关掉世界副本重复注记。

原因（实测）：openfreemap 的 dark / positron 样式里
  - 大部分注记是固定 10px（place_* / highway_name_*），z16 看着就是蚂蚁字；
  - 干脆没有 poi 图层（poiLayers=0），所以街上一个图标都没有，跟高德差得远；
  - 没关 renderWorldCopies，低 zoom 每个国家名并排出现两遍。
"""
import io
import sys

P = r"C:\Users\Administrator\AppData\Local\VastHub\web-update\map-engine.js"
s = io.open(P, encoding="utf-8").read()

if "AM_TEXT_SIZE" in s:
    print("already patched")
    sys.exit(0)

HELPER = r'''
  // ================= 高德观感：注记字号 / POI 图标 =================
  // 原样式几乎全是固定 10px，z16 上完全是蚂蚁字；这里按 zoom 分级放大，
  // 并且只改 symbol 的 text-size / icon-size，不碰几何，避免又踩到样式 diff 的坑。
  const AM_TEXT_SIZE = [
    [/^place_country_major/, [[0, 11], [2, 13], [4, 15], [6, 17]]],
    [/^place_country/, [[0, 10], [2, 12], [4, 14], [6, 16]]],
    [/^place_state/, [[0, 10], [3, 12], [5, 13.5], [8, 15.5], [11, 16.5]]],
    [/^place_city_large/, [[0, 11], [4, 13], [7, 15.5], [10, 17.5], [14, 19]]],
    [/^place_city/, [[5, 11], [8, 13], [10, 14.5], [13, 16.5], [16, 18]]],
    [/^place_town/, [[7, 10.5], [10, 12.5], [13, 14.5], [16, 16]]],
    [/^place_village/, [[9, 10], [12, 12], [15, 13.5], [18, 15]]],
    [/^place_suburb/, [[8, 10], [11, 12], [14, 13.5], [17, 15]]],
    [/^place_other/, [[2, 10], [6, 11.5], [10, 13], [14, 14.5]]],
    [/^highway_name_motorway/, [[6, 11], [10, 12.5], [14, 13.5], [17, 14.5]]],
    [/^highway_name/, [[6, 10.5], [10, 12], [14, 13], [17, 14]]],
    [/^water_name/, [[0, 10], [6, 11.5], [10, 13], [14, 14.5]]],
    [/^poi|^airport|^railway|^transit/, [[10, 11], [14, 12.5], [17, 13.5]]]
  ];
  const AM_ZSTOP = (pairs) => {
    const e = ["interpolate", ["linear"], ["zoom"]];
    pairs.forEach(function (p) { e.push(p[0], p[1]); });
    return e;
  };
  function amSymbol(l, t) {
    const id = String(l.id || "");
    l.layout = l.layout || {};
    if (l.layout["text-field"] !== undefined) {
      l.layout["text-size"] = AM_ZSTOP([/^place_country/.test(id) && /major/.test(id) ? [[0, 11], [2, 13], [4, 15], [6, 17]] : (AM_TEXT_SIZE.find(function (r) { return r[0].test(id); }) || [null, [[10, 12]]])[1]]);
      l.layout["text-letter-spacing"] = 0.02;
      if (l.paint) {
        if (t !== "dark" && !l.paint["text-halo-color"]) l.paint["text-halo-color"] = "rgba(255,255,255,0.9)";
        l.paint["text-halo-width"] = Math.max(1.2, Number(l.paint["text-halo-width"] || 0));
      }
    }
    if (l.layout["icon-image"] !== undefined) {
      l.layout["icon-size"] = AM_ZSTOP([[10, 0.4], [14, 0.48], [17, 0.56]]);
    }
  }

  // POI 分类图标：高德是彩色小图标 + 名称，这里用「彩色圆角块 + 白色单字」画，
  // 40px 位图 + icon-size≈0.45 合出来约 18px，既有辨识度又不糊。
  const AM_POI_CAT = [
    ["food_and_drink", "餐", "#E8642C"], ["restaurant", "餐", "#E8642C"],
    ["shopping", "购", "#C7492F"], ["shop", "购", "#C7492F"],
    ["medical", "医", "#D0453F"], ["hospital", "医", "#D0453F"], ["pharmacy", "医", "#D0453F"],
    ["education", "学", "#3C7FD0"], ["school", "学", "#3C7FD0"], ["college", "学", "#3C7FD0"],
    ["railway", "车", "#2f6f8f"], ["bus", "车", "#2f6f8f"], ["transportation", "车", "#2f6f8f"],
    ["airport", "机", "#2f6f8f"], ["airfield", "机", "#2f6f8f"],
    ["lodging", "宿", "#8E5BB5"], ["hotel", "宿", "#8E5BB5"],
    ["park", "园", "#2E8B57"], ["garden", "园", "#2E8B57"],
    ["bank", "银", "#A07A2C"], ["atm", "银", "#A07A2C"], ["finance", "银", "#A07A2C"],
    ["parking", "停", "#4A6C8C"],
    ["attraction", "景", "#B4693A"], ["tourism", "景", "#B4693A"], ["museum", "景", "#B4693A"]
  ];
  const AM_POI_ICON_IDS = {};
  AM_POI_CAT.forEach(function (c) { AM_POI_ICON_IDS[c[0]] = "am-poi-" + c[0]; });
  function amPoiDraw(char, color) {
    const S = 40, cv = document.createElement("canvas");
    cv.width = S; cv.height = S;
    const g = cv.getContext("2d");
    const r = 10;
    g.fillStyle = color;
    g.beginPath();
    g.moveTo(r, 2); g.lineTo(S - r, 2); g.quadraticCurveTo(S - 2, 2, S - 2, r);
    g.lineTo(S - 2, S - r); g.quadraticCurveTo(S - 2, S - 2, S - r, S - 2);
    g.lineTo(r, S - 2); g.quadraticCurveTo(2, S - 2, 2, S - r);
    g.lineTo(2, r); g.quadraticCurveTo(2, 2, r, 2);
    g.closePath(); g.fill();
    if (char) {
      g.fillStyle = "#FFFFFF";
      g.font = "600 24px 'Noto Sans SC','Microsoft YaHei',sans-serif";
      g.textAlign = "center"; g.textBaseline = "middle";
      g.fillText(char, S / 2, S / 2 + 1);
    } else {
      g.fillStyle = "#FFFFFF";
      g.beginPath(); g.arc(S / 2, S / 2, 6, 0, Math.PI * 2); g.fill();
    }
    return { width: S, height: S, data: g.getImageData(0, 0, S, S).data };
  }
  function amPoiMissing(map, id) {
    if (!/^am-poi-/.test(id)) return;
    if (id === "am-poi-dot") { map.addImage(id, amPoiDraw("", "#5B6B7C")); return; }
    const k = id.slice(7);
    const c = AM_POI_CAT.filter(function (x) { return x[0] === k; })[0];
    map.addImage(id, amPoiDraw(c ? c[1] : "", c ? c[2] : "#5B6B7C"));
  }
  function amPoiMatch() {
    const e = ["match", ["get", "class"]];
    const seen = {};
    AM_POI_CAT.forEach(function (c) {
      if (seen[c[0]]) return;
      seen[c[0]] = 1;
      e.push(c[0], AM_POI_ICON_IDS[c[0]]);
    });
    e.push("am-poi-dot");
    return e;
  }
  // 原样式根本没有 poi 图层（poiLayers=0），街上一个图标都没有。
  // 这里补一层：分类图标 + 中文名，z14 起出现，跟高德一个节奏。
  function amAddPoi(st, t) {
    try {
      if (!st || !st.layers) return;
      if (st.layers.some(function (l) { return l.id === "am-poi"; })) return;
      const srcKey = Object.keys(st.sources || {}).filter(function (k) { return st.sources[k].type === "vector"; })[0];
      if (!srcKey) return;
      st.layers.push({
        id: "am-poi",
        type: "symbol",
        source: srcKey,
        "source-layer": "poi",
        minzoom: 13.5,
        layout: {
          "icon-image": amPoiMatch(),
          "icon-size": AM_ZSTOP([[13.5, 0.4], [16, 0.48], [18, 0.56]]),
          "icon-allow-overlap": false,
          "icon-padding": 2,
          "text-field": ["coalesce", ["get", "name:zh"], ["get", "name"]],
          "text-font": ["Noto Sans Regular"],
          "text-size": AM_ZSTOP([[13.5, 10.5], [16, 12], [18, 13]]),
          "text-anchor": "left",
          "text-offset": [0.6, 0],
          "text-max-width": 7,
          "text-optional": true,
          "text-padding": 4
        },
        paint: {
          "text-color": t === "dark" ? "#B9C6D4" : "#4E5A66",
          "text-halo-color": t === "dark" ? "#0A0C10" : "rgba(255,255,255,0.92)",
          "text-halo-width": 1.4
        }
      });
    } catch (e) {}
  }
'''

anchor = "  function ofmPatch(st, t) {"
if anchor not in s:
    print("ofmPatch anchor missing")
    sys.exit(1)
s = s.replace(anchor, HELPER + "\n" + anchor, 1)

# 1) 在 layer 循环里挂上 amSymbol
old_loop = '''        if (t === "dark") ofmDarkPaint(l);
      });'''
new_loop = '''        if (l.type === "symbol") amSymbol(l, t);
        if (t === "dark") ofmDarkPaint(l);
      });
      amAddPoi(st, t);'''
if old_loop not in s:
    print("loop anchor missing")
    sys.exit(1)
s = s.replace(old_loop, new_loop, 1)

# 2) 关掉世界副本：低 zoom 每个国家名会并排出现两遍（截图里「中国/中国」）
old_opt = "          dragRotate: true,"
new_opt = "          dragRotate: true,\n          renderWorldCopies: false,"
if old_opt in s and "renderWorldCopies" not in s:
    s = s.replace(old_opt, new_opt, 1)

# 3) 样式加载后注册 POI 图标（styleimagemissing 在两种主题 / 重建后都会触发）
old_load = '    map.on("moveend", function () { saveView(); vecWarm(); });'
new_load = '''    map.on("styleimagemissing", function (e) { try { amPoiMissing(map, e.id); } catch (err) {} });
    map.on("moveend", function () { saveView(); vecWarm(); });'''
if old_load in s:
    s = s.replace(old_load, new_load, 1)
else:
    print("warn: moveend anchor missing (icons bind skipped)")

io.open(P, "w", encoding="utf-8").write(s)
print("patched gaode-look (text size + poi icons + world copies)")
