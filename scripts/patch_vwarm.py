# -*- coding: utf-8 -*-
"""v1.6.4：矢量图块预热 /native/vwarm + 更长的回源超时。

实测：本机代理首次取 z12 一张要 1.4–25s，浏览器等不起，于是地图大片空。
结论是「在线时浏览器直连 CDN，本机只在后台攒缓存；断网才切本机」，
所以这里加一个预热接口，地图停稳就悄悄把当前视野的 pbf 存下来。
"""
import io
import sys

P = r"C:\Users\Administrator\AppData\Local\VastHub\native\topo_native.py"
src = io.open(P, encoding="utf-8").read()

src = src.replace('VERSION = "1.6.3"', 'VERSION = "1.6.4"', 1)

if "_vwarm_seen" not in src:
    OLD = "def _vec_prefetch_run(bbox, z0: int, z1: int):"
    NEW = '''_vwarm_lock = threading.Lock()
_vwarm_seen = {}


def _vwarm_run(coords):
    try:
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda c: None if os.path.exists(_vtile_path(*c)) else _fetch_vtile(*c), coords))
    except Exception:
        pass


def _vec_prefetch_run(bbox, z0: int, z1: int):'''
    if OLD not in src:
        print("vec_prefetch anchor missing")
        sys.exit(1)
    src = src.replace(OLD, NEW, 1)

# 超时从 10s 提到 20s：上游偶发 20s+，短超时会白白丢瓦片
src = src.replace('with urllib.request.urlopen(req, timeout=10) as r:\n            buf = r.read()',
                  'with urllib.request.urlopen(req, timeout=20) as r:\n            buf = r.read()', 1)

# 路由 /native/vwarm
ROUTE_ANCHOR = '''            if u.path == "/native/vstat":'''
if "/native/vwarm" not in src:
    ROUTE = '''            # 视野预热：地图停稳后前端调一次，把当前视野 z 与 z+1 的 pbf 在后台存下来。
            # 这一步只在后台攒缓存，不参与当前这一帧的渲染，所以慢一点无所谓。
            if u.path == "/native/vwarm":
                try:
                    wz = int(q.get("z", "10")); wx = int(q.get("x", "0")); wy = int(q.get("y", "0"))
                    wr = max(0, min(3, int(q.get("r", "1"))))
                except Exception:
                    wz = -1
                coords = []
                if 0 <= wz <= 16:
                    for zz in (wz, min(16, wz + 1)):
                        n = 1 << zz
                        cx0, cy0 = (wx << (zz - wz)), (wy << (zz - wz))
                        for dy in range(-wr, wr + 1):
                            for dx in range(-wr, wr + 1):
                                cx, cy = cx0 + dx, cy0 + dy
                                if 0 <= cx < n and 0 <= cy < n:
                                    coords.append((zz, cx, cy))
                todo = []
                now = time.time()
                with _vwarm_lock:
                    for c in coords:
                        if now - _vwarm_seen.get(c, 0) < 300:
                            continue
                        _vwarm_seen[c] = now
                        if not os.path.exists(_vtile_path(*c)):
                            todo.append(c)
                    if len(_vwarm_seen) > 20000:
                        _vwarm_seen.clear()
                todo = todo[:120]
                if todo:
                    threading.Thread(target=_vwarm_run, args=(todo,), daemon=True).start()
                body = json.dumps({"ok": True, "queued": len(todo)}, ensure_ascii=False).encode()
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
    src = src.replace(ROUTE_ANCHOR, ROUTE + ROUTE_ANCHOR, 1)

io.open(P, "w", encoding="utf-8").write(src)
print("patched v1.6.4 (vwarm)")
