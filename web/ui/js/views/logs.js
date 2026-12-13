window.LogsView = {
  render: function() {
    this.stopAutoRefresh();
    var view = document.createElement('div');
    view.id = 'logs-view';
    view.innerHTML = `
      <h2 class="page-title">Logs &amp; telemetry</h2>
      <p class="muted">Inspect up to 200 recent log lines. Auto-refresh pauses while you inspect a row.</p>
      <div class="record-filters">
        <label>Level
        <select class="field" id="logs-level">
          <option value="">All levels</option>
          <option>DEBUG</option>
          <option>INFO</option>
          <option>WARNING</option>
          <option>ERROR</option>
          <option>CRITICAL</option>
        </select></label>
        <input class="field" id="logs-search" type="search" placeholder="Filter by message or logger" aria-label="Filter by message or logger">
        <label><input type="checkbox" id="logs-autorefresh">Auto-refresh every 3s</label>
        <button class="btn" id="logs-refresh">Refresh</button>
        <span id="logs-count" class="record-count" role="status"></span>
      </div>
      <p id="logs-error" role="alert" hidden></p>`;

    this._logs = null;
    this._loading = false;
    this.table = window.RecordTable.create({
      id: 'logs',
      label: 'Log entries',
      columns: [
        { label: 'Message', value: log => this.message(log) || 'View log entry' },
        { label: 'Timestamp', value: log => log.timestamp },
        { label: 'Level', value: log => this.level(log), color: log => this.levelColor(log) },
        { label: 'Logger', value: log => log.logger }
      ]
    });
    view.appendChild(this.table.element);
    view.querySelector('#logs-level').addEventListener('change', () => this.applyFilters());
    view.querySelector('#logs-search').addEventListener('input', () => this.applyFilters());
    view.querySelector('#logs-refresh').addEventListener('click', () => this.load());
    view.querySelector('#logs-autorefresh').addEventListener('change', event => {
      this.stopAutoRefresh();
      if (event.target.checked) {
        this._refreshTimer = setInterval(() => {
          if (!document.hidden && !this.table.busy()) this.load(true);
        }, 3000);
      }
    });
    return view;
  },

  level: function(log) {
    var level = String(log.level || '').toUpperCase();
    return level === 'WARN' ? 'WARNING' : level;
  },

  levelColor: function(log) {
    var colors = { DEBUG: 'var(--fg-2)', INFO: 'var(--fg-link)', WARNING: 'var(--warning)',
      ERROR: 'var(--danger)', CRITICAL: 'var(--danger)' };
    return colors[this.level(log)] || 'var(--fg-1)';
  },

  message: function(log) {
    return String(log.message || log.msg || log.event || '');
  },

  load: async function(automatic) {
    if (this._loading) return;
    this._loading = true;
    var table = this.table;
    var refresh = document.getElementById('logs-refresh');
    var error = document.getElementById('logs-error');
    if (!this._logs) table.message('Loading logs…');
    if (!automatic) {
      refresh.disabled = true;
      refresh.textContent = 'Refreshing…';
    }
    try {
      var data = await window.API.get('/api/logs?lines=200');
      if (!table.element.isConnected || (automatic && (table.busy() || !this._refreshTimer))) return;
      if (data.error) throw new Error(data.error);
      this._logs = data.logs;
      error.hidden = true;
      this.applyFilters();
    } catch (err) {
      if (!table.element.isConnected) return;
      if (this._logs) {
        error.textContent = 'Showing previous logs. Refresh failed. ' + err.message;
        error.hidden = false;
      } else {
        table.message('Could not load logs. ' + err.message, () => this.load());
      }
    } finally {
      if (table.element.isConnected) this._loading = false;
      refresh.disabled = false;
      refresh.textContent = 'Refresh';
    }
  },

  applyFilters: function() {
    if (!this._logs) return;
    var level = document.getElementById('logs-level').value;
    var query = document.getElementById('logs-search').value.trim().toLowerCase();
    var filtered = this._logs.filter(log => {
      if (level && this.level(log) !== level) return false;
      return !query || this.message(log).toLowerCase().includes(query) ||
        String(log.logger || '').toLowerCase().includes(query);
    });

    var status = document.getElementById('logs-count');
    var count = filtered.length + ' of ' + this._logs.length;
    if (status.textContent !== count) status.textContent = count;
    this.table.rows(filtered, this._logs.length
      ? 'No matching log entries. Change your level or filter.'
      : 'No log entries yet.');
  },

  stopAutoRefresh: function() {
    clearInterval(this._refreshTimer);
    this._refreshTimer = null;
  }
};
