window.SidebarComponent = {
  items: [
    { key: 'dashboard', icon: 'dashboard', label: 'Dashboard', group: 'Workspace' },
    { key: 'search', icon: 'search', label: 'Search' },
    { key: 'ingest', icon: 'upload', label: 'Ingest' },
    { key: 'history', icon: 'history', label: 'History' },
    { key: 'entities', icon: 'entities', label: 'Entities', group: 'Explore' },
    { key: 'knowledge-graph', icon: 'graph', label: 'Knowledge Graph' },
    { key: 'logs', icon: 'logs', label: 'Logs & Telemetry', group: 'System' },
    { key: 'configuration', icon: 'settings', label: 'Configuration' }
  ],

  init: function() {
    var root = document.getElementById('sidebar-root');
    var nav = document.createElement('nav');
    nav.setAttribute('aria-label', 'Main navigation');
    this.items.forEach(function(item) {
      if (item.group) {
        var group = document.createElement('div');
        group.className = 'nav-group eyebrow';
        group.textContent = item.group;
        nav.appendChild(group);
      }
      var link = document.createElement('a');
      link.href = '#' + item.key;
      link.append(window.UI.icon(item.icon), item.label);
      nav.appendChild(link);
    });
    var footer = document.createElement('footer');
    footer.innerHTML = '<div id="connection" role="status">Connecting…</div><div id="edition"></div>';
    root.append(window.UI.brand(), nav, footer);
  },

  select: function(key) {
    document.querySelectorAll('#sidebar-root nav a').forEach(function(link) {
      if (link.hash === '#' + key) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
  },

  update: function(stats) {
    var connection = document.getElementById('connection');
    connection.textContent = stats ? 'API connected' : 'API unavailable';
    connection.className = stats ? 'connected' : 'unavailable';
    document.getElementById('edition').textContent = stats
      ? [stats.edition_name || stats.edition, stats.version && 'v' + stats.version].filter(Boolean).join(' · ')
      : 'Refresh the dashboard to retry';
  }
};
