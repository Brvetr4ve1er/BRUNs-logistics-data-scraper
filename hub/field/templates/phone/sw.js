// Keeps the app itself on the phone so it opens without signal.
// It never touches /api/: receipts and statuses must always come from the hub.
const CACHE = "phone-{{ version }}";
const FILES = {{ files|safe }};

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await Promise.all(FILES.map(async path => {
      const response = await fetch(new Request(path, { cache: "reload", credentials: "omit" }));
      // One wrong file would break the app offline, so refuse the whole version instead.
      if (!response.ok || response.redirected) throw new Error(`Could not fetch ${path}`);
      await cache.put(path, response);
    }));
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith("phone-") && name !== CACHE) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const { pathname, origin } = new URL(event.request.url);
  if (event.request.method !== "GET" || origin !== location.origin || !FILES.includes(pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    return await cache.match(pathname, { ignoreVary: true }) ?? fetch(event.request);
  })());
});

// A new version waits until the app is closed, or until the user says yes on the
// home screen. It never takes over by itself while someone is taking photos.
self.addEventListener("message", event => {
  if (event.data === "update-now") self.skipWaiting();
});
