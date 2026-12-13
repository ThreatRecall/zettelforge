(function() {
  'use strict';

  // Local vector icons keep navigation usable when the server is offline.
  var paths = {
    dashboard: 'M3 3h7v10H3z M14 3h7v6h-7z M3 17h7v4H3z M14 13h7v8h-7z',
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6',
    graph: 'M15 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM8 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM22 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM10.5 7.6 6.5 15.4M13.5 7.6l4 7.8M8 18h8',
    logs: 'M2 12h5l3-9 4 18 3-9h5',
    upload: 'M12 15V3m-5 5 5-5 5 5M3 14v5q0 2 2 2h14q2 0 2-2v-5',
    entities: 'm12 2 10 5-10 5L2 7l10-5ZM2 12l10 5 10-5M2 17l10 5 10-5',
    history: 'M3 5v5h5M3.4 10a9 9 0 1 1 .6 6M12 7v5l3 2',
    settings: 'M10 2h4l.7 2.6 2 .9L19 4.2l2.8 3-1.4 2.3.6 2.5-.6 2.5 1.4 2.3-2.8 3-2.3-1.3-2 .9L14 22h-4l-.7-2.6-2-.9L5 19.8l-2.8-3 1.4-2.3L3 12l.6-2.5-1.4-2.3 2.8-3 2.3 1.3 2-.9L10 2ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
    note: 'M5 2h10l5 5v15H5zM14 2v6h6M9 12h7m-7 5h5',
    database: 'M21 6a9 3.5 0 1 1-18 0 9 3.5 0 1 1 18 0ZM3 6v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0',
    sparkles: 'm10 4 2.2 6.8L19 13l-6.8 2.2L10 22l-2.2-6.8L1 13l6.8-2.2L10 4ZM19 2v6m-3-3h6',
    menu: 'M3 5h18M3 12h18M3 19h18',
    close: 'M5 5l14 14M19 5 5 19',
    refresh: 'M21 4v6h-6M3 20v-6h6M20.7 10a9 9 0 0 0-17-1M3.3 14a9 9 0 0 0 17 1',
    plus: 'M5 12h14M12 5v14',
    arrow: 'M4 12h16m-6-6 6 6-6 6',
    chevron: 'm9 6 6 6-6 6',
    clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2'
  };

  function icon(name) {
    var ns = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS(ns, 'path');
    path.setAttribute('d', paths[name]);
    svg.appendChild(path);
    return svg;
  }

  function brand() {
    var link = document.createElement('a');
    link.href = '#dashboard';
    link.className = 'brand brand-mark';
    link.setAttribute('aria-label', 'ZettelForge home');
    link.innerHTML = '<svg viewBox="0 0 32 38" aria-hidden="true">' +
      '<path fill="none" stroke="currentColor" stroke-width="2" d="M3 3h26v17q0 10-13 15Q3 30 3 20Z"/>' +
      '<path fill="currentColor" d="m16 7 2.2 6.8L25 16l-6.8 2.2L16 25l-2.2-6.8L7 16l6.8-2.2Z"/></svg>' +
      '<span>Zettel<span>Forge</span></span>';
    var title = document.createElement('h1');
    title.className = 'brand-title';
    title.appendChild(link);
    return title;
  }

  window.UI = { icon: icon, brand: brand };
})();
