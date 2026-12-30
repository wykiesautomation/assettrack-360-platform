(() => {
  'use strict';
  const id = (name) => document.getElementById(name);
  const root=id('fleetLive');
  if (!root) return;
  const canvas = id('twinMap'), note = id('flMapNote'), center = id('flCenter');
  let map, overlays, lastPoint, previous = '', refreshing = false;
  function draw(data) {
    const key = JSON.stringify(data);
    if (previous === key) return;
    previous = key;
    lastPoint = data.latest ? [data.latest.lat, data.latest.lon] : null;
    center.hidden = !lastPoint || !window.L;
    canvas.hidden = !lastPoint || !window.L;
    note.hidden = !canvas.hidden;
    note.classList.toggle('fl-tile-fallback', !canvas.hidden);
    if (!lastPoint || !window.L) {
      if (overlays) overlays.clearLayers();
      note.textContent = lastPoint ? 'Map unavailable. GPS coordinates are shown in Tracker details.' : 'Waiting for GPS. No valid position to show.';
      return;
    }
    if (!map) {
      map = L.map(canvas, {scrollWheelZoom:false}).setView(lastPoint, 16);
      let failures = 0;
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom:19, attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
      }).on('tileerror', () => {
        if (++failures >= 3 && !map.getContainer().querySelector('.leaflet-tile-loaded')) {
          note.textContent = 'Map tiles unavailable. GPS coordinates are shown in Tracker details.';
          note.classList.add('fl-tile-fallback');
          note.hidden = false;
        }
      }).on('tileload', () => { failures = 0; note.hidden = true; }).addTo(map);
      overlays = L.layerGroup().addTo(map);
      L.control.scale({imperial:false}).addTo(map);
    } else overlays.clearLayers();
    map.invalidateSize({pan:false});
    const accuracy = Number(data.latest.accuracy);
    if (accuracy > 0) L.circle(lastPoint, {radius:accuracy,color:'#52c9f1',fillOpacity:.12}).addTo(overlays);
    L.marker(lastPoint, {title:'Recorded GPS position'}).addTo(overlays);
    const path = (data.route || []).map(p => [p.latitude,p.longitude]).filter(p => p.every(Number.isFinite));
    if (path.length > 1) L.polyline(path, {color:'#34bde9',weight:4}).addTo(overlays);
    for (const zone of data.zones || []) {
      if (zone.latitude == null || zone.longitude == null) continue;
      const lat=Number(zone.latitude), lon=Number(zone.longitude), radius=Number(zone.radius_m || 250);
      if (![lat,lon,radius].every(Number.isFinite) || Math.abs(lat)>90 || Math.abs(lon)>180 || radius<=0) continue;
      const label=document.createElement('span'); label.textContent='Geofence: ' + String(zone.name || 'Configured boundary');
      L.circle([lat,lon], {radius,color:zone.rule==='KEEP_OUT'?'#ea687a':'#ffc56b',fillOpacity:.08}).bindTooltip(label).addTo(overlays);
    }
  }
  const read = (node) => JSON.parse(node.textContent);
  draw(read(id('flMapData')));
  center.addEventListener('click', () => { if (map && lastPoint) map.setView(lastPoint,16); });
  if (window.ResizeObserver) new ResizeObserver(() => { if (map && !canvas.hidden) map.invalidateSize({pan:false}); }).observe(canvas.parentElement);
  async function refresh() {
    if (refreshing || document.hidden) return;
    refreshing = true;
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(),10000);
    try {
      const response = await fetch(root.dataset.snapshot, {cache:'no-store', credentials:'same-origin',signal:abort.signal});
      if (!response.ok || response.redirected) throw new Error('Tracking refresh unavailable');
      const payload = await response.json();
      if (payload.schema !== 1 || String(payload.asset_id) !== root.dataset.asset || String(payload.device_id ?? '') !== root.dataset.device || !payload.map || typeof payload.content !== 'string') throw new Error('Unexpected tracking response');
      const checked = new Date(payload.checked_at);
      if (!Number.isFinite(checked.getTime())) throw new Error('Missing refresh timestamp');
      const doc = new DOMParser().parseFromString(payload.content, 'text/html');
      const names = ['flFresh','flInspector','flSafety','flEvidence','flCaption','flBriefStatus','flViewAction'];
      if (!doc.getElementById('flMapData') || names.some(name => !doc.getElementById(name))) throw new Error('Unexpected tracking response');
      draw(payload.map);
      for (const name of names) {
        const current = id(name), updated = doc.getElementById(name);
        if (!current.contains(document.activeElement) || name === 'flFresh') {
          if (current.innerHTML !== updated.innerHTML) current.replaceChildren(...updated.childNodes);
        }
      }
      id('flError').hidden = true;
      id('flDataCheck').textContent = 'Data service responded at ' + new Intl.DateTimeFormat('en-ZA', {timeZone:'Africa/Johannesburg',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(checked) + ' SAST';
    } catch (_) {
      if (document.hidden) return;
      const error = id('flError'); error.hidden = false;
      id('flDataCheck').textContent = 'Data service refresh unavailable';
      error.textContent = 'Could not refresh tracking. Displayed readings are from the last successful load.';
      const badge = id('flFresh').querySelector('.fl-badge');
      badge.classList.remove('fl-live'); badge.classList.add('fl-muted'); badge.textContent='Refresh unavailable';
      const caption = id('flCaption'); caption.textContent='Last loaded map. Live status could not be verified.';
      const historicalLabels = {'Position':'Last loaded position','Current speed':'Last recorded speed','GPS accuracy':'Last recorded accuracy','Phone battery':'Last recorded battery','Tracker battery':'Last recorded battery'};
      id('flInspector').querySelectorAll('dt').forEach(term => {if (historicalLabels[term.textContent]) term.textContent=historicalLabels[term.textContent];});
      id('flBriefStatus').textContent = 'Current tracker status could not be verified. The map and readings are from the last successful load.';
      if (overlays && map) { previous=''; if(lastPoint) {overlays.clearLayers(); L.marker(lastPoint,{title:'Last loaded GPS position'}).addTo(overlays);} }
    } finally { clearTimeout(timeout); refreshing = false; }
  }
  root.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (link.id === 'flRefresh') { event.preventDefault(); refresh(); }
    if (link.id === 'flCheckTracker') {
      event.preventDefault(); const details=id('flDiagnostics'); details.open=true;
      details.scrollIntoView({block:'nearest'}); details.querySelector('summary').focus({preventScroll:true});
    }
    if (link.id === 'flViewPosition') {
      event.preventDefault(); if (map && lastPoint) map.setView(lastPoint,16);
      id('flMapHeading').focus();
    }
  });
  setInterval(refresh, 15000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
