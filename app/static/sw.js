// AssetTrack 360 service worker: shows push notifications and opens the app when tapped.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { title: 'AssetTrack 360', body: event.data ? event.data.text() : '' }; }
  const critical = String(data.severity || '').toUpperCase() === 'CRITICAL';
  event.waitUntil(self.registration.showNotification(data.title || 'AssetTrack 360', {
    body: data.body || '', tag: data.tag || undefined, renotify: !!data.tag,
    requireInteraction: critical, data: { url: data.url || '/' }
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = new URL((event.notification.data && event.notification.data.url) || '/', self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(list => {
    for (const c of list) { if (c.url === target && 'focus' in c) return c.focus(); }
    return self.clients.openWindow(target);
  }));
});
