"""v1.6.3：给矢量图块（MapLibre .pbf）加本地代理与磁盘缓存。

矢量底图默认直连 OpenFreeMap，断网就白。这里在同一套 URL 模板里把域名换成本机服务：
命中磁盘直出，没有就回源并落盘，于是「缓存到本地」在矢量模式下也成立，
西部高原也能按范围预取（z 上限提到 13，原来栅格那条卡在 11）。
"""
import io
import os
import re
import sys

P = r"C:\Users\Administrator\AppData\Local\VastHub\native\topo_native.py"
src = io.open(P, encoding="utf-8").read()

if "_fetch_vtile" in src:
    print("already patched")
    sys.exit(0)

src = src.replace('VERSION = "1.6.2"', 'VERSION = "1.6.3"', 1)

BLOCK = '''
# ---------- 矢量图块（MapLibre 的 .pbf）本地代理与缓存 ----------
VEC_DIR = os.path.join(DATA_DIR, "_vector")
VEC_TILEJSON = "https://tiles.openfreemap.org/planet"
_VEC_FALLBACK = "https://tiles.openfreemap.org/planet/20261220_080001_pt/{z}/{x}/{y}.pbf"
_vec_lock = threading.Lock()
_vec_state = {"tmpl": "", "at": 0.0, "count": 0, "bytes": 0, "at_stat": 0.0}


def _vec_tmpl() -> str:
    """从 tilejson 取 pbf 模板，缓存一小时；取不到就用已知的日期版本兜底。"""
    now = time.time()
    with _vec_lock:
        if _vec_state["tmpl"] and now - _vec_state["at"] < 3600:
            return _vec_state["tmpl"]
    tmpl = ""
    try:
        req = urllib.request.Request(VEC_TILEJSON, headers={"User-Agent": UA_GEN})
        with urllib.request.urlopen(req, timeout=8) as r:
            j = json.loads(r.read().decode("utf-8", "replace"))
        tiles = j.get("tiles") or []
        if tiles:
            tmpl = str(tiles[0])
    except Exception:
        tmpl = ""
    if not tmpl:
        tmpl = _VEC_FALLBACK
    with _vec_lock:
        _vec_state["tmpl"] = tmpl
        _vec_state["at"] = now
    return tmpl


def _vtile_path(z: int, x: int, y: int) -> str:
    return os.path.join(VEC_DIR, str(z), str(x), "%d.pbf" % y)


def _vtile_stat(ttl: int = 60) -> dict:
    now = time.time()
    with _vec_lock:
        if now - _vec_state["at_stat"] < ttl:
            return {"count": _vec_state["count"], "bytes": _vec_state["bytes"]}
    n = total = 0
    for root, _dirs, files in os.walk(VEC_DIR):
        for f in files:
            if not f.endswith(".pbf"):
                continue
            n += 1
            try:
                total += os.path.getsize(os.path.join(root, f))
            except Exception:
                pass
    with _vec_lock:
        _vec_state["count"] = n
        _vec_state["bytes"] = total
        _vec_state["at_stat"] = now
    return {"count": n, "bytes": total}


def _fetch_vtile(z: int, x: int, y: int):
    url = (_vec_tmpl().replace("{z}", str(z))
           .replace("{x}", str(x)).replace("{y}", str(y)))
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA_GEN, "Referer": "https://www.szzysd.com/"})
        with urllib.request.urlopen(req, timeout=10) as r:
            buf = r.read()
        if not buf:
            return None
        fp = _vtile_path(z, x, y)
        try:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            tmp = fp + ".tmp"
            with open(tmp, "wb") as f:
                f.write(buf)
            os.replace(tmp, fp)
            with _vec_lock:
                _vec_state["at_stat"] = 0
        except Exception:
            pass
        return buf
    except Exception:
        return None


def _vec_prefetch_run(bbox, z0: int, z1: int):
    lon0, lat0, lon1, lat1 = bbox
    total = done = 0
    try:
        import math as _m
        def _ty(lat, z):
            lat = max(-85.0, min(85.0, lat))
            s = _m.sin(_m.radians(lat))
            return int((0.5 - _m.log((1 + s) / (1 - s)) / (4 * _m.pi)) * (1 << z))
        for z in range(z0, z1 + 1):
            n = 1 << z
            x0 = int((lon0 + 180.0) / 360.0 * n)
            x1 = int((lon1 + 180.0) / 360.0 * n)
            y0, y1 = _ty(lat1, z), _ty(lat0, z)
            x0, x1 = max(0, min(n - 1, x0)), max(0, min(n - 1, x1))
            y0, y1 = max(0, min(n - 1, y0)), max(0, min(n - 1, y1))
            coords = [(z, cx, cy) for cx in range(x0, x1 + 1) for cy in range(y0, y1 + 1)]
            total += len(coords)
            with _pre_lock:
                _pre["total"] = total
            for c in coords:
                with _pre_lock:
                    if _pre.get("cancel"):
                        _pre["running"] = False
                        _pre["msg"] = "已取消"
                        return
                if not os.path.exists(_vtile_path(*c)):
                    _fetch_vtile(*c)
                    done += 1
                with _pre_lock:
                    _pre["done"] = done
        with _pre_lock:
            _pre["running"] = False
            _pre["msg"] = "矢量图块预取完成 · 新存 %d 张" % done
    except Exception as e:
        with _pre_lock:
            _pre["running"] = False
            _pre["msg"] = "矢量预取出错：%s" % str(e)[:80]
        return


'''

anchor = "def _fetch_tile_to_disk"
if anchor not in src:
    print("anchor missing")
    sys.exit(1)
src = src.replace(anchor, BLOCK.lstrip("\n") + anchor, 1)

# ---- 路由：/native/vtile、/native/vstat ----
ROUTES = '''
            # 矢量图块本地代理：MapLibre 的 source 直接指这里，命中磁盘就不出网
            if u.path == "/native/vtile":
                try:
                    z = int(q.get("z", "0")); x = int(q.get("x", "0")); y = int(q.get("y", "0"))
                except Exception:
                    z = -1
                n = 1 << max(0, z)
                if z < 0 or z > 16 or x < 0 or x >= n or y < 0 or y >= n:
                    self.send_response(400)
                    self._cors()
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                fp = _vtile_path(z, x, y)
                buf = None
                if os.path.exists(fp):
                    try:
                        with open(fp, "rb") as f:
                            buf = f.read()
                    except Exception:
                        buf = None
                if not buf:
                    buf = _fetch_vtile(z, x, y)
                if not buf:
                    self.send_response(404)
                    self._cors()
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    self._code = 404
                    return
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "application/x-protobuf")
                self.send_header("Content-Encoding", "identity")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Content-Length", str(len(buf)))
                self.end_headers()
                self.wfile.write(buf)
                self._code, self._nbytes = 200, len(buf)
                return

            if u.path == "/native/vstat":
                st = _vtile_stat()
                body = json.dumps({"ok": True, "tiles": st["count"], "bytes": st["bytes"],
                                   "dir": VEC_DIR, "tmpl": _vec_tmpl()},
                                  ensure_ascii=False).encode()
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                self._code, self._nbytes = 200, len(body)
                return

'''

r_anchor = '            # 视野预热：前端在地图停稳后调一次'
if r_anchor not in src:
    print("route anchor missing")
    sys.exit(1)
src = src.replace(r_anchor, ROUTES + r_anchor, 1)

# ---- prefetch 支持 kind=vector ----
old_pref = '''                z0 = max(1, min(11, int(q.get("z0", 4))))'''
if old_pref in src:
    src = src.replace(old_pref, '''                z0 = max(1, min(13, int(q.get("z0", 4))))''', 1)
old_pref2 = '''                z1 = max(z0, min(11, int(q.get("z1", 8))))'''
if old_pref2 in src:
    src = src.replace(old_pref2, '''                z1 = max(z0, min(13, int(q.get("z1", 8))))''', 1)

old_start = '''                src = resolve_src(q.get("src", DEFAULT_SRC))
                r = _prefetch_start(src, (lon0, lat0, lon1, lat1), z0, z1)'''
new_start = '''                kind = (q.get("kind") or "raster").strip().lower()
                if kind == "vector":
                    with _pre_lock:
                        if _pre.get("running"):
                            r = {"ok": False, "msg": "已有预取任务在跑"}
                        else:
                            _pre.update({"running": True, "done": 0, "total": 0, "cancel": False,
                                         "msg": "矢量预取中", "t0": time.time(), "kind": "vector"})
                            r = {"ok": True, "started": True, "kind": "vector"}
                    if r.get("ok"):
                        threading.Thread(target=_vec_prefetch_run,
                                         args=((lon0, lat0, lon1, lat1), z0, z1),
                                         daemon=True).start()
                else:
                    src = resolve_src(q.get("src", DEFAULT_SRC))
                    r = _prefetch_start(src, (lon0, lat0, lon1, lat1), z0, z1)'''
if old_start in src:
    src = src.replace(old_start, new_start, 1)
else:
    print("prefetch body anchor missing")
    sys.exit(1)

# ---- health 里带上矢量缓存 ----
old_h = '''                    "default_src": DEFAULT_SRC, "auto_order": AUTO_ORDER,'''
new_h = '''                    "default_src": DEFAULT_SRC, "auto_order": AUTO_ORDER,
                    "vector": _vtile_stat(),'''
if old_h in src:
    src = src.replace(old_h, new_h, 1)

io.open(P, "w", encoding="utf-8").write(src)
print("patched v1.6.3")
