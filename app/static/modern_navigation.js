(() => {
  'use strict';
  const sidebar = document.querySelector('#sidebar'), shell = document.querySelector('.app-shell');
  const toggle = document.querySelector('#menuBtn'), backdrop = document.querySelector('#menuBackdrop');
  if (!sidebar || !shell || !toggle || !backdrop) return;
  const mobile = matchMedia('(max-width:900px)');
  const more = document.querySelector('#mobileMore'), close = document.querySelector('#mobileMoreClose');
  const main = shell.querySelector('main'), bar = document.querySelector('#mobileNav');
  let opener = toggle;
  const headerLabel = () => {
    const open = sidebar.classList.contains('open');
    toggle.setAttribute('aria-expanded', String(mobile.matches ? open : !shell.classList.contains('at-compact')));
    if (more) more.setAttribute('aria-expanded', String(mobile.matches && open));
  };
  document.body.classList.add('at-mobile-ready');
  const drawer = (show, focus) => {
    sidebar.classList.toggle('open', show); backdrop.classList.toggle('open', show);
    document.body.style.overflow = show ? 'hidden' : ''; headerLabel();
    if (main) main.inert = show;
    if (bar) bar.inert = show;
    if (focus) {
      if (show) requestAnimationFrame(() => { if (sidebar.classList.contains('open')) (close || sidebar.querySelector('a')).focus({preventScroll:true}); });
      else opener.focus({preventScroll:true});
    }
  };
  try { shell.classList.toggle('at-compact', localStorage.getItem('at360-navigation') !== 'expanded'); } catch (_) {}
  const resizeMap = () => requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
  const expand = (expanded) => {
    shell.classList.toggle('at-compact', !expanded);
    try { localStorage.setItem('at360-navigation', expanded ? 'expanded' : 'compact'); } catch (_) {}
    headerLabel(); resizeMap();
  };
  toggle.addEventListener('click', () => { opener = toggle; mobile.matches ? drawer(!sidebar.classList.contains('open'), true) : expand(shell.classList.contains('at-compact')); });
  if (more) more.addEventListener('click', () => { if (mobile.matches) { opener = more; drawer(true, true); } });
  if (close) close.addEventListener('click', () => drawer(false, true));
  backdrop.addEventListener('click', () => drawer(false,true));
  sidebar.querySelectorAll('summary').forEach(summary => summary.addEventListener('click', event => {
    if (!mobile.matches && shell.classList.contains('at-compact')) { event.preventDefault(); expand(true); summary.parentElement.open = true; }
  }));
  document.addEventListener('keydown', event => {
    if (!mobile.matches || !sidebar.classList.contains('open')) return;
    if (event.key === 'Escape') { event.preventDefault(); drawer(false,true); }
    if (event.key === 'Tab') {
      const targets = [...sidebar.querySelectorAll('button,a,summary')].filter(e => e.getClientRects().length);
      const first=targets[0], last=targets[targets.length-1];
      if (!first) return;
      if (event.shiftKey && document.activeElement===first) {event.preventDefault();last.focus();}
      else if (!event.shiftKey && document.activeElement===last) {event.preventDefault();first.focus();}
    }
  });
  mobile.addEventListener('change', () => drawer(false,false)); headerLabel();
})();
