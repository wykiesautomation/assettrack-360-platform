(() => {
  'use strict';
  // SOS button for the web phone tracker. Sends EMERGENCY_ALERT to the existing event API.
  // 5-second cancel window; if the phone is offline the alert is kept and retried until accepted.
  const STATE_KEY = 'at360_mobile_tracker_v1', QUEUE_KEY = 'at360_sos_queue_v1', COUNTDOWN_S = 5;
  const el = id => document.getElementById(id);
  let timer = null, retryTimer = null;
  const read = (k, d) => { try { const x = localStorage.getItem(k); return x ? JSON.parse(x) : d; } catch { return d; } };
  const state = () => read(STATE_KEY, null);
  const queue = () => read(QUEUE_KEY, []);
  const saveQueue = q => localStorage.setItem(QUEUE_KEY, JSON.stringify(q));
  function setStatus(text, kind) { const s = el('sosStatus'); if (s) { s.textContent = text; s.dataset.kind = kind || ''; } }

  function buildAlert() {
    const s = state(), p = window.at360LastPosition, c = p && p.coords;
    return {
      event: 'EMERGENCY_ALERT', device_id: s.device_uid,
      sequence: `${s.device_uid}-sos-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`,
      timestamp: new Date().toISOString(),
      latitude: c ? c.latitude : null, longitude: c ? c.longitude : null,
      accuracy_m: c ? c.accuracy : null, confidence: 1, client_version: 'mobile-web-sos-1.0'
    };
  }
  async function post(alert) {
    const s = state(); if (!s) return false;
    try {
      const r = await fetch('/api/v1/mobile/event', {
        method: 'POST', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json', 'Authorization': `Bearer ${s.token}` },
        body: JSON.stringify(alert)
      });
      if (r.ok) return true;           // 202 accepted / suppressed duplicate within cooldown
      if (r.status === 401 || r.status === 403) { setStatus('SOS NOT SENT: this phone is not authorised. Call for help directly.', 'error'); return 'fatal'; }
      return false;
    } catch { return false; }
  }
  async function flush() {
    const q = queue(); if (!q.length || !navigator.onLine) return;
    const result = await post(q[0]);
    if (result === true) { q.shift(); saveQueue(q); setStatus(q.length ? 'Sending queued SOS...' : 'SOS alert sent to the account contact.', q.length ? 'warn' : 'ok'); }
    else if (result === 'fatal') { saveQueue([]); }
  }
  function startRetry() { if (!retryTimer) retryTimer = setInterval(() => { if (!queue().length) { clearInterval(retryTimer); retryTimer = null; return; } flush(); }, 15000); }

  function cancel() {
    if (timer) { clearInterval(timer); timer = null; }
    el('sosCountdown')?.classList.add('hidden'); el('sosBtn')?.classList.remove('hidden');
    setStatus('SOS cancelled. Nothing was sent.', '');
  }
  function begin() {
    if (!state()) { setStatus('Register this phone first.', 'error'); return; }
    let left = COUNTDOWN_S;
    el('sosBtn')?.classList.add('hidden'); el('sosCountdown')?.classList.remove('hidden');
    el('sosSeconds').textContent = String(left); setStatus('Sending SOS unless you cancel...', 'warn');
    timer = setInterval(async () => {
      left -= 1; el('sosSeconds').textContent = String(left);
      if (left > 0) return;
      clearInterval(timer); timer = null;
      el('sosCountdown')?.classList.add('hidden'); el('sosBtn')?.classList.remove('hidden');
      const alert = buildAlert(), result = await post(alert);
      if (result === true) setStatus('SOS alert sent to the account contact.', 'ok');
      else if (result !== 'fatal') { const q = queue(); q.push(alert); saveQueue(q); setStatus('SOS NOT YET SENT (no connection). Retrying. Call for help directly if you can.', 'error'); startRetry(); }
    }, 1000);
  }
  function syncVisibility() { el('sosCard')?.classList.toggle('hidden', !state()); }
  window.at360Sos = { begin, cancel };
  window.addEventListener('online', flush);
  document.addEventListener('DOMContentLoaded', () => { syncVisibility(); setInterval(syncVisibility, 3000); if (queue().length) { setStatus('An earlier SOS has not been delivered. Retrying.', 'error'); startRetry(); flush(); } });
})();
