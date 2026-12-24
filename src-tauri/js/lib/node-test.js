// Minimal node:test: test() registers, run() executes in order and reports.
'use strict';
var queue = [];
function test(name, opts, fn) {
  if (typeof opts === 'function') fn = opts;
  queue.push({ name: name, fn: fn, skip: !!(opts && opts.skip) });
}
test.skip = function (name) { queue.push({ name: name, fn: function () {}, skip: true }); };
test.todo = test.skip;
test.only = test;
test.describe = function (name, fn) { fn(); };
test.it = test;
function reset() { queue = []; }

// t.mock.timers: a virtual clock for setTimeout/setInterval/clear*, restored after the test.
function makeMock() {
  var saved = null, now = 0, timers = [], nextId = 1;
  function enable(opts) {
    if (saved) return;
    saved = { setTimeout: global.setTimeout, clearTimeout: global.clearTimeout, setInterval: global.setInterval, clearInterval: global.clearInterval };
    now = 0; timers = [];
    var apis = (opts && opts.apis) || ['setTimeout', 'setInterval'];
    var want = function (n) { return apis.indexOf(n) >= 0; };
    if (want('setTimeout')) global.setTimeout = function (fn, ms) { var a = Array.prototype.slice.call(arguments, 2); var id = nextId++; timers.push({ id: id, at: now + (ms | 0), fn: fn, args: a }); return id; };
    if (want('setInterval')) global.setInterval = function (fn, ms) { var a = Array.prototype.slice.call(arguments, 2); var id = nextId++; timers.push({ id: id, at: now + Math.max(1, ms | 0), every: Math.max(1, ms | 0), fn: fn, args: a }); return id; };
    global.clearTimeout = global.clearInterval = function (id) { timers = timers.filter(function (t) { return t.id !== id; }); };
  }
  function tick(ms) {
    var target = now + ms;
    for (;;) {
      timers.sort(function (a, b) { return a.at - b.at; });
      var next = timers[0];
      if (!next || next.at > target) break;
      now = next.at;
      if (next.every) next.at += next.every; else timers.shift();
      next.fn.apply(null, next.args);
    }
    now = target;
  }
  function restoreAll() {
    if (saved) {
      global.setTimeout = saved.setTimeout; global.clearTimeout = saved.clearTimeout;
      global.setInterval = saved.setInterval; global.clearInterval = saved.clearInterval;
    }
    saved = null; timers = [];
    methods.splice(0).forEach(function (undo) { undo(); });
  }
  var methods = [];
  function method(obj, name, impl) {
    var orig = obj[name];
    var fn = function () { fn.mock.calls.push({ arguments: Array.prototype.slice.call(arguments) }); return impl ? impl.apply(this, arguments) : undefined; };
    fn.mock = { calls: [] };
    obj[name] = fn;
    methods.push(function () { obj[name] = orig; });
    return fn;
  }
  return { method: method, timers: { enable: enable, tick: tick, reset: function () { timers = []; }, runAll: function () { tick(Infinity); }, now: function () { return now; } }, restoreAll: restoreAll };
}
async function run(log) {
  var pass = 0, fail = 0, skipped = 0, failures = [];
  var all = queue.slice();
  queue = [];
  for (var i = 0; i < all.length; i++) {
    var t = all[i];
    if (t.skip) { skipped++; continue; }
    if (globalThis.__TRACE) log('START ' + t.name);
    try {
      var ctx = { after: function () {}, before: function () {}, diagnostic: function () {}, mock: makeMock() };
      try {
        await t.fn(ctx);
      } finally {
        ctx.mock.restoreAll();
      }
      pass++;
    } catch (e) {
      fail++;
      failures.push({ name: t.name, error: String(e && e.message || e) });
      log('FAIL ' + t.name + ': ' + String(e && e.message || e));
    }
  }
  return { pass: pass, fail: fail, skipped: skipped, failures: failures };
}
test.run = run;
test.reset = reset;
module.exports = test;
