// Seamly service worker: only shows chat notifications and opens the chat when one is clicked.
// No fetch handler on purpose, so it never caches or intercepts the site.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/mesaje';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(tabs => {
    const tab = tabs.find(t => new URL(t.url).origin === self.location.origin);
    if (tab) { tab.postMessage({ open: url }); return tab.focus(); }
    return self.clients.openWindow(url);
  }));
});
