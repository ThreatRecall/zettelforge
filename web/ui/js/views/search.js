(function() {
  'use strict';

  var mode = 'recall';
  var view, input, format, note, source;
  // Keep typed drafts and the last response for each mode in this page only.
  var requests = {};
  var pendingQuery = null;

  function byId(id) {
    return view.querySelector('#' + id);
  }

  function render() {
    if (view) return view;
    view = document.createElement('div');
    view.id = 'search-view';
    view.innerHTML = `
      <h2 class="page-title">Search</h2>
      <div class="panel search-console">
        <div id="search-tabs" role="group" aria-label="Search mode">
          <button type="button" data-mode="recall">Recall</button>
          <button type="button" data-mode="synthesize">Synthesize</button>
          <button type="button" data-mode="remember">Remember</button>
        </div>
        <form id="search-form" autocomplete="off">
          <div class="query-row">
            <div class="query-field">
              <label id="query-label" for="search-input">Search notes</label>
              <input class="field" id="search-input" type="search" spellcheck="false" autocapitalize="none"
                aria-describedby="query-help">
            </div>
            <div id="format-row" hidden>
              <label for="answer-format">Answer format</label>
              <select class="field" id="answer-format">
                <option value="direct_answer">Direct answer</option>
                <option value="synthesized_brief">Brief</option>
                <option value="timeline_analysis">Timeline</option>
                <option value="relationship_map">Relationships</option>
              </select>
            </div>
            <button type="submit" id="search-submit" class="btn btn-primary"></button>
          </div>
          <div id="query-help" class="muted"></div>
        </form>
        <form id="remember-panel" autocomplete="off" hidden>
          <label for="remember-textarea">Note</label>
          <textarea id="remember-textarea" rows="5" class="field" aria-describedby="note-help"
            placeholder="Paste a report excerpt or write an observation"></textarea>
          <label for="note-source">Source reference <span class="muted">(optional)</span></label>
          <input class="field" id="note-source" maxlength="500" placeholder="Report title, URL or case ID" spellcheck="false">
          <div class="note-actions">
            <span id="note-help" class="muted">Uses your configured model to extract facts and update related CTI notes.</span>
            <button type="submit" id="save-note" class="btn btn-primary">Save note</button>
          </div>
        </form>
      </div>
      <div id="search-status" role="status" aria-atomic="true"></div>
      <div id="search-results"></div>`;
    input = byId('search-input');
    format = byId('answer-format');
    note = byId('remember-textarea');
    source = byId('note-source');
    byId('save-note').prepend(window.UI.icon('plus'));
    view.querySelectorAll('[data-mode]').forEach(function(button) {
      button.addEventListener('click', function() { setMode(button.dataset.mode); });
    });
    input.addEventListener('input', update);
    format.addEventListener('change', update);
    byId('remember-panel').addEventListener('input', function() {
      delete requests.remember;
      update();
    });
    view.addEventListener('submit', function(event) {
      event.preventDefault();
      submit();
    });
    setMode(mode);
    return view;
  }

  function setMode(next) {
    mode = next;
    var synth = mode === 'synthesize';
    view.querySelectorAll('[data-mode]').forEach(function(button) {
      button.setAttribute('aria-pressed', button.dataset.mode === next);
    });
    byId('search-form').hidden = mode === 'remember';
    byId('remember-panel').hidden = mode !== 'remember';
    byId('format-row').hidden = !synth;
    byId('query-label').textContent = synth ? 'Ask a question' : 'Search notes';
    input.placeholder = synth ? 'What do the reports say about this actor?' : 'Actor, alias, CVE or keyword';
    byId('query-help').textContent = synth
      ? 'Uses your configured model. Community returns a direct answer for all formats.'
      : 'Results may include earlier versions of a note.';
    byId('search-submit').replaceChildren(
      window.UI.icon(synth ? 'sparkles' : 'search'), synth ? 'Synthesize' : 'Search'
    );
    update();
  }

  function currentRequest() {
    var request = requests[mode];
    if (!request || mode === 'remember') return request;
    if (request.query !== input.value.trim()) return;
    if (mode === 'synthesize' && request.format !== format.value) return;
    return request;
  }

  async function submit() {
    var kind = mode;
    var saving = kind === 'remember';
    var field = saving ? note : input;
    var value = field.value.trim();
    var previous = currentRequest();
    if (previous && previous.loading) return;

    // Capture each submission. Late responses cannot replace a newer query.
    var request = { query: input.value.trim(), format: format.value };
    requests[kind] = request;
    if (!value) {
      request.invalid = true;
      request.error = saving ? 'Enter a note to save.' : 'Enter a query to search.';
      update();
      field.focus();
      return;
    }

    var payload = saving
      ? { content: value, domain: 'cti', source_type: 'manual', source_ref: source.value.trim(), evolve: true }
      : { query: value };
    if (kind === 'synthesize') payload.format = request.format;
    request.loading = true;
    update();

    try {
      var data = await window.API.post('/api/' + kind, payload);
      if (!data || typeof data !== 'object' || data.error) {
        throw new Error(data && data.error || 'Unexpected response. Check the connection and try again.');
      }
      if (saving) {
        if (data.status !== 'noop') {
          if (!data.note_id) throw new Error('Save unconfirmed. Check your notes before trying again.');
          note.value = '';
          source.value = '';
          window.UI.refreshStats();
        }
      } else if (kind === 'recall') {
        if (!Array.isArray(data.results) || data.results.some(function(item) {
          return !item || typeof item.content !== 'string';
        })) throw new Error('The server returned an unreadable note list.');
      } else if (!data.synthesis || typeof data.synthesis !== 'object' || Array.isArray(data.synthesis)) {
        throw new Error('No synthesis returned. Try Recall to review the notes.');
      }
      request.data = data;
    } catch (error) {
      request.error = error.message || 'Request failed. Check the connection and try again.';
    } finally {
      request.loading = false;
      if (request === currentRequest()) update();
    }
  }

  function update() {
    var status = byId('search-status');
    var results = byId('search-results');
    var request = currentRequest();
    var loading = Boolean(request && request.loading);
    var saving = mode === 'remember';
    byId(saving ? 'save-note' : 'search-submit').disabled = loading;
    note.readOnly = source.readOnly = Boolean(requests.remember && requests.remember.loading);
    (saving ? note : input).setAttribute('aria-invalid', Boolean(request && request.invalid));
    results.setAttribute('aria-busy', loading);
    results.replaceChildren();
    status.className = '';
    if (!request) {
      status.textContent = '';
      return;
    }
    if (loading) {
      status.textContent = saving ? 'Saving note…' : mode === 'recall' ? 'Searching notes…' : 'Generating answer…';
      return;
    }
    if (request.error) {
      status.className = 'search-error';
      status.textContent = request.error;
      return;
    }

    var data = request.data;
    var latency = Number.isFinite(data.latency_ms) ? ' · ' + data.latency_ms.toLocaleString() + ' ms' : '';
    if (saving) {
      var labels = { added: 'Note added', created: 'Note saved', updated: 'Note updated', corrected: 'Note corrected', noop: 'No changes made' };
      status.textContent = (labels[data.status] || 'Note processed') + (data.note_id ? ' · ' + data.note_id : '');
      status.className = 'search-saved';
    } else if (mode === 'synthesize') {
      var count = Array.isArray(data.sources) ? data.sources.length : data.sources_count;
      status.textContent = Number.isFinite(count)
        ? count + (count === 1 ? ' source' : ' sources') + ' retrieved' + latency
        : 'Synthesis complete' + latency;
      results.appendChild(window.ResultCardComponent.synthesis(data));
    } else {
      var n = data.results.length;
      status.textContent = n ? n + (n === 1 ? ' result' : ' results') + latency : 'No matching notes';
      if (!n) {
        results.innerHTML = '<div class="muted">Try fewer words or <a href="#entities">browse entities</a> to find a known name.</div>';
      }
      data.results.forEach(function(item) {
        results.appendChild(window.ResultCardComponent.render(item, openQuery));
      });
    }
  }

  function mount() {
    if (pendingQuery === null) return;
    input.value = pendingQuery;
    pendingQuery = null;
    setMode('recall');
    input.focus();
    input.scrollIntoView({ block: 'center' });
    if (input.value.trim()) submit();
  }

  function openQuery(query) {
    // Keep intelligence out of URLs and the browser's navigation history.
    pendingQuery = (query || '').trim();
    if (window.location.hash === '#search' && view && view.isConnected) mount();
    else window.location.hash = '#search';
  }

  window.SearchView = { render: render, mount: mount, open: openQuery };
})();
