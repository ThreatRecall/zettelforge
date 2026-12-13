(function() {
  'use strict';

  var views = {
    dashboard: window.DashboardView,
    search: window.SearchView,
    ingest: window.IngestView,
    history: window.HistoryView,
    entities: window.EntitiesView,
    'knowledge-graph': window.KnowledgeGraphView,
    logs: window.LogsView,
    configuration: window.ConfigurationView
  };

  var statsRequest = 0;
  window.UI.refreshStats = async function() {
    var request = ++statsRequest;
    var stats = await window.API.get('/api/stats').catch(function() { return null; });
    if (request === statsRequest) {
      window.store.set('stats', stats || {});
      window.SidebarComponent.update(stats);
    }
    return stats;
  };

  function route(event) {
    var key = location.hash.slice(1) || 'dashboard';
    var item = window.SidebarComponent.items.find(function(item) { return item.key === key; });
    if (!item) {
      history.replaceState(null, '', '#dashboard');
      key = 'dashboard';
    }
    var previous = views[window.store.get('view')];
    if (previous === window.LogsView) previous.stopAutoRefresh();
    if (previous && previous.unmount) previous.unmount();
    window.store.set('view', key);
    window.HeaderComponent.close();
    window.SidebarComponent.select(key);
    document.title = (item ? item.label : 'Dashboard') + ' — ZettelForge';

    var main = document.getElementById('content-root');
    var view = views[key];
    main.replaceChildren(view.render());
    if (event) {
      window.scrollTo(0, 0);
      main.focus({ preventScroll: true });
    }
    // Views may only look up document IDs and measure layout after insertion.
    if (view.mount) view.mount();
    else if (view.load) view.load();
  }

  window.ToastComponent.init();
  window.SidebarComponent.init();
  window.HeaderComponent.init();
  document.querySelector('.skip-link').addEventListener('click', function(event) {
    event.preventDefault();
    document.getElementById('content-root').focus();
  });
  window.addEventListener('hashchange', route);
  route();
  if (window.store.get('view') !== 'dashboard') window.UI.refreshStats();
})();
