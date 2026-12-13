(function() {
  'use strict';

  var pendingKey;
  var tabKey = '';

  function getApiKey() {
    if (tabKey) return tabKey;
    try {
      return localStorage.getItem('zettelforgeApiKey') || '';
    } catch {
      return '';
    }
  }

  function setApiKey(key, persist = true) {
    if (key) {
      tabKey = key;
      try {
        if (persist) localStorage.setItem('zettelforgeApiKey', key);
        else localStorage.removeItem('zettelforgeApiKey');
      } catch {
        window.ToastComponent.show('Using the key in this tab. Browser storage could not be updated.', 'warning');
      }
    }
  }

  function headers(extra) {
    var out = extra ? Object.assign({}, extra) : {};
    var key = getApiKey();
    if (key) out['X-API-Key'] = key;
    return out;
  }

  // Dashboard requests can all receive a 401 at once. Share one prompt.
  function promptForApiKey() {
    if (pendingKey) return pendingKey;
    pendingKey = new Promise(function(resolve) {
      var dialog = document.createElement('dialog');
      dialog.className = 'panel key-dialog';
      dialog.setAttribute('aria-labelledby', 'key-title');
      dialog.innerHTML = `
        <form method="dialog">
          <h2 id="key-title">Connect to ZettelForge</h2>
          <label>Web API key
            <input class="field" type="password" required autocomplete="off" autofocus>
          </label>
          <label><input type="checkbox"> Remember on this browser</label>
          <div><button class="btn" type="button">Cancel</button>
          <button class="btn btn-primary" value="connect">Connect</button></div>
        </form>`;
      var input = dialog.querySelector('[type="password"]');
      dialog.querySelector('button[type="button"]').addEventListener('click', () => dialog.close());
      dialog.querySelector('form').addEventListener('submit', function(event) {
        event.preventDefault();
        if (input.value.trim()) dialog.close('connect');
      });
      dialog.addEventListener('close', function() {
        var key = dialog.returnValue === 'connect' ? input.value.trim() : '';
        if (key) setApiKey(key, dialog.querySelector('[type="checkbox"]').checked);
        dialog.remove();
        pendingKey = null;
        resolve(key);
      });
      document.body.appendChild(dialog);
      dialog.showModal();
    });
    return pendingKey;
  }

  function parseError(status, payload) {
    if (Array.isArray(payload?.detail)) {
      return payload.detail.map(function(issue) {
        var field = (issue.loc || []).slice(1).join('.');
        return [field, issue.msg].filter(Boolean).join(' — ');
      }).join(' · ');
    }
    if (payload && payload.detail) return payload.detail;
    if (payload && payload.error) return payload.error;
    if (payload && payload.message) return payload.message;
    return 'HTTP ' + status;
  }

  function request(method, path, body, retried) {
    var opts = {
      method: method,
      headers: headers(body === undefined ? {} : { 'Content-Type': 'application/json' })
    };
    if (body !== undefined) {
      opts.body = JSON.stringify(body);
    }

    return fetch(path, opts).then(function(resp) {
      var contentType = resp.headers.get('content-type') || '';
      var parse = contentType.indexOf('application/json') !== -1 ? resp.json() : resp.text();
      return parse.then(async function(payload) {
        if (resp.ok) return payload;
        if (!retried && resp.status === 401) {
          var key = getApiKey();
          if (!key || key === opts.headers['X-API-Key']) key = await promptForApiKey();
          if (key) return request(method, path, body, true);
        }
        throw new Error(parseError(resp.status, payload));
      });
    });
  }

  window.API = {
    getApiKey: getApiKey,
    setApiKey: setApiKey,
    headers: headers,
    get: function(path) {
      return request('GET', path);
    },
    post: function(path, body) {
      return request('POST', path, body);
    },
    put: function(path, body) {
      return request('PUT', path, body);
    },
    del: function(path) {
      return request('DELETE', path);
    }
  };
})();
