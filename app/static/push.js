(() => {
  'use strict';
  const card = document.getElementById('pushCard'); if (!card) return;
  const csrf = card.dataset.csrf, msg = document.getElementById('pushMsg'), count = document.getElementById('pushCount');
  const say = (t, bad) => { msg.textContent = t; msg.style.color = bad ? '#ff9b9b' : ''; };
  const isIos = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const standalone = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
  const b64ToBytes = s => { const p = '='.repeat((4 - s.length % 4) % 4), r = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from(r, c => c.charCodeAt(0)); };
  const post = (url, body) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify(body || {}) });
  function supported() {
    if (isIos && !standalone) { say('On iPhone, add this site to the Home Screen first, then open it from that icon.', true); return false; }
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) { say('This browser does not support push notifications.', true); return false; }
    return true;
  }
  async function current() { const reg = await navigator.serviceWorker.getRegistration('/'); return reg ? reg.pushManager.getSubscription() : null; }
  async function turnOn() {
    if (!supported()) return;
    try {
      const k = await (await fetch('/push/key')).json(); if (!k.configured) { say('Push is not configured on the server.', true); return; }
      const perm = await Notification.requestPermission();
      if (perm !== 'granted') { say('Notifications were blocked. Allow them in the browser or phone settings, then try again.', true); return; }
      const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' }); await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(k.key) });
      const r = await post('/push/subscribe', sub.toJSON());
      if (!r.ok) { say('The server did not accept this device (' + ((await r.json().catch(() => ({}))).error || r.status) + ').', true); return; }
      say('Push is on for this device. Press "Send a test" to check.'); if (count) count.textContent = String(Number(count.textContent || 0) + 1);
    } catch (e) { say('Could not turn on push: ' + (e && e.message ? e.message : e), true); }
  }
  async function turnOff() {
    try { const sub = await current(); if (sub) { await post('/push/unsubscribe', { endpoint: sub.endpoint }); await sub.unsubscribe(); } say('Push is off for this device.'); }
    catch (e) { say('Could not turn off push: ' + e.message, true); }
  }
  async function test() {
    const r = await post('/push/test'); const j = await r.json().catch(() => ({}));
    if (r.ok) say(j.delivered ? 'Test sent to ' + j.delivered + ' of ' + j.devices + ' device(s). It should pop up now.' : 'The push service did not accept the test. Try turning push off and on again.', !j.delivered);
    else say(j.error === 'no_devices_registered' ? 'Turn push on for this device first.' : 'Test failed: ' + (j.error || r.status), true);
  }
  document.getElementById('pushOn').addEventListener('click', turnOn);
  document.getElementById('pushOff').addEventListener('click', turnOff);
  document.getElementById('pushTest').addEventListener('click', test);
  if (isIos && !standalone) say('On iPhone, add this site to the Home Screen first, then open it from that icon.', true);
})();
