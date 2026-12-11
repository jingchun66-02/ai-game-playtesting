const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

async function boot(serviceWorker, options = {}) {
  const status = {textContent: ''};
  const scripts = [];
  const context = {
    navigator: {serviceWorker}, location: {protocol: 'https:', reload() {}},
    setTimeout(fn) { return setTimeout(fn, 10); }, clearTimeout,
    document: {
      getElementById() { return status; },
      createElement() { return {}; },
      body: {appendChild(script) {
        scripts.push(script.src);
        if (script.src.includes('application.js')) {
          if (options.warning) status.textContent = options.warning;
          if (options.failedInitialization) context.gameManager = undefined;
        }
        script.onload();
      }}
    },
    gameManager: {ui: {notify(message) { status.textContent = message; }}}
  };
  context.window = context;
  vm.createContext(context);
  const execution = vm.runInContext(fs.readFileSync('js/bootstrap.js', 'utf8'), context);
  let deadline;
  try {
    await Promise.race([execution, new Promise((_, reject) => {
      deadline = setTimeout(() => reject(new Error('Startup remained blocked')), 150);
    })]);
  } finally { clearTimeout(deadline); }
  return {scripts, status};
}

test('slow service worker registration cannot block online play', async () => {
  const result = await boot({register: () => new Promise(() => {}), addEventListener() {}});
  assert.ok(result.scripts.some(src => src.includes('application.js')));
});

test('a stalled offline installation cannot block online play', async () => {
  const result = await boot({
    register: async () => ({installing: {state: 'installing', addEventListener() {}, removeEventListener() {}}}),
    addEventListener() {}
  });
  assert.ok(result.scripts.some(src => src.includes('application.js')));
});

test('an existing activated worker remains usable when offline registration fails', async () => {
  const result = await boot({
    controller: {state: 'activated'}, addEventListener() {},
    register: async () => { throw new Error('offline'); }
  });
  assert.equal(result.status.textContent, '');
});

test('offline availability does not hide a warning about unsaved progress', async () => {
  const warning = 'Browser storage is unavailable. Progress is kept for this tab only.';
  const result = await boot({register: async () => { throw new Error('disabled'); }, addEventListener() {}}, {warning});
  assert.equal(result.status.textContent, warning);
});

test('failed initialization shows a recoverable error instead of an empty board', async () => {
  const result = await boot({controller: {state: 'activated'}, register: async () => { throw new Error('offline'); }, addEventListener() {}}, {failedInitialization: true});
  assert.match(result.status.textContent, /could not load/);
});
