window.KnowledgeGraphView = {
  _request: 0,
  _view: { rotX: -0.45, rotY: 0.65, zoom: 560 },

  render: function() {
    this._nodes = [];
    this._edges = [];
    this._selectedNode = null;
    this._filteredIds = null;
    this._canvasBound = false;
    this._dragging = false;

    var view = document.createElement('div');
    view.id = 'knowledge-graph-view';
    view.innerHTML = `
      <h2 class="page-title">Knowledge graph</h2>
      <p class="muted">In Community, this view reads the separate JSONL graph. For notes saved in SQLite, check <a href="#entities">Entities</a> or <a href="#search">Recall</a>.</p>
      <p id="kg-stats" class="muted" role="status" style="overflow-wrap:anywhere">Loading graph…</p>
      <div id="kg-empty" class="panel" hidden>
        This graph has no nodes. Saved notes can still appear in <a href="#search">Recall</a>.
      </div>
      <button id="kg-retry" class="btn" hidden>Retry</button>
      <div id="kg-controls" hidden style="display:flex;flex-wrap:wrap;gap:16px;margin:20px 0">
        <label style="flex:1 1 240px;min-width:0">Filter nodes
          <input id="kg-search" type="search" class="field" autocomplete="off" spellcheck="false"
            placeholder="Label, type, alias or ID" style="display:block;width:100%;margin-top:6px">
        </label>
        <label style="flex:1 1 240px;min-width:0">Inspect node
          <select id="kg-select" class="field" style="display:block;width:100%;margin-top:6px"></select>
        </label>
      </div>
      <section id="kg-detail" hidden class="panel" style="margin-bottom:16px;overflow-wrap:anywhere">
        <div id="kg-info" aria-live="polite"></div>
        <button id="kg-close" class="btn" style="margin-top:12px">Close details</button>
      </section>
      <div id="kg-graph" class="panel" hidden style="padding:0;overflow:hidden">
        <canvas id="kg-canvas" role="img" aria-label="3D knowledge graph. Use Inspect node for details."
          style="display:block;width:100%;height:clamp(260px,55vw,500px);cursor:grab;touch-action:pan-y"></canvas>
        <svg id="kg-svg" role="img" aria-label="Knowledge graph. Use Inspect node for details."
          style="display:none;width:100%;height:clamp(260px,55vw,500px)">
          <g id="kg-edges"></g><g id="kg-nodes"></g>
        </svg>
        <div id="kg-help" class="muted" style="padding:12px 16px;font-size:var(--text-sm)">
          Drag to rotate or scroll to zoom. Press Enter in the filter to inspect the first match.
        </div>
      </div>`;

    var search = view.querySelector('#kg-search');
    var select = view.querySelector('#kg-select');
    search.addEventListener('input', () => this.filterNodes(search.value));
    search.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.isComposing && !select.disabled) {
        this.selectNode(select.options[1].value);
        select.focus();
      }
    });
    select.addEventListener('change', () => this.selectNode(select.value));
    view.querySelector('#kg-close').addEventListener('click', () => {
      this.deselectNode();
      select.focus();
    });
    view.querySelector('#kg-retry').addEventListener('click', () => this.load());
    view.querySelector('#kg-svg').addEventListener('click', () => this.deselectNode());
    return view;
  },

  unmount: function() {
    this._request++;
    if (this._resize) this._resize.disconnect();
  },

  load: async function() {
    var request = ++this._request;
    var status = document.getElementById('kg-stats');
    var retry = document.getElementById('kg-retry');
    retry.hidden = true;
    status.textContent = 'Loading graph…';
    try {
      var [nodes, edges] = await Promise.all([
        window.API.get('/api/graph/nodes'),
        window.API.get('/api/graph/edges')
      ]);
      if (request !== this._request || !status.isConnected) return;
      if (nodes.error || edges.error || !Array.isArray(nodes.nodes) || !Array.isArray(edges.edges) ||
          nodes.nodes.some(node => !node || !node.id) || edges.edges.some(edge => !edge)) {
        throw new Error('Graph data unavailable.');
      }
      this._nodes = nodes.nodes;
      this._edges = edges.edges;
    } catch (error) {
      if (request !== this._request || !status.isConnected) return;
      status.textContent = 'Could not load the graph. ' + error.message;
      retry.hidden = false;
      return;
    }
    if (!this._nodes.length) {
      status.textContent = '0 nodes';
      document.getElementById('kg-empty').hidden = false;
      return;
    }

    document.getElementById('kg-controls').hidden = false;
    this.filterNodes('');
    if (window.ResizeObserver) {
      this._resize = new ResizeObserver(() => {
        if (request === this._request) this.renderGraph();
      });
      this._resize.observe(document.getElementById('kg-graph'));
    }
  },

  filterNodes: function(query) {
    var q = query.trim().toLowerCase();
    var select = document.getElementById('kg-select');
    var options = document.createDocumentFragment();
    var matches = this._nodes.filter(node =>
      !q || [node.label, node.type, node.id, node.aliases].some(value =>
        String(value || '').toLowerCase().includes(q)
      )
    );
    this._filteredIds = q ? Object.create(null) : null;
    options.appendChild(new Option(matches.length ? 'Choose a node' : 'No matching nodes', ''));
    matches.forEach(node => {
      if (q) this._filteredIds[node.id] = true;
      var label = [node.label, node.type, node.id].filter(Boolean).join(' · ');
      options.appendChild(new Option(label, node.id));
    });
    select.replaceChildren(options);
    select.disabled = !matches.length;

    var count = matches.length;
    var total = this._nodes.length;
    var edges = this._edges.length;
    var prefix = q ? count + ' of ' : '';
    document.getElementById('kg-stats').textContent = count
      ? prefix + total + (total === 1 ? ' node' : ' nodes') + ' · ' + edges + (edges === 1 ? ' edge' : ' edges') + ' total'
      : 'No matching nodes. Try another filter or clear the search.';
    document.getElementById('kg-graph').hidden = !count;
    if (this._selectedNode && (!q || this._filteredIds[this._selectedNode])) {
      select.value = this._selectedNode;
      this.renderGraph();
    } else {
      this.deselectNode();
    }
  },

  getNodeColor: function(type) {
    var map = {
      actor: '#58A6FF',
      cve: '#F85149',
      tool: '#A371F7',
      campaign: '#D29922'
    };
    return Object.hasOwn(map, type) ? map[type] : '#8B949E';
  },

  getNodeRadius: function(node) {
    var confidence = Number.isFinite(node.confidence) ? node.confidence : 0.5;
    return 7 + 7 * Math.max(0, Math.min(confidence, 1));
  },

  getProjectedNode: function(node, w, h) {
    var rx = this._view.rotX;
    var ry = this._view.rotY;
    var x = node.x3 || 0;
    var y = node.y3 || 0;
    var z = node.z3 || 0;

    var cosY = Math.cos(ry);
    var sinY = Math.sin(ry);
    var x1 = x * cosY - z * sinY;
    var z1 = x * sinY + z * cosY;

    var cosX = Math.cos(rx);
    var sinX = Math.sin(rx);
    var y1 = y * cosX - z1 * sinX;
    var z2 = y * sinX + z1 * cosX;

    var zoom = this._view.zoom;
    var scale = zoom / (zoom + z2 + 260);
    scale = Math.max(0.25, Math.min(2.2, scale));

    var fit = Math.min(1, Math.min(w, h) / 500);
    return {
      x: w / 2 + x1 * scale * fit,
      y: h / 2 + y1 * scale * fit,
      z: z2,
      scale: scale
    };
  },

  init3DPositions: function() {
    var count = Math.max(this._nodes.length, 1);
    var radius = count === 1 ? 0 : 230;
    this._nodes.forEach(function(n, i) {
      if (n.x3 !== undefined && n.y3 !== undefined && n.z3 !== undefined) return;
      var t = count === 1 ? 0 : i / (count - 1);
      var inclination = Math.acos(1 - 2 * t);
      var azimuth = i * Math.PI * (3 - Math.sqrt(5));
      n.x3 = radius * Math.sin(inclination) * Math.cos(azimuth);
      n.y3 = radius * Math.sin(inclination) * Math.sin(azimuth);
      n.z3 = radius * Math.cos(inclination);
    });
  },

  bindCanvasControls: function(canvas) {
    if (this._canvasBound || !canvas) return;
    var self = this;
    this._canvasBound = true;

    canvas.addEventListener('pointerdown', function(e) {
      self._dragging = true;
      self._dragMoved = false;
      self._lastPointer = { x: e.clientX, y: e.clientY };
      canvas.style.cursor = 'grabbing';
      canvas.setPointerCapture(e.pointerId);
    });

    canvas.addEventListener('pointermove', function(e) {
      if (!self._dragging || !self._lastPointer) return;
      var dx = e.clientX - self._lastPointer.x;
      var dy = e.clientY - self._lastPointer.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) self._dragMoved = true;
      self._view.rotY += dx * 0.006;
      self._view.rotX += dy * 0.006;
      self._view.rotX = Math.max(-1.45, Math.min(1.45, self._view.rotX));
      self._lastPointer = { x: e.clientX, y: e.clientY };
      self.renderGraph();
    });

    canvas.addEventListener('pointerup', function(e) {
      canvas.style.cursor = 'grab';
      self._dragging = false;
      self._lastPointer = null;
      try { canvas.releasePointerCapture(e.pointerId); } catch (err) {}
      if (self._dragMoved) return;
      self.pickCanvasNode(e);
    });

    canvas.addEventListener('pointercancel', function() {
      canvas.style.cursor = 'grab';
      self._dragging = false;
      self._lastPointer = null;
    });

    canvas.addEventListener('wheel', function(e) {
      if (e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      self._view.zoom += e.deltaY * -0.45;
      self._view.zoom = Math.max(240, Math.min(1200, self._view.zoom));
      self.renderGraph();
    }, { passive: false });
  },

  pickCanvasNode: function(e) {
    var canvas = document.getElementById('kg-canvas');
    if (!canvas) return;
    var rect = canvas.getBoundingClientRect();
    var px = e.clientX - rect.left;
    var py = e.clientY - rect.top;
    var best = null;
    var bestDist = Infinity;
    var self = this;
    this._nodes.forEach(function(n) {
      if (self._filteredIds && !self._filteredIds[n.id]) return;
      var p = self.getProjectedNode(n, rect.width, rect.height);
      var radius = self.getNodeRadius(n) * p.scale;
      var dist = Math.hypot(px - p.x, py - p.y);
      if (dist < Math.max(12, radius + 4) && dist < bestDist) {
        best = n;
        bestDist = dist;
      }
    });
    if (best) this.selectNode(best.id);
    else this.deselectNode();
  },

  renderCanvasGraph: function() {
    var canvas = document.getElementById('kg-canvas');
    var ctx = canvas && canvas.getContext && canvas.getContext('2d');
    if (!ctx) return false;

    this.init3DPositions();
    this.bindCanvasControls(canvas);

    var rect = canvas.getBoundingClientRect();
    var w = rect.width || 960;
    var h = rect.height;
    var dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr)) canvas.width = Math.round(w * dpr);
    if (canvas.height !== Math.round(h * dpr)) canvas.height = Math.round(h * dpr);

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    var bg = ctx.createRadialGradient(w / 2, h / 2, 20, w / 2, h / 2, Math.max(w, h) / 1.2);
    bg.addColorStop(0, '#182b42');
    bg.addColorStop(1, '#0c1320');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    var self = this;
    var projected = Object.create(null);
    this._nodes.forEach(function(n) {
      projected[n.id] = self.getProjectedNode(n, w, h);
    });

    this._edges.forEach(function(e) {
      var s = projected[e.source];
      var t = projected[e.target];
      if (!s || !t) return;
      var visible = !self._filteredIds || (self._filteredIds[e.source] && self._filteredIds[e.target]);
      var edgeColor = '141,162,186';
      if (e.relationship === 'uses') edgeColor = '163,113,247';
      else if (e.relationship === 'targets') edgeColor = '248,81,73';
      else if (e.relationship === 'related_to') edgeColor = '88,166,255';
      else if (e.relationship === 'attributed_to') edgeColor = '210,153,34';
      ctx.strokeStyle = 'rgba(' + edgeColor + ',' + (visible ? 0.72 : 0.08) + ')';
      ctx.lineWidth = visible ? 1.2 : 0.6;
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(t.x, t.y);
      ctx.stroke();
    });

    var sortedNodes = this._nodes.slice().sort(function(a, b) {
      return projected[b.id].z - projected[a.id].z;
    });

    var labels = [];
    sortedNodes.forEach(function(n) {
      var p = projected[n.id];
      var visible = !self._filteredIds || !!self._filteredIds[n.id];
      var selected = self._selectedNode === n.id;
      var radius = self.getNodeRadius(n) * p.scale;
      var color = self.getNodeColor(n.type);

      ctx.globalAlpha = visible ? 1 : 0.16;
      ctx.beginPath();
      ctx.arc(p.x, p.y, radius, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = selected ? 3 : 1;
      ctx.strokeStyle = selected ? '#00FFA3' : 'rgba(255,255,255,0.18)';
      ctx.stroke();

      if (selected) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, radius + 8, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(0,255,163,0.28)';
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      if (selected || (visible && p.scale > 0.45)) {
        var text = n.label || n.id;
        var label = { text: text.length > 26 ? text.slice(0, 25) + '…' : text, selected: selected,
          x: p.x, y: p.y + radius + 15 };
        if (selected) labels.unshift(label);
        else labels.push(label);
      }
      ctx.globalAlpha = 1;
    });

    // Prioritize the selected node and keep visible names from overlapping.
    // The inspector lists every match, including those without a canvas label.
    var placed = [];
    ctx.font = '12px JetBrains Mono, monospace';
    ctx.textAlign = 'center';
    ctx.lineWidth = 3;
    ctx.strokeStyle = '#0c1320';
    labels.forEach(label => {
      if (placed.length >= Math.min(w, h) / 18) return;
      label.half = Math.min(w / 2, ctx.measureText(label.text).width / 2 + 4);
      label.x = Math.max(label.half, Math.min(w - label.half, label.x));
      if (placed.some(other => Math.abs(other.x - label.x) < other.half + label.half &&
        Math.abs(other.y - label.y) < 16)) return;
      placed.push(label);
      ctx.fillStyle = label.selected ? '#53edba' : '#ecf1f8';
      ctx.strokeText(label.text, label.x, label.y, w);
      ctx.fillText(label.text, label.x, label.y, w);
    });

    return true;
  },

  renderGraph: function() {
    var graph = document.getElementById('kg-graph');
    if (!graph || graph.hidden || this.renderCanvasGraph()) return;

    var svg = document.getElementById('kg-svg');
    document.getElementById('kg-canvas').style.display = 'none';
    document.getElementById('kg-help').hidden = true;
    svg.style.display = 'block';

    var w = svg.clientWidth || 800;
    var h = svg.clientHeight || 500;

    var edgeGroup = document.getElementById('kg-edges');
    var nodeGroup = document.getElementById('kg-nodes');
    if (!edgeGroup || !nodeGroup) return;

    edgeGroup.innerHTML = '';
    nodeGroup.innerHTML = '';

    var nodes = this._nodes;
    var edges = this._edges;

    if (nodes.length === 0) return;

    this.init3DPositions();
    var self = this;
    var nodeMap = Object.create(null);
    nodes.forEach(function(n) {
      var point = self.getProjectedNode(n, w, h);
      n.x = point.x;
      n.y = point.y;
      nodeMap[n.id] = n;
    });

    // Render edges
    edges.forEach(function(e) {
      var source = nodeMap[e.source];
      var target = nodeMap[e.target];
      if (!source || !target) return;

      // Highlight if filtering
      var visible = true;
      if (self._filteredIds) {
        visible = self._filteredIds[e.source] && self._filteredIds[e.target];
      }

      var line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      line.setAttribute('x1', source.x);
      line.setAttribute('y1', source.y);
      line.setAttribute('x2', target.x);
      line.setAttribute('y2', target.y);
      var edgeColor = 'var(--border,#30363D)';
      if (e.relationship === 'uses') edgeColor = '#A371F7';
      else if (e.relationship === 'targets') edgeColor = '#F85149';
      else if (e.relationship === 'related_to') edgeColor = '#58A6FF';
      else if (e.relationship === 'attributed_to') edgeColor = '#D29922';
      line.style.cssText = 'stroke:' + edgeColor + ';stroke-width:1.5;stroke-opacity:' + (visible ? '0.6' : '0.08') + ';';
      line.setAttribute('data-edge', 'true');
      edgeGroup.appendChild(line);
    });

    // Render nodes
    nodes.forEach(function(n) {
      var g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      g.setAttribute('data-node-id', n.id);
      g.style.cursor = 'pointer';

      var visible = true;
      if (self._filteredIds) {
        visible = !!self._filteredIds[n.id];
      }

      var r = self.getNodeRadius(n);

      var circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      circle.setAttribute('cx', n.x);
      circle.setAttribute('cy', n.y);
      circle.setAttribute('r', r);
      var color = self.getNodeColor(n.type);
      circle.setAttribute('fill', color);
      var selected = self._selectedNode === n.id;
      circle.setAttribute('stroke', selected ? 'var(--fg-accent)' : 'rgba(255,255,255,0.15)');
      circle.setAttribute('stroke-width', selected ? '3' : '1');
      circle.style.cssText = 'transition:fill 120ms;opacity:' + (visible ? '0.9' : '0.12') + ';';
      g.appendChild(circle);

      // Label
      var label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
      label.setAttribute('x', n.x);
      label.setAttribute('y', n.y + r + 12);
      label.setAttribute('text-anchor', 'middle');
      label.setAttribute('fill', 'var(--fg-2,#8B949E)');
      label.setAttribute('font-size', '10');
      label.setAttribute('font-family', 'var(--font-mono)');
      label.textContent = n.label || n.id;
      label.style.cssText = 'pointer-events:none;opacity:' + (visible ? '0.85' : '0');
      g.appendChild(label);

      // Click handler
      g.addEventListener('click', function(e) {
        e.stopPropagation();
        self.selectNode(n.id);
      });

      nodeGroup.appendChild(g);
    });
  },

  selectNode: function(nodeId) {
    if (!nodeId) return this.deselectNode();
    var node = this._nodes.find(item => item.id === nodeId);
    if (!node || (this._filteredIds && !this._filteredIds[node.id])) return;

    this._selectedNode = node.id;
    document.getElementById('kg-select').value = node.id;
    document.getElementById('kg-detail').hidden = false;
    var info = document.getElementById('kg-info');
    var title = document.createElement('h3');
    title.style.margin = '0 0 8px';
    title.textContent = node.label || node.id;
    info.replaceChildren(title);

    function row(name, value) {
      if (!value) return;
      var line = document.createElement('div');
      var label = document.createElement('span');
      label.className = 'muted';
      label.textContent = name + ' · ';
      line.append(label, String(value));
      info.appendChild(line);
    }

    row('ID', node.id);
    row('Type', node.type);
    if (Number.isFinite(node.confidence)) row('Confidence', Math.round(node.confidence * 100) + '%');
    row('Tier', node.tier);
    if (Array.isArray(node.aliases)) row('Aliases', node.aliases.join(', '));
    row('Created', node.created_at);
    this.renderGraph();
  },

  deselectNode: function() {
    this._selectedNode = null;
    document.getElementById('kg-detail').hidden = true;
    document.getElementById('kg-select').value = '';
    this.renderGraph();
  }
};
