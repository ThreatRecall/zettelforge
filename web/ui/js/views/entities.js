window.EntitiesView = {
  _pageSize: 25,

  render: function() {
    var view = document.createElement('div');
    view.id = 'entities-view';
    view.innerHTML = `
      <h2 class="page-title">Entities</h2>
      <p class="muted">Filter and sort loaded entities. The index defaults to tier B when no tier is assigned.</p>
      <div class="record-filters">
        <input id="entities-search" class="field" type="search" aria-label="Filter entities by name, ID or alias" placeholder="Filter by name, ID or alias">
        <label>Type <select class="field" id="entities-type"><option value="">All types</option></select></label>
        <fieldset>
          <legend>Tier</legend>
          <label><input type="checkbox" value="A" checked>A</label>
          <label><input type="checkbox" value="B" checked>B</label>
          <label><input type="checkbox" value="C" checked>C</label>
        </fieldset>
        <button class="btn" id="entities-reset">Reset filters</button>
      </div>
      <div class="record-filters">
        <span id="entities-count" class="record-count" role="status"></span>
        <button class="btn" id="entities-more" hidden>Load more</button>
        <span id="entities-error" role="alert"></span>
      </div>`;

    this._allEntities = [];
    this._page = 0;
    this._sortColumn = null;
    this.table = window.RecordTable.create({
      id: 'entities',
      label: 'Indexed entities',
      columns: [
        { label: 'Name', value: e => e.name || e.entity_value || e.id },
        { label: 'Type', value: e => e.type || e.entity_type },
        { label: 'Notes', value: e => e.note_count ?? e.connected_count },
        { label: 'Tier', value: e => e.tier?.toUpperCase() },
        { label: 'Confidence', available: () => this._allEntities.some(e => typeof e.confidence === 'number'),
          value: e => typeof e.confidence === 'number' ? Math.round(e.confidence * 100) + '%' : null },
        { label: 'Aliases', available: () => this._allEntities.some(e => e.aliases?.length),
          value: e => e.aliases?.join(', ') }
      ],
      onSort: (column, ascending) => {
        this._sortColumn = column;
        this._sortAscending = ascending;
        this.applyFilters();
      },
      actions: function(entity, panel) {
        var name = entity.name || entity.entity_value;
        if (name) {
          var search = document.createElement('button');
          search.className = 'btn btn-primary';
          search.textContent = 'Open in Recall';
          search.addEventListener('click', () => window.SearchView.open(name));
          panel.appendChild(search);
        }
        var graph = document.createElement('a');
        graph.href = '#knowledge-graph';
        graph.textContent = 'Open knowledge graph';
        graph.className = 'btn';
        panel.appendChild(graph);
      }
    });
    view.appendChild(this.table.element);

    var pagination = document.createElement('div');
    pagination.id = 'entities-pagination';
    pagination.className = 'record-pagination';
    pagination.hidden = true;
    pagination.innerHTML = `
      <button class="btn" id="entities-prev">Previous</button>
      <span id="entities-page-info" class="record-count" role="status"></span>
      <button class="btn" id="entities-next">Next</button>`;
    view.appendChild(pagination);

    var search = view.querySelector('#entities-search');
    var types = view.querySelector('#entities-type');
    var tiers = view.querySelectorAll('input[type="checkbox"]');
    search.addEventListener('input', () => this.applyFilters());
    types.addEventListener('change', () => this.applyFilters());
    tiers.forEach(box => box.addEventListener('change', () => this.applyFilters()));
    view.querySelector('#entities-reset').addEventListener('click', () => {
      search.value = '';
      types.value = '';
      tiers.forEach(box => { box.checked = true; });
      this.applyFilters();
      search.focus();
    });
    view.querySelector('#entities-more').addEventListener('click', () => this.load());
    view.querySelector('#entities-prev').addEventListener('click', () => this.renderPage(this._page - 1));
    view.querySelector('#entities-next').addEventListener('click', () => this.renderPage(this._page + 1));
    return view;
  },

  load: async function() {
    var table = this.table;
    var offset = this._allEntities.length;
    var more = document.getElementById('entities-more');
    var error = document.getElementById('entities-error');
    var controls = document.querySelectorAll('#entities-view .record-filters :is(input,button,select), #entities-table th button');
    if (!offset) {
      table.message('Loading entities…');
      controls.forEach(control => { control.disabled = true; });
    }
    error.textContent = '';
    more.disabled = true;
    more.textContent = 'Loading…';
    try {
      var data = await window.API.get('/api/entities?offset=' + offset + '&limit=500');
      if (!table.element.isConnected) return;
      this._allEntities.push(...data.entities);
      this._total = data.total ?? this._allEntities.length;
      var types = document.getElementById('entities-type');
      var previous = types.value;
      types.options.length = 1;
      var values = this._allEntities.map(entity => entity.type || entity.entity_type).filter(Boolean);
      Array.from(new Set(values)).sort().forEach(type => types.add(new Option(type, type)));
      types.value = previous;
      controls.forEach(control => { control.disabled = false; });
      more.hidden = !data.entities.length || this._allEntities.length >= this._total;
      this.applyFilters(this._page);
    } catch (err) {
      if (!offset) table.message('Could not load entities. ' + err.message, () => this.load());
      else error.textContent = 'Could not load more entities. ' + err.message;
    } finally {
      more.disabled = false;
      more.textContent = 'Load more';
    }
  },

  applyFilters: function(page) {
    var type = document.getElementById('entities-type').value;
    var query = document.getElementById('entities-search').value.trim().toLowerCase();
    var tiers = Array.from(document.querySelectorAll('#entities-view input:checked'), box => box.value);
    this._filtered = this._allEntities.filter(function(entity) {
      if (type && (entity.type || entity.entity_type) !== type) return false;
      if (tiers.length < 3 && !tiers.includes(entity.tier?.toUpperCase())) return false;
      var terms = [entity.name, entity.entity_value, entity.id].concat(entity.aliases || []);
      return !query || terms.some(term => term && term.toLowerCase().includes(query));
    });
    if (this._sortColumn) {
      var value = this._sortColumn.value;
      var direction = this._sortAscending ? 1 : -1;
      var collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
      this._filtered.sort(function(a, b) {
        return direction * collator.compare(value(a) ?? '', value(b) ?? '');
      });
    }
    var loaded = this._allEntities.length;
    document.getElementById('entities-count').textContent =
      this._filtered.length + ' matching · ' + loaded + ' of ' + this._total + ' loaded';
    this.renderPage(page || 0);
  },

  renderPage: function(page) {
    var pages = Math.ceil(this._filtered.length / this._pageSize);
    this._page = Math.max(0, Math.min(page, pages - 1));
    var start = this._page * this._pageSize;
    this.table.rows(this._filtered.slice(start, start + this._pageSize), this._allEntities.length
      ? 'No matches in the loaded entities. Change or reset your filters.'
      : 'No entities indexed yet. Add a note to get started.');
    document.getElementById('entities-pagination').hidden = pages <= 1;
    document.getElementById('entities-page-info').textContent = 'Page ' + (this._page + 1) + ' of ' + pages;
    document.getElementById('entities-prev').disabled = this._page === 0;
    document.getElementById('entities-next').disabled = this._page >= pages - 1;
  }
};
