// Run with Node 20+, Playwright and Chromium: node --test tests/web_ui.test.cjs
// Set CHROME_PATH to use an existing browser. All HTTP requests are intercepted.
const { test, before, after } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const base = 'http://localhost:8088';
const sampleStats = {
  version: '2.12.0', edition: 'community', edition_name: 'Community', total_notes: 4827,
  entity_index: { actor: { unique_entities: 422 }, cve: { unique_entities: 372 }, tool: { unique_entities: 168 },
    ipv4: { unique_entities: 145 }, campaign: { unique_entities: 96 }, domain: { unique_entities: 61 } }
};
const data = {
  '/api/stats': sampleStats,
  '/api/health': { status: 'ok', storage_backend: 'sqlite', graph_edge_count: 3610, enrichment_queue_depth: 0, queue_status: 'idle',
    llm_provider: 'ollama', llm_model: 'qwen3:8b', embedding_provider: 'fastembed', embedding_model: 'BAAI/bge-base-en-v1.5' },
  '/api/telemetry': { queries_today: 136, recall_count: 112, synthesis_count: 24, avg_latency_ms: 182,
    top_intents: { temporal: 26, factual: 67, relational: 19 } },
  '/api/history': [{query:'Report review', event_type: 'recall', timestamp: Date.now() / 1000, result_count: 1, duration_ms: 48}],
  '/api/recall': { results: [{ id: 'note-101', tier: 'B', source_ref: 'Analyst review', content: 'Evidence from the morning review.', tlp: 'GREEN', domain: 'cti', entities: ['Example'], confidence: 0.87 }], latency_ms: 34 },
  '/api/synthesize': { synthesis: { answer: 'Example answer' }, format: 'direct_answer', citation_verification: { status: 'invalid', unknown_ids: ['missing-id'] }, sources: [{ note_id: 'note-101', quote: 'Morning review excerpt' }] },
  '/api/entities': { entities: [{id: 'actor:Example', name: 'Example', type: 'actor', confidence: null, note_count: 2, tier: 'b'}], total: 1 },
  '/api/logs': {logs: [{level: 'INFO', event: 'Service ready', logger: 'app'}]},
  '/api/remember': {status: 'created', note_id: 'note-102'},
  '/api/ingest': {succeeded: 1, failed: 1, total: 2, results: [{success:true, note_id: 'note-103', status: 'created'}, {success:false, status:'error', error:'Try again'}]},
  '/api/graph/nodes': {nodes: [{id:'actor:Example',label:'Example',type:'actor'}]},
  '/api/graph/edges': {edges: []},
  '/api/config': {backend:'sqlite', retrieval:{default_k:10}, llm:{provider:'ollama',model:'example-model'}, governance:{enabled:true}},
  '/api/config/meta': {restart_required_fields: ['llm.provider']}
};

let browser;
before(async () => { browser = await chromium.launch({ executablePath: process.env.CHROME_PATH }); });
after(async () => { await browser.close(); });

async function setup(t) {
  const root = path.join(__dirname, '..', 'web', 'ui');
  const page = await browser.newPage({locale:'en-US', viewport: {width: 1440, height: 990}});
  page.setDefaultTimeout(4000);
  const errors = [], calls = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== base) {
      errors.push('Unexpected external request to ' + url.origin);
      return route.abort();
    }
    const key = url.pathname;
    if (key.startsWith('/api/')) {
      calls.push([key, request.postDataJSON()]);
      if (!Object.hasOwn(data, key)) {
        errors.push('Unhandled endpoint ' + key);
        return route.fulfill({status: 404});
      }
      return route.fulfill({json: data[key]});
    }
    const file = key === '/' ? 'index.html' : key.slice(4);
    if ((key !== '/' && !key.startsWith('/ui/')) || !fs.existsSync(path.join(root, file))) {
      errors.push('Missing asset ' + file);
      return route.fulfill({status: 404});
    }
    return route.fulfill({path: path.join(root, file)});
  });
  t.after(async () => {
    await page.close();
    assert.deepEqual(errors, []);
  });
  await page.goto(base);
  await page.waitForSelector('#dash-grid[aria-busy=false]');
  return {page, calls};
}

test('dashboard loads once, handles partial failure, then refreshes in place', async t => {
  const {page, calls} = await setup(t);
  assert.equal(calls.filter(([key]) => key === '/api/stats').length, 1);
  assert.equal(await page.innerText('.metric-entities strong'), (1264).toLocaleString('en-US'));
  assert.match(await page.innerText('#dash-grid'), /Factual/i);
  await page.route('**/api/telemetry', route => route.fulfill({status: 500}), {times: 1});
  await page.click('#dash-refresh');
  await page.waitForSelector('#dash-error:not(:empty)');
  assert.equal(await page.innerText('.metric-logs strong'), '—');
  assert.equal(await page.innerText('.metric-graph strong'), '3,610');
  await page.click('#dash-refresh');
  await page.waitForSelector('#dash-grid[aria-busy=false]');
  assert.equal(await page.innerText('#dash-error'), '');
  assert.equal(await page.innerText('.metric-logs strong'), '136');
});

test('keyboard search, evidence review, stale results and draft restoration', async t => {
  const {page, calls} = await setup(t);
  await page.keyboard.press('/');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'dash-query');
  await page.keyboard.type('Report review');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.search-card');
  assert.equal(page.url(), base + '/#search');
  assert.deepEqual(calls.at(-1), ['/api/recall', {query:'Report review'}]);
  assert.equal(await page.isVisible('#remember-panel'), false);
  await page.click('[data-mode="synthesize"]');
  assert.equal(await page.isVisible('.search-card'), false);
  await page.click('#search-submit');
  await page.click('.source-review summary');
  assert.match(await page.innerText('.source-review'), /missing-id/);
  assert.match(await page.innerText('blockquote'), /Morning review excerpt/);
  await page.click('[data-mode="remember"]');
  await page.fill('#remember-textarea', 'Unsaved draft');
  await page.click('nav a[href="#history"]');
  await page.press('.record-toggle', 'Enter');
  await page.click('#history-rerun');
  await page.waitForSelector('.search-card');
  assert.equal(await page.inputValue('#search-input'), 'Report review');
  await page.click('[data-mode="remember"]');
  assert.equal(await page.inputValue('#remember-textarea'), 'Unsaved draft');
  assert.equal(await page.isVisible('#search-form'), false);
});

test('a failed note stays editable and partial bulk success keeps only failed lines', async t => {
  const {page, calls} = await setup(t);
  await page.click('#dash-add');
  await page.fill('#ingest-textarea', 'Unsent observation');
  await page.fill('#ingest-source-ref', 'Review log');
  await page.route('**/api/remember', route => route.fulfill({status: 422, json: {
    detail: [{loc:['body','content'], msg:'Too long', input:'Do not echo'}]
  }}), {times: 1});
  await page.click('#ingest-submit');
  await page.waitForSelector('#ingest-result[data-tone=error]');
  assert.match(await page.innerText('#ingest-result'), /Too long/);
  assert.doesNotMatch(await page.innerText('#ingest-result'), /Do not echo/);
  await page.click('nav a[href="#search"]');
  await page.waitForSelector('#search-input');
  await page.goBack();
  assert.equal(await page.inputValue('#ingest-textarea'), 'Unsent observation');
  await page.click('#ingest-submit');
  await page.waitForSelector('#ingest-result[data-tone=success]');
  assert.equal(calls.find(([key]) => key === '/api/remember')[1].source_ref, 'Review log');
  await page.fill('#ingest-bulk-textarea', 'First note\nSecond note');
  await page.click('#ingest-bulk-btn');
  await page.waitForSelector('#ingest-details[open]');
  assert.equal(await page.inputValue('#ingest-bulk-textarea'), 'Second note');
});

test('mobile disclosure, keyboard details, graph inspection and settings filter', async t => {
  const {page} = await setup(t);
  await page.setViewportSize({width:320,height:720});
  await page.click('.sidebar-toggle');
  await page.waitForSelector('nav');
  await page.press('nav a[href="#search"]', 'Escape');
  assert.equal(await page.evaluate(() => document.activeElement.className), 'btn sidebar-toggle');
  for (const [route, selector] of Object.entries({
    entities: '#entities-body .record-toggle', 'knowledge-graph': '#kg-search',
    logs: '#logs-body .record-toggle', configuration: '#config-filter', dashboard: '#dash-grid[aria-busy=false]'
  })) {
    await page.click('.sidebar-toggle');
    await page.click('nav a[href="#' + route + '"]');
    await page.waitForSelector(selector);
    assert.equal(await page.isVisible('nav'), false);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
    if (route === 'entities') {
      await page.press(selector, 'Enter');
      await page.press('#entities-detail-close', 'Escape');
      assert.equal(await page.getAttribute(selector,'aria-expanded'), 'false');
    } else if (route === 'knowledge-graph') {
      await page.fill(selector, 'Example');
      await page.press(selector, 'Enter');
      assert.match(await page.innerText('#kg-detail'), /actor:Example/);
    } else if (route === 'configuration') {
      await page.fill(selector, 'default_k');
      assert.equal(await page.locator('.config-row:visible').count(), 1);
      assert.equal(await page.getByLabel('retrieval.default_k').inputValue(), '10');
    }
  }
});

test('the editors clear drafts only after the first confirmed write', async t => {
  const {page} = await setup(t);
  const noop = {status: 'noop', note_id: null};
  const added = {status: 'added', note_id: 'note-A'};
  await page.route('**/api/remember', route => route.fulfill({json: added}));
  await page.route('**/api/remember', route => route.fulfill({json: noop}), {times: 1});
  await page.click('#dash-add');
  await page.fill('#ingest-textarea', 'Test report');
  await page.click('#ingest-submit');
  await page.waitForSelector('#ingest-result[data-tone=success]');
  assert.equal(await page.inputValue('#ingest-textarea'), 'Test report');
  await page.click('#ingest-submit');
  await page.waitForSelector('#ingest-result:has-text("note-A")');
  assert.match(await page.innerText('#ingest-result'), /Note added.*note-A/);
  assert.equal(await page.inputValue('#ingest-textarea'), '');
  await page.click('nav a[href="#search"]');
  await page.click('[data-mode="remember"]');
  await page.fill('#remember-textarea', 'Second report');
  await page.click('#save-note');
  await page.waitForSelector('#search-status:has-text("note-A")');
  assert.match(await page.innerText('#search-status'), /Note added.*note-A/);
  assert.equal(await page.inputValue('#remember-textarea'), '');
});

test('the separate web graph can be empty even with indexed SQLite entities', async t => {
  const {page} = await setup(t);
  await page.route('**/api/graph/nodes', route => route.fulfill({json: {nodes: [], count: 0}}));
  await page.click('nav a[href="#entities"]');
  await page.waitForSelector('#entities-body .record-toggle');
  assert.equal(await page.locator('#entities-view input[type="checkbox"]').count(), 0);
  assert.doesNotMatch(await page.innerText('#entities-table'), /\bTier\b/);
  await page.click('nav a[href="#knowledge-graph"]');
  await page.waitForSelector('#kg-empty');
  assert.match(await page.innerText('#knowledge-graph-view'), /JSONL graph/);
  await page.click('#kg-empty a[href="#search"]');
  await page.waitForSelector('#search-input');
});

test('blocked browser storage still allows signing in for the current tab', async t => {
  const {page} = await setup(t);
  await page.evaluate(() => {
    Object.defineProperty(window, 'localStorage', {
      get() { throw new DOMException('Unavailable', 'SecurityError'); }
    });
  });
  await page.route('**/api/*', route => route.request().headers()['x-api-key'] === 'temporary'
    ? route.fallback() : route.fulfill({status:401,json:{detail:'Key required'}}));
  await page.click('#dash-refresh');
  await page.fill('dialog input[type=password]', 'temporary');
  await page.check('dialog input[type=checkbox]');
  await page.click('dialog button[value=connect]');
  await page.waitForSelector('#dash-grid[aria-busy=false]');
  assert.equal(await page.innerText('#dash-error'), '');
  assert.match(await page.innerText('#toast-container'), /this tab/);
  assert.equal(await page.evaluate(() => window.API.getApiKey()), 'temporary');
});

test('simultaneous authentication failures share a single, non-persistent key prompt', async t => {
  const {page} = await setup(t);
  await page.route('**/api/*', route => route.request().headers()['x-api-key'] === 'temporary'
    ? route.fallback() : route.fulfill({status:401,json:{detail:'Key required'}}));
  await page.click('#dash-refresh');
  await page.fill('dialog input[type=password]', 'temporary');
  assert.equal(await page.locator('dialog').count(), 1);
  await page.keyboard.press('Enter');
  await page.waitForSelector('#dash-grid[aria-busy=false]');
  assert.equal(await page.innerText('#dash-error'), '');
  assert.equal(await page.evaluate(() => localStorage.getItem('zettelforgeApiKey')), null);
});
