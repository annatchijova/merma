// Deja la app abierta sin señal. Nunca cachea la API: los datos siempre van al servidor.
const C = "merma-v2", ARCH = ["/", "/static/app.js", "/static/style.css"];
self.addEventListener("install", (e) => e.waitUntil(caches.open(C).then((c) => c.addAll(ARCH))));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (u.pathname.startsWith("/api/") || e.request.method !== "GET") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
