/* Inspection Record - service worker.
 *
 * The app is used on site, often with no signal, so the app shell is cached
 * on install and served from cache first. The HTML is a single ~960 kB file
 * with every library inlined (see build_inline_vendor.py), so the whole app
 * is one cache entry.
 *
 * Bump CACHE_VERSION whenever the app shell changes - old caches are deleted
 * on activate.
 */
const CACHE_VERSION = 'v4';
const SHELL_CACHE = `inspection-shell-${CACHE_VERSION}`;
const TILE_CACHE = `inspection-tiles-${CACHE_VERSION}`;

// Cap the opportunistic tile cache so a few map pans can't grow without
// bound on a phone. Oldest entries are evicted first.
const TILE_LIMIT = 600;

// Hosts of the basemaps offered in index.html (BASEMAPS) - keep in step.
const TILE_HOSTS = /(^|\.)tile\.openstreetmap\.org$|^server\.arcgisonline\.com$|(^|\.)tile\.opentopomap\.org$/;

const SHELL = [
  './',
  './manifest.webmanifest',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-512-maskable.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE)
      // Individual addAll failures would reject the whole install, so add
      // each entry independently and tolerate misses (e.g. an icon not yet
      // deployed).
      .then((cache) => Promise.all(
        SHELL.map((url) => cache.add(url).catch(() => null))
      ))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== SHELL_CACHE && k !== TILE_CACHE)
            .map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

async function trimCache(name, limit) {
  const cache = await caches.open(name);
  const keys = await cache.keys();
  if (keys.length <= limit) return;
  for (const k of keys.slice(0, keys.length - limit)) {
    await cache.delete(k);
  }
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // Map tiles: opportunistic cache-first. Tiles viewed while on wifi stay
  // available on site. The app requests tiles with CORS (crossOrigin) so the
  // PDF export can draw them onto a canvas. An opaque (no-cors) copy must
  // never answer a CORS request - the browser rejects it and the tile comes
  // out blank - so such a hit is skipped and replaced from the network.
  if (TILE_HOSTS.test(url.hostname)) {
    event.respondWith((async () => {
      const cache = await caches.open(TILE_CACHE);
      const hit = await cache.match(req);
      if (hit && !(req.mode === 'cors' && hit.type === 'opaque')) return hit;
      try {
        const res = await fetch(req);
        cache.put(req, res.clone()).then(() => trimCache(TILE_CACHE, TILE_LIMIT));
        return res;
      } catch (e) {
        return Response.error();
      }
    })());
    return;
  }

  if (url.origin !== self.location.origin) return;

  // Navigations: the emailed link carries URL parameters
  // (?project=...&address=...), so match with ignoreSearch or every distinct
  // job would miss the cache and the app would be unusable offline.
  if (req.mode === 'navigate') {
    event.respondWith((async () => {
      const cache = await caches.open(SHELL_CACHE);
      const hit = await cache.match(req, { ignoreSearch: true });
      if (hit) {
        // Stale-while-revalidate: serve instantly, refresh in the background
        // so the next launch has any new deploy.
        event.waitUntil(
          fetch(req).then((res) => {
            if (res && res.ok) cache.put('./', res.clone());
          }).catch(() => null)
        );
        return hit;
      }
      try {
        const res = await fetch(req);
        if (res && res.ok) cache.put('./', res.clone());
        return res;
      } catch (e) {
        const fallback = await cache.match('./', { ignoreSearch: true });
        if (fallback) return fallback;
        throw e;
      }
    })());
    return;
  }

  // Same-origin assets: cache first, then network.
  event.respondWith((async () => {
    const cache = await caches.open(SHELL_CACHE);
    const hit = await cache.match(req, { ignoreSearch: true });
    if (hit) return hit;
    try {
      const res = await fetch(req);
      if (res && res.ok) cache.put(req, res.clone());
      return res;
    } catch (e) {
      return Response.error();
    }
  })());
});
