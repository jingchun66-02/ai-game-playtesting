const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../sw.js'), 'utf8');
const version = source.match(/var VERSION = '\?v=([^']+)'/)[1];

function worker() {
  const handlers = {}, removed = [], matches = [], precached = [];
  const root = 'https://example.test/2048-Original/';
  const context = {
    URL, Response,
    Request: class extends Request { constructor(url, options) { super(new URL(url, root), options); } },
    self: { registration: {scope: root}, addEventListener(name, fn) { handlers[name] = fn; }, skipWaiting() {}, clients: {claim() {}} },
    caches: {
      async keys() { return ['another-app', 'hanazar-2048-v2-6-no-effects', 'hanazar-2048-v' + version]; },
      async delete(name) { removed.push(name); },
      async open() { return {
        async addAll(requests) { precached.push(...requests); },
        async match(request, options) { matches.push({request, options}); return new Response('cached'); }
      }; }
    },
    async fetch() { throw new Error('offline'); }
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  async function event(name, request) {
    let work;
    handlers[name]({request, waitUntil(promise) { work = promise; }, respondWith(promise) { work = promise; }});
    return await work;
  }
  return {context, event, removed, matches, precached, root};
}

test('installation caches existing resources, matching versions and fonts', async () => {
  const w = worker(); await w.event('install');
  for (const request of w.precached) {
    const relative = new URL(request.url).pathname.replace('/2048-Original/', '');
    assert.ok(fs.existsSync(path.join(__dirname, '..', relative)), relative);
    assert.equal(request.cache, 'reload');
  }
  assert.ok(w.precached.some(r => r.url.endsWith('ClearSans-Regular-webfont.woff')));
  for (const name of ['index.html', 'js/bootstrap.js']) {
    const source = fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
    assert.ok(source.includes(version));
    const versions = [...source.matchAll(/\?v=([\d.]+)/g)].map(match => match[1]);
    assert.ok(versions.length);
    assert.ok(versions.every(value => value === version));
  }
});

test('activation preserves unrelated applications caches', async () => {
  const w = worker(); await w.event('activate');
  assert.deepEqual(w.removed, ['hanazar-2048-v2-6-no-effects']);
});

test('asset versions are matched exactly and non-GET requests are ignored', async () => {
  const w = worker();
  await w.event('fetch', {url: w.root + 'js/game_manager.js?v=2.8.0', method: 'GET', mode: 'cors'});
  assert.equal(w.matches[0].options, undefined);
  assert.ok(w.matches[0].request.url.includes('2.8.0'));
  assert.equal(await w.event('fetch', {url: w.root, method: 'POST', mode: 'cors'}), undefined);
});

test('offline deep links redirect to the game root with their query', async () => {
  const w = worker();
  const response = await w.event('fetch', {url: w.root + 'missing/page?mode=1', method: 'GET', mode: 'navigate'});
  assert.equal(response.status, 302);
  assert.equal(response.headers.get('location'), w.root + '?mode=1');
  const home = await w.event('fetch', {url: w.root, method: 'GET', mode: 'navigate'});
  assert.equal(await home.text(), 'cached');
});

test('temporary hosting failures serve the cached game', async () => {
  const w = worker();
  w.context.fetch = async () => new Response('Service unavailable', {status: 503});
  const response = await w.event('fetch', {url: w.root, method: 'GET', mode: 'navigate'});
  assert.equal(response.status, 200);
  assert.equal(await response.text(), 'cached');
});

test('manifest icon dimensions match PNG data', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '../manifest.json')));
  for (const icon of manifest.icons) {
    const image = fs.readFileSync(path.join(__dirname, '..', icon.src));
    assert.equal(icon.sizes, image.readUInt32BE(16) + 'x' + image.readUInt32BE(20));
  }
});
