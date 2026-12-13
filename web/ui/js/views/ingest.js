window.IngestView = (function() {
  'use strict';

  // Retain the forms across hash navigation, including any pending requests.
  // Drafts stay in this tab and are never written to browser storage.
  var view;
  var MAX_ITEMS = 100; // web/app.py BulkIngestRequest

  function message(element, text, tone) {
    element.textContent = text;
    element.dataset.tone = tone || '';
  }

  function outcome(result) {
    var labels = {
      added: 'Note added', created: 'Note created', updated: 'Note updated',
      corrected: 'Note corrected', noop: 'No change'
    };
    var status = labels[result.status] || result.status || 'Processed';
    return result.note_id ? status + ' · ' + result.note_id : status;
  }

  function readLines(text) {
    return text.split('\n').map(function(raw, index) {
      return { raw: raw, number: index + 1 };
    }).filter(function(line) { return line.raw.trim(); });
  }

  function bulkItem(line) {
    var text = line.raw.trim();
    if (!text.startsWith('{')) {
      return { content: text, source_type: 'manual', domain: 'general', evolve: true };
    }
    var item;
    try {
      item = JSON.parse(text);
    } catch (err) {
      throw new Error('Line ' + line.number + ' has invalid JSON. Use one complete object per line.');
    }
    if (typeof item.content !== 'string' || !item.content.trim()) {
      throw new Error('Line ' + line.number + ' needs a nonempty "content" string.');
    }
    return item;
  }

  function build() {
    var root = document.createElement('div');
    root.id = 'ingest-view';
    root.innerHTML = `
      <h2 class="page-title">Ingest</h2>
      <form class="panel ingest-panel" aria-labelledby="ingest-title">
        <div class="ingest-row">
          <h3 id="ingest-title"><label for="ingest-textarea">Single note</label></h3>
          <button class="btn" id="ingest-dropzone" type="button" aria-describedby="ingest-file-hint">
            <span>Load file</span>
          </button>
          <input id="ingest-file-input" type="file" accept=".txt,.md,.json" hidden aria-label="Note file">
        </div>
        <div class="muted" id="ingest-file-hint">Type or paste a note, or drop a .txt, .md or .json file here for review.</div>
        <div role="status" id="ingest-upload-status" class="ingest-feedback"></div>
        <textarea class="field" id="ingest-textarea" rows="6" aria-describedby="ingest-file-hint ingest-result"
          placeholder="Report text, observation, rule or CVE details"></textarea>
        <div class="ingest-settings">
          <label>Domain
            <select class="field" id="ingest-domain">
              <option value="cti">CTI</option><option value="sigma">Sigma</option>
              <option value="yara">YARA</option><option value="report">Report</option>
              <option value="general">General</option>
            </select>
          </label>
          <label>Source type
            <select class="field" id="ingest-source-type">
              <option value="manual">Manual</option><option value="report">Report</option>
              <option value="feed">Feed</option><option value="api">API</option>
            </select>
          </label>
          <label class="ingest-reference">Source reference <small>(optional)</small>
            <input class="field" id="ingest-source-ref" maxlength="500" autocomplete="off" spellcheck="false" placeholder="Report title, URL or case ID">
          </label>
          <label class="ingest-evolve">
            <input type="checkbox" id="ingest-evolve" checked>
            <span>Auto-evolve <small>Extract facts and update related notes</small></span>
          </label>
        </div>
        <div class="ingest-row">
          <button class="btn btn-primary" type="submit" id="ingest-submit">Save note</button>
          <span class="ingest-count muted" id="ingest-characters"></span>
        </div>
        <div role="status" id="ingest-result" class="ingest-feedback"></div>
      </form>
      <form class="panel ingest-panel" aria-labelledby="ingest-bulk-title">
        <h3 id="ingest-bulk-title"><label for="ingest-bulk-textarea">Bulk ingest</label></h3>
        <div class="muted" id="ingest-bulk-hint">
          Enter one note per line. Blank lines are ignored. Plain text uses the General domain and auto-evolve.
          For custom settings, use one JSON object per line with a <code>content</code> field.
        </div>
        <textarea class="field" id="ingest-bulk-textarea" rows="4" aria-describedby="ingest-bulk-hint ingest-rows ingest-bulk-result"
          placeholder='{"content":"Weekly summary","domain":"report","evolve":false}'></textarea>
        <div class="ingest-row">
          <button class="btn" type="submit" id="ingest-bulk-btn">Process notes</button>
          <span class="ingest-count muted" id="ingest-rows"></span>
        </div>
        <div role="status" id="ingest-bulk-result" class="ingest-feedback"></div>
        <details id="ingest-details" hidden>
          <summary>Results by original line</summary>
          <ul></ul>
        </details>
      </form>`;

    var single = root.querySelector('form');
    var note = root.querySelector('#ingest-textarea');
    var result = root.querySelector('#ingest-result');
    var upload = root.querySelector('#ingest-upload-status');
    var fileInput = root.querySelector('#ingest-file-input');
    var browse = root.querySelector('#ingest-dropzone');
    var bulk = root.querySelector('#ingest-bulk-textarea');
    var bulkResult = root.querySelector('#ingest-bulk-result');
    var details = root.querySelector('#ingest-details');
    var count = root.querySelector('#ingest-rows');
    browse.prepend(window.UI.icon('upload'));

    function updateNote() {
      var length = note.textLength;
      root.querySelector('#ingest-characters').textContent = length.toLocaleString() + (length === 1 ? ' character' : ' characters');
      browse.querySelector('span').textContent = note.value.trim() ? 'Append file' : 'Load file';
      note.removeAttribute('aria-invalid');
      message(upload, '');
      message(result, '');
    }

    function updateBulk() {
      var size = readLines(bulk.value).length;
      count.textContent = size + ' / ' + MAX_ITEMS + ' notes';
      count.classList.toggle('over-limit', size > MAX_ITEMS);
      bulk.removeAttribute('aria-invalid');
      message(bulkResult, '');
      details.hidden = true;
      details.querySelector('ul').replaceChildren();
    }

    note.addEventListener('input', updateNote);
    bulk.addEventListener('input', updateBulk);
    updateNote();
    updateBulk();

    // Native buttons cover keyboard and touch. Dragging a file has the same
    // review step as browsing for one and never replaces an existing draft.
    browse.addEventListener('click', function() {
      if (!note.readOnly) fileInput.click();
    });
    fileInput.addEventListener('change', function() {
      if (fileInput.files.length) loadFile(fileInput.files[0]);
      fileInput.value = '';
    });
    single.addEventListener('dragover', function(event) {
      if (!event.dataTransfer.types.includes('Files')) return;
      event.preventDefault();
      if (!note.readOnly) single.classList.add('is-dragging');
    });
    single.addEventListener('dragleave', function(event) {
      if (!single.contains(event.relatedTarget)) single.classList.remove('is-dragging');
    });
    single.addEventListener('drop', function(event) {
      single.classList.remove('is-dragging');
      var files = event.dataTransfer.files;
      if (!files.length) return;
      event.preventDefault();
      if (files.length === 1) loadFile(files[0]);
      else message(upload, 'Choose one file at a time.', 'error');
    });

    async function loadFile(file) {
      if (note.readOnly) return;
      if (!/\.(txt|md|json)$/i.test(file.name)) {
        message(upload, 'Choose a .txt, .md or .json file.', 'error');
        return;
      }
      setBusy(note, true);
      message(upload, 'Reading ' + file.name + '…');
      try {
        var text = await file.text();
        if (!text.trim()) throw new Error('Empty file');
        var append = note.value.trim().length > 0;
        note.value = append ? note.value + '\n\n' + text : text;
        updateNote();
        message(upload, (append ? 'Appended ' : 'Loaded ') + file.name + '. Review the note before saving.');
      } catch (err) {
        message(upload, 'Could not read ' + file.name + '. Choose a nonempty text file.', 'error');
      } finally {
        setBusy(note, false);
      }
    }

    function setBusy(input, busy) {
      input.readOnly = busy;
      // Keep the activating button focused while the result is announced.
      // Submit and file handlers check readOnly before starting more work.
      input.form.querySelectorAll('button').forEach(function(button) {
        button.setAttribute('aria-disabled', String(busy));
      });
      input.form.querySelectorAll('select, input').forEach(function(control) {
        control.disabled = busy;
      });
    }

    function invalid(input, area, text) {
      input.setAttribute('aria-invalid', 'true');
      message(area, text, 'error');
      input.focus();
    }

    single.addEventListener('submit', async function(event) {
      event.preventDefault();
      if (note.readOnly) return;
      var content = note.value.trim();
      if (!content) return invalid(note, result, 'Enter a note or load a file before saving.');
      message(upload, '');
      message(result, 'Saving note…');
      setBusy(note, true);
      try {
        var data = await window.API.post('/api/remember', {
          content: content,
          domain: root.querySelector('#ingest-domain').value,
          source_type: root.querySelector('#ingest-source-type').value,
          source_ref: root.querySelector('#ingest-source-ref').value.trim(),
          evolve: root.querySelector('#ingest-evolve').checked
        });
        if (!data || (!data.note_id && data.status !== 'noop')) {
          throw new Error('The server did not confirm the outcome.');
        }
        var summary = outcome(data);
        if (data.latency_ms != null) summary += ' · ' + data.latency_ms + ' ms';
        if (Array.isArray(data.entities) && data.entities.length) {
          summary += '\nEntities: ' + data.entities.map(function(entity) {
            return typeof entity === 'string' ? entity : entity && (entity.name || entity.label);
          }).filter(Boolean).join(', ');
        }
        if (data.status !== 'noop') {
          note.value = '';
          root.querySelector('#ingest-source-ref').value = '';
          updateNote();
        }
        message(result, summary, 'success');
      } catch (err) {
        message(result, 'Save unconfirmed. ' + err.message + ' Your draft is still here.', 'error');
        return;
      } finally {
        setBusy(note, false);
      }
      if (data.status !== 'noop') window.UI.refreshStats();
    });

    bulk.form.addEventListener('submit', async function(event) {
      event.preventDefault();
      if (bulk.readOnly) return;
      var lines = readLines(bulk.value);
      if (!lines.length) return invalid(bulk, bulkResult, 'Enter at least one note.');
      if (lines.length > MAX_ITEMS) return invalid(bulk, bulkResult, 'Split the batch into groups of up to ' + MAX_ITEMS + ' notes.');
      var items;
      try {
        items = lines.map(bulkItem);
      } catch (err) {
        return invalid(bulk, bulkResult, err.message);
      }

      details.hidden = true;
      message(bulkResult, 'Processing notes…');
      setBusy(bulk, true);
      try {
        var data = await window.API.post('/api/ingest', { items: items });
        var rows = data && data.results;
        if (!Array.isArray(rows) || rows.length !== lines.length ||
            rows.some(function(row) { return !row || typeof row.success !== 'boolean'; })) {
          throw new Error('Incomplete results. Check saved notes before retrying.');
        }

        // Results follow request order. Leave only failed lines for a retry,
        // preserving their original JSON options and omitting successful writes.
        var failed = lines.filter(function(line, index) { return !rows[index].success; });
        bulk.value = failed.map(function(line) { return line.raw; }).join('\n');
        updateBulk();
        var list = details.querySelector('ul');
        rows.forEach(function(row, index) {
          var item = document.createElement('li');
          item.textContent = 'Line ' + lines[index].number + ' · ' +
            (row.success ? outcome(row) : row.error || row.status || 'Failed');
          if (row.error_id) item.textContent += ' · Reference ' + row.error_id;
          if (!row.success) item.dataset.tone = 'error';
          list.appendChild(item);
        });
        details.hidden = false;
        details.open = failed.length > 0;
        var done = lines.length - failed.length;
        var summary = done + ' of ' + lines.length + ' processed successfully.';
        if (failed.length) summary += ' ' + failed.length + ' failed. Only failed lines remain for review.';
        message(bulkResult, summary, failed.length ? 'error' : 'success');
      } catch (err) {
        message(bulkResult, 'Batch unconfirmed. ' + err.message + ' Your lines are still here.', 'error');
        return;
      } finally {
        setBusy(bulk, false);
      }
      if (done) window.UI.refreshStats();
    });

    return root;
  }

  return {
    render: function() {
      if (!view) view = build();
      return view;
    }
  };
})();
