(function() {
  'use strict';

  function field(tag, className, text) {
    var node = document.createElement(tag);
    node.className = className;
    if (typeof text === 'string') node.textContent = text;
    return node;
  }

  function entityName(entity) {
    if (typeof entity === 'string') return entity;
    return entity && (entity.name || entity.value || entity.label);
  }

  function addMarking(node, marking) {
    if (typeof marking !== 'string' || !marking.trim()) return;
    var label = marking.trim().toUpperCase().replace(/^TLP:\s*/, '');
    node.appendChild(field('span', 'note-tlp', 'TLP:' + label));
  }

  function noteCard(note, onSearch) {
    var card = field('article', 'panel search-card');
    var meta = field('div', 'search-meta');
    if (note.tier) {
      var tier = field('span', 'note-tier', 'Tier ' + note.tier);
      tier.dataset.tier = note.tier;
      meta.appendChild(tier);
    }
    if (note.domain) meta.appendChild(field('span', 'note-domain', note.domain));
    addMarking(meta, note.tlp);
    if (note.superseded) meta.appendChild(field('strong', 'search-warning', 'Superseded'));
    if (note.created_at) {
      // The note constructor stores UTC without an offset. Preserve explicit offsets on imports.
      var created = new Date(/T[\d:.]+$/.test(note.created_at) ? note.created_at + 'Z' : note.created_at);
      var time = field('time', '', note.created_at);
      if (Number.isFinite(created.getTime())) {
        time.dateTime = created.toISOString();
        time.textContent = created.toLocaleString();
      }
      meta.appendChild(time);
    }
    if (Number.isFinite(note.confidence)) {
      meta.appendChild(field('span', '', 'Confidence ' + note.confidence.toFixed(2)));
    }
    card.appendChild(meta);

    if (note.truncated) meta.appendChild(field('span', '', 'Preview'));
    if (note.source_ref) card.appendChild(field('h3', 'note-source', note.source_ref));
    card.appendChild(field('p', 'search-body', note.content + (note.truncated ? '…' : '')));
    if (Array.isArray(note.entities)) {
      var entities = field('div', 'search-entities');
      var labels = new Set(note.entities.map(entityName));
      labels.forEach(function(label) {
        if (typeof label !== 'string' || !label.trim()) return;
        var button = field('button', 'search-entity', label);
        button.type = 'button';
        button.setAttribute('aria-label', 'Search for ' + label);
        button.addEventListener('click', function() { onSearch(label); });
        entities.appendChild(button);
      });
      if (entities.childElementCount) card.appendChild(entities);
    }
    if (note.id) card.appendChild(field('div', 'search-id mono', 'Note ' + note.id));
    return card;
  }

  function sourceReview(card, data) {
    var report = data.citation_verification || {};
    var unknown = Array.isArray(report.unknown_ids) ? report.unknown_ids : [];
    var cited = Array.isArray(report.cited_ids) ? report.cited_ids : [];
    var invalid = report.status === 'invalid' || unknown.length > 0;
    var message = 'Citation IDs have not been checked.';
    if (invalid) message = 'Some citation IDs do not match the retrieved notes.';
    else if (report.status === 'verified') message = 'Citation IDs match the retrieved notes.';
    else if (report.status === 'uncited') message = 'The answer contains no citations.';
    var review = field('div', 'source-review');
    review.appendChild(field('div', invalid ? 'search-warning' : '', message + ' Claims remain unverified.'));
    if (unknown.length) {
      review.appendChild(field('div', 'search-warning mono', 'Unknown IDs · ' + unknown.join(', ')));
    }

    var sources = Array.isArray(data.sources) ? data.sources.filter(function(source) {
      return source && source.note_id;
    }) : [];
    if (sources.length) {
      var details = field('details', '');
      details.appendChild(field('summary', '', 'Review sources (' + sources.length + ')'));
      sources.forEach(function(source) {
        var entry = field('div', 'source-entry');
        var meta = field('div', 'search-meta');
        meta.appendChild(field('span', 'mono', source.note_id));
        addMarking(meta, source.tlp);
        if (cited.indexOf(source.note_id) !== -1) meta.appendChild(field('strong', '', 'Cited'));
        if (Number.isInteger(source.quote_start) && Number.isInteger(source.quote_end)) {
          meta.appendChild(field('span', '', 'Character offsets ' + source.quote_start + '–' + source.quote_end));
        }
        entry.appendChild(meta);
        if (source.source_ref) entry.appendChild(field('strong', '', source.source_ref));
        if (source.quote) entry.appendChild(field('blockquote', 'search-body', source.quote));
        details.appendChild(entry);
      });
      review.appendChild(details);
    }
    card.appendChild(review);
  }

  function synthesisCard(data) {
    var result = data.synthesis;
    var card = field('article', 'panel search-card');
    var titles = { direct_answer: 'Direct answer', synthesized_brief: 'Brief', timeline_analysis: 'Timeline', relationship_map: 'Relationship map' };
    var title = result.answer ? titles.direct_answer : result.summary ? titles.synthesized_brief :
      result.timeline ? titles.timeline_analysis : result.relationships ? titles.relationship_map : titles[data.format] || 'Synthesis';
    var header = field('div', 'search-meta');
    header.appendChild(field('h3', '', title));
    addMarking(header, data.tlp);
    card.appendChild(header);
    var content = result.answer || result.summary || result.content;
    if (typeof content === 'string' && content.trim()) {
      card.appendChild(field('p', 'search-body', content));
    }

    function section(label, items, describe) {
      if (!Array.isArray(items)) return;
      var list = field('ul', 'search-list');
      items.forEach(function(item) {
        var line = typeof item === 'string' ? item : item && describe(item);
        if (typeof line === 'string' && line.trim()) list.appendChild(field('li', '', line));
      });
      if (list.childElementCount) card.append(field('h4', '', label), list);
    }

    section('Themes', result.themes, function(item) {
      return [item.name, item.evidence].filter(Boolean).join(' — ');
    });
    section('Events', result.timeline, function(item) {
      return [item.date, item.event].filter(Boolean).join(' — ');
    });
    section('Entities', result.entities, function(item) {
      return [entityName(item), item.type].filter(Boolean).join(' · ');
    });
    section('Relationships', result.relationships, function(item) {
      return [item.from, item.type, item.to].filter(Boolean).join(' → ');
    });
    if (card.childElementCount === 1) {
      var message = typeof result.error === 'string' ? result.error : 'No answer returned.';
      card.appendChild(field('p', 'muted', message + ' Try a different question or search the notes in Recall.'));
    }
    // Only the independent retrieval set belongs in the source review.
    sourceReview(card, data);
    return card;
  }

  window.ResultCardComponent = { render: noteCard, synthesis: synthesisCard };
})();
