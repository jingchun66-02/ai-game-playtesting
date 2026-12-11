const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function fixture() {
  const nodes = {};
  const node = id => nodes[id] ||= {
    textContent: '', handlers: {}, classList: {toggle() {}},
    setAttribute() {}, addEventListener(name, fn) { this.handlers[name] = fn; }
  };
  const context = {
    document: {
      getElementById: node, querySelector: node, querySelectorAll: () => [],
      addEventListener() {}, body: node('body')
    },
    navigator: {clipboard: {writeText: async () => {}}},
    matchMedia: () => ({matches: true}), confirm: () => true, prompt() {},
    location: {reload() { context.reloaded = true; }}
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('js/game_ui.js', 'utf8'), context);
  const game = {
    paused: false,
    setPaused(value) { this.paused = value; },
    persist() { this.savedElapsed = 25; },
    storageManager: {
      storage: {}, getItem() { return null; }, validValue() { return false; },
      exportData() { return {elapsedTime: game.savedElapsed || 0}; }, reset() {}
    }
  };
  game.ui = new context.GameUI(game);
  return {game, context, nodes, click(id) { nodes[id].handlers.click(); }};
}

test('export includes the current active time', () => {
  const f = fixture();
  let copied;
  f.game.ui.copy = text => { copied = JSON.parse(text); };
  f.click('export-toggle');
  assert.equal(copied.elapsedTime, 25);
});

test('a failed reset leaves play usable and tells the player', () => {
  const f = fixture();
  f.game.storageManager.reset = () => { throw new Error('Saved data could not be removed'); };
  assert.doesNotThrow(() => f.click('reset-toggle'));
  assert.equal(f.context.reloaded, undefined);
  assert.equal(f.game.paused, false);
  assert.notEqual(f.game.suspendPersistence, true);
  assert.match(f.nodes['ui-status'].textContent, /could not be removed/);
});

test('a delayed clipboard fallback preserves an open panel\'s pause', async () => {
  const f = fixture();
  let reject;
  f.context.navigator.clipboard.writeText = () => new Promise((_, fail) => { reject = fail; });
  f.game.ui.copy('score', 'Score');
  f.game.setPaused(true);
  reject(new Error('clipboard denied'));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.game.paused, true);
});
