'use strict';

// Every pair is in the HTML. Enhance the links and order locally.
const panels = Array.from(document.querySelectorAll('article'));
const links = Array.from(document.querySelectorAll('nav a'));
const translate = document.querySelector('header [hreflang]');
const alternate = translate.getAttribute('href');

function show() {
  const panel = panels.find(p => '#' + p.id === location.hash) || panels[0];
  const hash = '#' + panel.id;
  for (const p of panels) p.hidden = p !== panel;
  for (const link of links) {
    if (link.hash === hash) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  }
  translate.setAttribute('href', alternate + hash);
}

for (const link of links) {
  link.addEventListener('click', event => {
    if (event.ctrlKey || event.shiftKey || event.metaKey || event.altKey || event.button) return;
    event.preventDefault();
    if (location.hash !== link.hash) history.pushState(null, '', link.hash);
    show();
  });
}

for (const panel of panels) {
  const select = panel.querySelector('select');
  const body = panel.querySelector('tbody');
  const rows = Array.from(body.rows);
  function order() {
    const sign = select.value === 'gap' ? -1 : 1;
    const sorted = rows.slice();
    if (select.value !== 'order') sorted.sort((a, b) => sign * (a.dataset.gap - b.dataset.gap));
    body.append(...sorted);
  }
  select.addEventListener('change', order);
  select.parentElement.hidden = false;
  order();
}

window.addEventListener('hashchange', show);
window.addEventListener('popstate', show);
show();
