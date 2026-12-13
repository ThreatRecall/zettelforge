window.DashboardView = (function() {
  'use strict';

  function render() {
    var root = document.createElement('div');
    root.id = 'dashboard-view';
    root.innerHTML = `
      <div class="dash-heading">
        <h2 class="page-title">Dashboard</h2>
        <span class="muted" id="dash-updated" role="status"></span>
        <button class="btn" id="dash-refresh" aria-label="Refresh dashboard" title="Refresh dashboard"></button>
        <a href="#ingest" id="dash-add" class="btn">Add note</a>
      </div>
      <form class="dash-search panel" role="search" autocomplete="off">
        <label for="dash-query">Search memory</label>
        <div class="dash-input">
          <input type="search" id="dash-query" placeholder="Actor, alias, CVE or keyword" required
            spellcheck="false" autocapitalize="none" aria-keyshortcuts="/">
          <kbd aria-hidden="true">/</kbd>
          <button class="btn btn-primary">Search</button>
        </div>
      </form>
      <div id="dash-error" role="alert"></div>
      <div id="dash-grid" aria-busy="true"></div>`;
    root.querySelector('#dash-add').prepend(window.UI.icon('plus'));
    var refresh = root.querySelector('#dash-refresh');
    refresh.appendChild(window.UI.icon('refresh'));
    refresh.addEventListener('click', load);

    var input = root.querySelector('#dash-query');
    input.before(window.UI.icon('search'));
    input.addEventListener('input', () => input.setCustomValidity(''));
    root.querySelector('form').addEventListener('submit', function(event) {
      event.preventDefault();
      if (input.value.trim()) window.SearchView.open(input.value.trim());
      else {
        input.setCustomValidity('Enter a term to search for.');
        input.reportValidity();
      }
    });
    return root;
  }

  function focusSearch(event) {
    if (event.key !== '/' || event.altKey || event.ctrlKey || event.metaKey || event.defaultPrevented ||
        event.target.closest('input, textarea, select, [contenteditable], dialog')) return;
    event.preventDefault();
    document.getElementById('dash-query').focus();
  }

  function element(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function count(n) {
    return Number.isFinite(n) ? n.toLocaleString() : '—';
  }

  function measure(label, value, icon, route) {
    var card = element('a', 'panel metric metric-' + icon);
    card.href = '#' + route;
    var heading = element('span', 'metric-label', label);
    heading.prepend(window.UI.icon(icon));
    card.append(heading, element('strong', '', count(value)), window.UI.icon('chevron'));
    return card;
  }

  function section(title, route, action) {
    var panel = element('section', 'panel');
    var head = element('div', 'section-head');
    var link = element('a', '', action);
    link.href = '#' + route;
    link.append(window.UI.icon('arrow'));
    head.append(element('h3', '', title), link);
    panel.appendChild(head);
    return panel;
  }

  function breakdown(entries, total) {
    var card = total === 0 ? section('Entity types', 'ingest', 'Add note') : section('Entity types', 'entities', 'Explore');
    if (!total) {
      card.appendChild(element('p', 'muted', total === 0
        ? 'No indexed entities yet. Add a note with an actor, tool or CVE to get started.'
        : 'The entity index is unavailable.'));
      return card;
    }
    var colors = ['#53edba', '#70afff', '#ae95fd', '#f6bb68', '#ec87aa', '#8696ad'];
    var rows = entries.slice(0, 5);
    if (entries.length > 5) rows.push(['Other', entries.slice(5).reduce((sum, row) => sum + row[1], 0)]);
    var chart = element('div', 'entity-chart');
    var ring = element('div', 'entity-ring');
    ring.setAttribute('aria-hidden', 'true');
    var center = element('div', 'entity-center');
    center.append(element('strong', '', count(entries.length)), entries.length === 1 ? 'type' : 'types');
    ring.appendChild(center);
    var legend = element('dl', 'entity-legend');
    var offset = 0;
    var stops = rows.map(function(row, i) {
      var label = row[0].replaceAll('_', ' ').replace(/^\w/, ch => ch.toUpperCase());
      if (/^(cve|url|asn|cidr|md5|sha\d+)$/i.test(label)) label = label.toUpperCase();
      if (/^ipv[46]$/i.test(label)) label = 'IPv' + label.slice(-1);
      var term = element('dt', '', label);
      term.style.setProperty('--key', colors[i]);
      legend.append(term, element('dd', '', count(row[1])));
      var start = offset;
      offset += row[1] * 100 / total;
      return colors[i] + ' ' + start + '% ' + offset + '%';
    });
    ring.style.background = 'conic-gradient(' + stops.join(',') + ')';
    chart.append(ring, legend);
    card.appendChild(chart);
    return card;
  }

  function pair(list, label, value) {
    list.append(element('dt', '', label), element('dd', '', value || '—'));
  }

  function activity(data) {
    var card = section('Today’s activity', 'history', 'History');
    if (!data) {
      card.appendChild(element('p', 'muted', 'Activity data is unavailable.'));
      return card;
    }
    var list = element('dl', 'activity-list');
    var total = data.queries_today ?? data.total_queries;
    var syntheses = data.syntheses_today ?? data.synthesis_count;
    pair(list, 'Recalls', count(data.recall_count));
    pair(list, 'Syntheses', count(syntheses));
    pair(list, 'Average latency', total && data.avg_latency_ms != null ? count(data.avg_latency_ms) + ' ms' : null);
    card.appendChild(list);
    var intents = Object.entries(data.top_intents || {}).filter(row => row[1] > 0).sort((a, b) => b[1] - a[1]);
    if (intents.length) {
      card.appendChild(element('h4', 'eyebrow', 'Top intents'));
      intents.slice(0, 5).forEach(function(row) {
        var line = element('div', 'intent');
        var meter = element('span', 'intent-track');
        var bar = element('span');
        bar.style.width = (row[1] / intents[0][1] * 100) + '%';
        meter.appendChild(bar);
        line.append(element('span', '', row[0]), meter, count(row[1]));
        card.appendChild(line);
      });
    }
    return card;
  }

  function system(data) {
    var card = section('System overview', 'configuration', 'Configuration');
    card.classList.add('system-card');
    if (!data) {
      card.appendChild(element('p', 'muted', 'System information is unavailable.'));
      return card;
    }
    var list = element('dl', 'system-list');
    pair(list, 'Storage', data.storage_backend);
    var backend = data.llm_provider === 'local' && data.llm_local_backend;
    pair(list, 'Language model', [data.llm_provider, data.llm_model, backend].filter(Boolean).join(' · '));
    pair(list, 'Embedding', [data.embedding_provider, data.embedding_model].filter(Boolean).join(' · '));
    pair(list, 'Enrichment queue', [count(data.enrichment_queue_depth), data.queue_status].filter(Boolean).join(' · '));
    card.appendChild(list);
    return card;
  }

  async function load() {
    var grid = document.getElementById('dash-grid');
    var refresh = document.getElementById('dash-refresh');
    var status = document.getElementById('dash-updated');
    var error = document.getElementById('dash-error');
    refresh.disabled = true;
    grid.setAttribute('aria-busy', 'true');
    status.textContent = 'Refreshing…';
    error.textContent = '';
    var [stats, health, telemetry] = await Promise.all([
      window.UI.refreshStats(),
      window.API.get('/api/health').catch(() => null),
      window.API.get('/api/telemetry').catch(() => null)
    ]);
    if (!grid.isConnected) return;
    window.store.update({health, telemetry});

    var index = Object.entries(stats?.entity_index || {}).map(([type, row]) => [type, row?.unique_entities])
      .filter(row => row[1] > 0).sort((a, b) => b[1] - a[1]);
    var entities = stats?.entity_index ? index.reduce((sum, row) => sum + row[1], 0) : null;
    var metrics = element('div', 'dash-metrics');
    metrics.append(
      measure('Stored notes', stats?.total_notes, 'note', 'search'),
      measure('Indexed entities', entities, 'entities', 'entities'),
      measure('Graph links', health?.graph_edge_count, 'graph', 'knowledge-graph'),
      measure('Queries today', telemetry?.queries_today ?? telemetry?.total_queries, 'logs', 'history')
    );
    grid.replaceChildren(metrics, breakdown(index, entities), activity(telemetry), system(health));

    var missing = [!stats && 'memory statistics', !health && 'system health', !telemetry && 'activity'].filter(Boolean);
    if (missing.length) {
      error.textContent = 'Could not load ' + missing.join(', ') + '. Check your connection and refresh.';
    }
    status.textContent = missing.length ? 'Update incomplete' : 'Updated ' + new Date().toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
    grid.setAttribute('aria-busy', 'false');
    refresh.disabled = false;
  }

  return {
    render,
    mount: function() {
      document.addEventListener('keydown', focusSearch);
      load();
    },
    unmount: function() { document.removeEventListener('keydown', focusSearch); }
  };
})();
