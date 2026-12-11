const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture(initial = {}) {
  let now = new Date(2026, 8, 10, 12).getTime();
  const data = new Map(Object.entries(initial));
  const listeners = {};
  const context = {
    console,
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [now])); }
      static now() { return now; }
    },
    document: { hidden: false, addEventListener() {}, querySelector() { return null; } },
    localStorage: {
      getItem(key) { return data.get(key) ?? null; },
      setItem(key, value) { data.set(key, String(value)); },
      removeItem(key) { data.delete(key); }
    },
    addEventListener(name, callback) { (listeners[name] ||= []).push(callback); },
    dispatchTestEvent(name) { (listeners[name] || []).forEach(fn => fn()); },
    setInterval() { return 1; }, clearInterval() {},
    setTimeout() { return 1; }, clearTimeout() {},
    GridSizer: function(size) { this.size = size; this.apply = this.rebuildGridHTML = function() {}; },
  };
  context.window = context;
  vm.createContext(context);
  for (const name of ['tile', 'grid', 'local_storage_manager', 'achievements', 'stats_manager', 'daily_challenge', 'ai_player', 'game_manager']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../js/', name + '.js'), 'utf8'), context);
  }
  vm.runInContext('Math.random = function () { return 0; };', context);
  function Input() { this.events = {}; }
  Input.prototype.on = function(name, fn) { this.events[name] = fn; };
  function Actuator() {}
  Actuator.prototype.actuate = function(grid, metadata) { this.last = metadata; };
  Actuator.prototype.continueGame = Actuator.prototype.updateTimer = function() {};
  const gm = new context.GameManager(4, Input, Actuator, context.LocalStorageManager);
  function board(rows) {
    gm.restart();
    gm.size = rows.length;
    gm.grid = new context.Grid(rows.length);
    rows.forEach((row, y) => row.forEach((value, x) => {
      if (value) gm.grid.insertTile(new context.Tile({x, y}, value));
    }));
    gm.recalculateMaxTile();
    gm.actuate();
  }
  return { gm, context, data, board, advance(ms) { now += ms; } };
}

const empty = () => [0, 0, 0, 0];
const row = gm => Array.from({length: gm.size}, (_, x) => gm.grid.cells[x][0]?.value || 0);

test('a tile merges at most once per move in every direction', () => {
  for (const direction of [0, 1, 2, 3]) {
    const {gm, board} = fixture();
    board(Array.from({length: 4}, () => [2, 2, 2, 2]));
    gm.addRandomTile = () => {};
    gm.move(direction);
    assert.equal(gm.score, 32);
    assert.equal(gm.mergeCount, 8);
    assert.equal(gm.grid.availableCells().length, 8);
    assert.equal(gm.maxTile, 4);
  }
});

test('undo restores counters and persists the restored board', () => {
  const {gm, board} = fixture();
  board([[2, 2, 0, 0], empty(), empty(), empty()]);
  gm.move(3);
  gm.undo();
  assert.deepEqual(row(gm), [2, 2, 0, 0]);
  assert.equal(gm.mergeCount, 0);
  assert.equal(gm.maxMergeValue, 0);
  assert.equal(gm.storageManager.getGameState().score, 0);
  assert.equal(gm.storageManager.getGameState().undoUsed, true);
});

test('an ineffective move does not consume the previous undo', () => {
  const {gm, board} = fixture();
  board([[0, 2, 0, 0], empty(), empty(), empty()]);
  gm.addRandomTile = () => {};
  gm.move(3); gm.move(3); gm.undo();
  assert.deepEqual(row(gm), [0, 2, 0, 0]);
});

test('new games and size changes discard old undo snapshots', () => {
  for (const restart of [gm => gm.restart(), gm => gm.setGridSize(3)]) {
    const {gm, board} = fixture();
    board([[2, 2, 0, 0], empty(), empty(), empty()]);
    gm.move(3); restart(gm); gm.undo();
    assert.equal(gm.grid.size, gm.size);
    assert.equal(gm.undoState, null);
    assert.equal(gm.undoUsed, false);
  }
});

test('unsupported directions and grid sizes leave the game unchanged', () => {
  const {gm} = fixture();
  const before = JSON.stringify(gm.grid.serialize());
  assert.doesNotThrow(() => gm.move(9));
  gm.setGridSize(6);
  assert.equal(gm.size, 4);
  assert.equal(JSON.stringify(gm.grid.serialize()), before);
});

test('continue playing persists and permits AI after 2048', () => {
  const {gm, board} = fixture();
  board([[1024, 1024, 0, 0], empty(), empty(), empty()]);
  gm.move(3); gm.inputManager.events.keepPlaying();
  assert.equal(gm.storageManager.getGameState().keepPlaying, true);
  gm.aiPlayer.start();
  assert.equal(gm.aiPlayer.running, true);
});

test('continued games record their final result once', () => {
  const {gm, board} = fixture();
  board([[1024, 1024, 0, 0], empty(), empty(), empty()]);
  gm.move(3); gm.inputManager.events.keepPlaying();
  gm.score = 4000; gm.maxTile = 4096; gm.over = true;
  gm.actuate(); gm.actuate();
  assert.equal(gm.statsManager.getStats().totalGames, 1);
  assert.equal(gm.statsManager.getStats().highestScore, 4000);
  assert.equal(gm.statsManager.getStats().highestTile, 4096);
});

test('losing games never create a best winning move record', () => {
  const {gm} = fixture();
  gm.moveCount = 3; gm.over = true; gm.actuate();
  assert.equal(gm.storageManager.getBestMoves(4), null);
});

test('timer excludes paused time and time spent away after reload', () => {
  const {gm, advance, data} = fixture();
  advance(5000); gm.setPaused(true); advance(10000);
  assert.equal(gm.getElapsedTime(), 5);
  gm.setPaused(false); advance(2000); gm.actuate();
  assert.equal(gm.getElapsedTime(), 7);
  const restored = fixture(Object.fromEntries(data)).gm;
  assert.equal(restored.getElapsedTime(), 7);
});

test('daily best changes date without reloading', () => {
  const {gm, advance} = fixture();
  gm.dailyChallenge.saveBestScore(100);
  advance(86400000);
  assert.equal(gm.dailyChallenge.getBestScore(), 0);
  gm.dailyChallenge.saveBestScore(4);
  assert.equal(gm.dailyChallenge.getBestScore(), 4);
});

test('restoring or undoing yesterday\'s game does not enter today\'s daily best', () => {
  const {gm, advance, data} = fixture();
  gm.score = 100;
  gm.dailyChallenge.saveBestScore(gm.score);
  gm.persist();
  advance(86400000);
  gm.setup();
  assert.equal(gm.dailyChallenge.getBestScore(), 0);
  gm.undoState = gm.serialize();
  gm.undo();
  assert.equal(gm.dailyChallenge.getBestScore(), 0);
  gm.move(1);
  assert.ok(gm.dailyChallenge.getBestScore() >= 100);
  assert.ok(data.has('hanazar_daily'));
});

test('reset reports denied persistent storage instead of silently clearing memory', () => {
  const {gm, context, data} = fixture({bestScore: '100'});
  context.localStorage.removeItem = () => { throw new Error('denied'); };
  assert.throws(() => gm.storageManager.reset(), /could not be removed/);
  assert.equal(data.get('bestScore'), '100');
});

test('pagehide stops AI as well as the clock', () => {
  const {gm, context} = fixture();
  gm.aiPlayer.start();
  context.dispatchTestEvent('pagehide');
  assert.equal(gm.aiPlayer.running, false);
  assert.equal(gm.activeSince, null);
});

test('damaged JSON and structurally invalid saves do not prevent startup', () => {
  for (const gameState of ['{', 'null', '{}', '{"grid":{"size":10000,"cells":[]}}']) {
    assert.doesNotThrow(() => fixture({gameState, hanazar_achievements: '{', hanazar_stats: '[]', hanazar_leaderboard: '{}'}));
  }
});

test('storage failure during play falls back to memory', () => {
  const {gm, context} = fixture();
  context.localStorage.setItem = () => { throw new Error('Quota exceeded'); };
  assert.doesNotThrow(() => gm.actuate());
  assert.equal(gm.storageManager.getGameState().grid.size, 4);
});

test('export is limited to game keys and invalid imports change nothing', () => {
  const {gm, data} = fixture({unrelated: 'private'});
  const exported = gm.storageManager.exportData();
  assert.equal(JSON.stringify(exported).includes('private'), false);
  const before = Object.fromEntries(data);
  assert.throws(() => gm.storageManager.importData({version: 1, data: {bestScore: '100', gameState: '{'}}));
  assert.deepEqual(Object.fromEntries(data), before);
});

test('import rejects HTML in statistics and leaderboard entries', () => {
  const {gm} = fixture();
  assert.throws(() => gm.storageManager.importData({version: 1, data: {
    hanazar_leaderboard: JSON.stringify([{score: '<img src=x onerror=alert(1)>', date: 'today'}])
  }}), /invalid or unsupported/);
});

test('import rejects non-power-of-two tiles despite rounded logarithms', () => {
  const {gm} = fixture();
  const state = gm.serialize();
  state.grid.cells[0][0].value = 2 ** 50 + 1;
  assert.throws(() => gm.storageManager.importData({version: 1, data: {gameState: JSON.stringify(state)}}), /invalid/);
});

test('AI search does not mutate the live grid or tile objects', () => {
  const {gm} = fixture();
  const grid = gm.grid;
  const before = JSON.stringify(gm.serialize());
  const direction = gm.aiPlayer.getBestMove();
  assert.ok([0, 1, 2, 3].includes(direction));
  assert.equal(gm.grid, grid);
  assert.equal(JSON.stringify(gm.serialize()), before);
});

test('an open panel blocks moves and stops AI', () => {
  const {gm} = fixture();
  gm.aiPlayer.start(); gm.setPaused(true);
  const before = JSON.stringify(gm.grid.serialize());
  gm.move(1);
  assert.equal(gm.aiPlayer.running, false);
  assert.equal(JSON.stringify(gm.grid.serialize()), before);
});

test('valid exports round trip without changing other origin data', () => {
  const source = fixture();
  source.gm.move(1);
  const backup = source.gm.storageManager.exportData();
  const target = fixture({unrelated: 'keep'});
  target.gm.storageManager.importData(backup);
  assert.equal(target.data.get('unrelated'), 'keep');
  assert.equal(target.data.get('gameState'), backup.data.gameState);
  target.gm.storageManager.reset();
  assert.equal(target.data.get('unrelated'), 'keep');
  assert.equal(target.data.has('gameState'), false);
});

test('winning move records are scoped to board size', () => {
  const {gm} = fixture();
  gm.storageManager.setBestMoves(800, 4);
  gm.storageManager.setBestMoves(600, 5);
  assert.equal(gm.storageManager.getBestMoves(3), null);
  assert.equal(gm.storageManager.getBestMoves(4), 800);
  assert.equal(gm.storageManager.getBestMoves(5), 600);
});

test('new games record played games once and include leaderboard context', () => {
  const {gm} = fixture();
  gm.aiUsed = true; gm.move(1);
  gm.restart(); gm.restart();
  assert.equal(gm.statsManager.getStats().totalGames, 1);
  assert.equal(gm.statsManager.getLeaderboard()[0].size, 4);
  assert.equal(gm.statsManager.getLeaderboard()[0].assisted, true);
});

test('import failures roll back earlier writes', () => {
  const {gm, context, data} = fixture();
  const original = Object.fromEntries(data);
  const backup = gm.storageManager.exportData();
  backup.data.bestScore = '100';
  const set = context.localStorage.setItem;
  let failed = false;
  context.localStorage.setItem = (key, value) => {
    if (key === 'gameState' && !failed) { failed = true; throw new Error('storage full'); }
    set(key, value);
  };
  assert.throws(() => gm.storageManager.importData(backup), /could not be saved/);
  assert.deepEqual(Object.fromEntries(data), original);
});

test('restored full boards cannot remain stuck with a stale over flag', () => {
  const {gm, board} = fixture();
  board([[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 2]]);
  const state = gm.serialize();
  state.over = false;
  const restored = fixture({gameState: JSON.stringify(state)}).gm;
  assert.equal(restored.over, true);
});

test('all board sizes and directions match an independent line-merge model', () => {
  const {gm, context} = fixture();
  let seed = 2048;
  const random = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 2 ** 32;
  for (const size of [3, 4, 5]) for (let sample = 0; sample < 60; sample++) {
    const rows = Array.from({length: size}, () => Array.from({length: size}, () => random() < .3 ? 0 : 2 ** (1 + Math.floor(random() * 5))));
    for (const direction of [0, 1, 2, 3]) {
      gm.size = size; gm.grid = new context.Grid(size);
      rows.forEach((row, y) => row.forEach((value, x) => { if (value) gm.grid.insertTile(new context.Tile({x,y}, value)); }));
      gm.score = 0; gm.moveCount = 0; gm.mergeCount = 0; gm.won = false; gm.over = false;
      gm.addRandomTile = () => {};
      let expectedScore = 0;
      const expected = Array.from({length: size}, () => Array(size).fill(0));
      for (let line = 0; line < size; line++) {
        const points = Array.from({length:size}, (_, i) => direction === 0 ? [line,i] : direction === 1 ? [size-1-i,line] : direction === 2 ? [line,size-1-i] : [i,line]);
        const values = points.map(([x,y]) => rows[y][x]).filter(Boolean);
        const merged = [];
        for (let i = 0; i < values.length; i++) {
          if (values[i] === values[i+1]) { merged.push(values[i]*2); expectedScore += values[i]*2; i++; }
          else merged.push(values[i]);
        }
        points.forEach(([x,y], i) => { expected[y][x] = merged[i] || 0; });
      }
      const simulation = Object.create(gm);
      simulation.grid = new context.Grid(size, gm.grid.serialize().cells);
      gm.aiPlayer.simulateMove(simulation, direction);
      gm.move(direction);
      for (const game of [gm, simulation]) {
        assert.equal(game.score, expectedScore);
        assert.deepEqual(Array.from({length:size}, (_, y) => Array.from({length:size}, (_,x) => game.grid.cells[x][y]?.value || 0)), expected);
      }
    }
  }
});

test('achievement thresholds and AI/Undo exclusions are enforced', () => {
  for (const [moves, undo, ai, speedrunner, purist] of [
    [1000,false,false,true,true], [1001,false,false,false,true],
    [900,true,false,true,false], [900,false,true,false,false]
  ]) {
    const {gm} = fixture();
    gm.achievementsManager.checkGameEnd(true, moves, undo, moves, ai);
    const achievements = gm.achievementsManager.achievements;
    assert.equal(achievements.speedrunner.unlocked, speedrunner);
    assert.equal(achievements.purist.unlocked, purist);
    assert.equal(achievements.marathon.unlocked, true);
  }
  const {gm} = fixture();
  gm.achievementsManager.checkMerge(4096);
  assert.equal(gm.achievementsManager.getUnlockedCount(), 5);
  gm.achievementsManager.checkMerge(4096);
  assert.equal(gm.achievementsManager.getUnlockedCount(), 5);
});
