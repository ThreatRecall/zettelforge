// A table of API records. The first column toggles an inline detail row.
// Column values, raw JSON and API error messages are always plain text.
window.RecordTable = {
  create: function(options) {
    var element = document.createElement('div');
    element.className = 'record-table';
    var table = document.createElement('table');
    table.id = options.id + '-table';
    table.setAttribute('aria-label', options.label);
    var head = table.createTHead().insertRow();
    var body = table.createTBody();
    body.id = options.id + '-body';
    element.appendChild(table);

    options.columns.forEach(function(column) {
      var th = document.createElement('th');
      th.scope = 'col';
      if (options.onSort) {
        var button = document.createElement('button');
        button.type = 'button';
        button.textContent = column.label;
        button.setAttribute('aria-label', column.label);
        button.addEventListener('click', function() {
          var ascending = th.getAttribute('aria-sort') !== 'ascending';
          Array.from(head.cells).forEach(function(cell) { cell.removeAttribute('aria-sort'); });
          th.setAttribute('aria-sort', ascending ? 'ascending' : 'descending');
          options.onSort(column, ascending);
        });
        th.appendChild(button);
      } else {
        th.textContent = column.label;
      }
      head.appendChild(th);
    });

    function message(text, retry) {
      body.replaceChildren();
      var cell = body.insertRow().insertCell();
      cell.colSpan = head.querySelectorAll('th:not([hidden])').length;
      cell.className = 'record-message';
      var status = document.createElement('span');
      status.setAttribute('role', retry ? 'alert' : 'status');
      status.textContent = text;
      cell.appendChild(status);
      if (retry) {
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn';
        button.textContent = 'Try again';
        button.addEventListener('click', retry);
        cell.appendChild(button);
      }
    }

    function toggle(row, button, record) {
      var expanded = body.querySelector('button[aria-expanded="true"]');
      if (expanded) {
        expanded.setAttribute('aria-expanded', 'false');
        expanded.removeAttribute('aria-controls');
        body.querySelector('.record-detail').remove();
        if (expanded === button) return;
      }

      var detail = document.createElement('tr');
      detail.className = 'record-detail';
      detail.id = options.id + '-detail';
      button.setAttribute('aria-expanded', 'true');
      button.setAttribute('aria-controls', detail.id);
      var cell = detail.insertCell();
      cell.colSpan = row.cells.length;
      var actions = document.createElement('div');
      actions.className = 'record-actions';
      if (options.actions) options.actions(record, actions);
      var close = document.createElement('button');
      close.type = 'button';
      close.id = options.id + '-detail-close';
      close.className = 'btn';
      close.textContent = 'Close details';
      close.addEventListener('click', function() {
        toggle(row, button, record);
        button.focus();
      });
      actions.appendChild(close);
      cell.appendChild(actions);
      var json = document.createElement('pre');
      json.tabIndex = 0;
      json.textContent = JSON.stringify(record, null, 2);
      cell.appendChild(json);
      detail.addEventListener('keydown', function(event) {
        if (event.key === 'Escape') close.click();
      });
      row.after(detail);
    }

    function rows(records, emptyText) {
      // Some backends omit optional metadata for the entire index.
      options.columns.forEach(function(column, i) {
        head.cells[i].hidden = !!column.available && !column.available();
      });
      if (!records.length) return message(emptyText);
      var fragment = document.createDocumentFragment();
      records.forEach(function(record) {
        var row = document.createElement('tr');
        row.className = 'record-row';
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'record-toggle';
        button.setAttribute('aria-expanded', 'false');
        options.columns.forEach(function(column, i) {
          if (head.cells[i].hidden) return;
          var cell = row.insertCell();
          cell.dataset.label = column.label;
          var value = column.value(record);
          var text = value == null || value === '' ? '—' : String(value);
          if (i === 0) {
            button.textContent = text;
            button.setAttribute('aria-label', text);
            cell.appendChild(button);
          } else {
            cell.textContent = text;
            if (column.color) cell.style.color = column.color(record);
          }
        });
        row.addEventListener('click', function() { toggle(row, button, record); });
        button.addEventListener('keydown', function(event) {
          if (event.key === 'Escape' && button.getAttribute('aria-expanded') === 'true') button.click();
        });
        fragment.appendChild(row);
      });
      body.replaceChildren(fragment);
    }

    return {
      element: element,
      rows: rows,
      message: message,
      busy: function() { return element.contains(document.activeElement) || !!body.querySelector('.record-detail'); }
    };
  }
};
