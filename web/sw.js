// PWA Service Worker：应用外壳缓存 + 离线兜底
// 约定：/api/ 一律直连，不缓存（数据必须新鲜）；GET 静态资源网络优先、失败回落缓存，
// 导航请求失败回落 /static/offline.html。
const V = "wb-v3";  // v3：工作台改版（上传 / 收件箱 / 世界 / 工单 / 计费）
const SHELL = [
  "/static/app.html",
  "/static/login.html",
  "/static/status.html",
  "/static/config.js",
  "/static/manifest.webmanifest",
  "/static/offline.html",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(V).then((c) => c.addAll(SHELL).catch(() => {})).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const u = new URL(req.url);
  if (u.origin !== self.location.origin) return;
  if (u.pathname.startsWith("/api/")) return;
  if (u.pathname === "/metrics") return;
  if (req.method !== "GET") return;

  e.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp.ok) {
          const copy = resp.clone();
          caches.open(V).then((c) => c.put(req, copy));
        }
        return resp;
      })
      .catch(() =>
        caches.match(req).then((hit) => {
          if (hit) return hit;
          if (req.mode === "navigate") return caches.match("/static/offline.html");
          return Response.error();
        })
      )
  );
});
