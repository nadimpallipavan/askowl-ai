/* AskOwl app: service worker. Shows push notifications, opens the right screen when one is tapped,
   and shows a friendly page if the phone is offline. It never caches your data, only the offline page. */
const OFFLINE = "/app/offline.html";
const CACHE = "askowl-offline-v1";

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll([OFFLINE, "/app/icons/icon-192.png"])).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});

// Only page loads are handled, and only to show the offline page when there's no connection.
self.addEventListener("fetch", e => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});

self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = {title: "AskOwl", body: e.data ? e.data.text() : ""}; }
  e.waitUntil(self.registration.showNotification(d.title || "AskOwl", {
    body: d.body || "",
    tag: d.tag || undefined,
    renotify: !!d.tag,
    icon: "/app/icons/icon-192.png",
    badge: "/app/icons/badge-96.png",
    data: {url: d.url || "/app/"},
  }));
});

self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/app/", self.location.origin).href;
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({type: "window", includeUncontrolled: true});
    for (const w of wins) {
      if (new URL(w.url).pathname.startsWith("/app/")) {
        await w.focus();
        w.postMessage({askowl: "open", url});
        return;
      }
    }
    await self.clients.openWindow(url);
  })());
});
