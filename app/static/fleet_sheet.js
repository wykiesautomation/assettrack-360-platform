(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const inspector = get('flInspector'), dialog = get('flSheet'), body = get('flSheetBody');
  const trigger = get('flSheetOpen'), actions = get('flMobileDetails');
  if (!inspector || !dialog || !body || !trigger || !actions || typeof dialog.showModal !== 'function') return;
  const mobile = matchMedia('(max-width:900px)');
  const anchor = document.createComment('fleet inspector home');
  inspector.before(anchor);
  let scrollStyle = '';
  function restore() {
    if (inspector.parentNode !== body) return;
    anchor.after(inspector);
    document.body.style.overflow = scrollStyle;
    if (mobile.matches) trigger.focus({preventScroll:true});
  }
  trigger.addEventListener('click', () => {
    if (!mobile.matches || dialog.open) return;
    body.append(inspector);
    try { dialog.showModal(); } catch (_) { anchor.after(inspector); return; }
    scrollStyle = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.scrollTop = 0;
  });
  dialog.addEventListener('close', restore);
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientY < rect.top || event.clientY > rect.bottom || event.clientX < rect.left || event.clientX > rect.right) dialog.close();
  });
  mobile.addEventListener('change', () => { if (!mobile.matches && dialog.open) { dialog.close(); restore(); } });
  actions.hidden = false;
  inspector.closest('.fl').classList.add('fl-sheet-ready');
})();
