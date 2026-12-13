window.HistoryView = {
  render: function() {
    var view = document.createElement('div');
    view.id = 'history-view';
    view.innerHTML = `
      <h2 class="page-title">Query history</h2>
      <p class="muted">Up to 500 recorded events from the last 30 days. Long queries may be shortened.</p>
      <div class="record-filters">
        <label>Date
        <select id="history-date" class="field">
          <option value="all">All loaded events</option>
          <option value="today">Today</option>
          <option value="7">Last 7 days</option>
          <option value="30">Last 30 days</option>
        </select></label>
        <input id="history-search" class="field" type="search" aria-label="Filter history by query" placeholder="Filter by query">
        <span id="history-count" class="record-count" role="status"></span>
        <button id="history-export" class="btn" disabled>Export JSON</button>
      </div>`;

    this._allHistory = [];
    this._filtered = [];
    this.table = window.RecordTable.create({
      id: 'history',
      label: 'Query history',
      columns: [
        { label: 'Query', value: entry => entry.query || 'View event' },
        { label: 'Local time', value: entry => this.eventTime(entry)?.toLocaleString() },
        { label: 'Type', value: entry => entry.event_type || entry.type },
        { label: 'Latency', value: entry => entry.duration_ms == null ? null : entry.duration_ms + ' ms' },
        { label: 'Results', value: entry => entry.result_count },
        { label: 'Intent', value: entry => entry.intent, available: () => this._allHistory.some(entry => entry.intent) }
      ],
      actions: function(entry, panel) {
        if (typeof entry.query !== 'string' || !entry.query.trim()) return;
        var rerun = document.createElement('button');
        rerun.id = 'history-rerun';
        rerun.className = 'btn btn-primary';
        rerun.textContent = 'Open in Recall';
        rerun.addEventListener('click', () => window.SearchView.open(entry.query));
        panel.appendChild(rerun);
      }
    });
    view.appendChild(this.table.element);
    view.querySelector('#history-date').addEventListener('change', () => this.applyFilters());
    view.querySelector('#history-search').addEventListener('input', () => this.applyFilters());
    view.querySelector('#history-export').addEventListener('click', () => this.exportJSON());
    return view;
  },

  // Telemetry writes Unix seconds. Older integrations may supply ISO dates.
  eventTime: function(entry) {
    var value = entry.timestamp ?? entry.created_at;
    if (value == null) return null;
    var date = new Date(typeof value === 'number' && value < 1e12 ? value * 1000 : value);
    return Number.isFinite(date.getTime()) ? date : null;
  },

  load: async function() {
    var table = this.table;
    table.message('Loading history…');
    var filters = document.querySelectorAll('#history-view .field');
    filters.forEach(control => { control.disabled = true; });
    try {
      var data = await window.API.get('/api/history?days=30&limit=500');
      if (!table.element.isConnected) return;
      this._allHistory = data.sort((a, b) => this.eventTime(b) - this.eventTime(a));
      filters.forEach(control => { control.disabled = false; });
      this.applyFilters();
    } catch (err) {
      table.message('Could not load history. ' + err.message, () => this.load());
    }
  },

  applyFilters: function() {
    var date = document.getElementById('history-date').value;
    var query = document.getElementById('history-search').value.trim().toLowerCase();
    var cutoff = new Date();
    if (date === 'today') cutoff.setHours(0, 0, 0, 0);
    else if (date !== 'all') cutoff.setDate(cutoff.getDate() - Number(date));
    this._filtered = this._allHistory.filter(entry =>
      (date === 'all' || this.eventTime(entry) >= cutoff) &&
      (!query || String(entry.query || '').toLowerCase().includes(query))
    );
    document.getElementById('history-count').textContent = this._filtered.length + ' of ' + this._allHistory.length;
    document.getElementById('history-export').disabled = !this._filtered.length;
    this.table.rows(this._filtered, this._allHistory.length
      ? 'No matching events. Try another query or a wider date range.'
      : 'No recorded activity in the last 30 days.');
  },

  exportJSON: function() {
    var data = this._filtered;
    if (!data.length) return;
    var blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = 'zettelforge-history-' + new Date().toISOString().slice(0, 10) + '.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    window.ToastComponent.show('Exported ' + data.length + (data.length === 1 ? ' event' : ' events'), 'success');
  }
};
