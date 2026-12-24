// Subset of node:assert/strict used by the Cora suites.
'use strict';
function AssertionError(msg) { var e = new Error(msg); e.name = 'AssertionError'; e.code = 'ERR_ASSERTION'; return e; }
function show(v) { try { return JSON.stringify(v); } catch (e) { return String(v); } }
function deepEq(a, b, strict) {
  if (strict ? Object.is(a, b) : a == b) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (a instanceof Date && b instanceof Date) return a.getTime() === b.getTime();
  var ka = Object.keys(a), kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  for (var i = 0; i < ka.length; i++) {
    if (!Object.prototype.hasOwnProperty.call(b, ka[i])) return false;
    if (!deepEq(a[ka[i]], b[ka[i]], strict)) return false;
  }
  return true;
}
function ok(v, msg) { if (!v) throw AssertionError(msg || 'The expression evaluated to a falsy value'); }
var assert = function (v, msg) { ok(v, msg); };
assert.ok = ok;
assert.equal = function (a, b, msg) { if (!(a == b)) throw AssertionError(msg || show(a) + ' == ' + show(b)); };
assert.notEqual = function (a, b, msg) { if (a == b) throw AssertionError(msg || show(a) + ' != ' + show(b)); };
assert.strictEqual = function (a, b, msg) { if (!Object.is(a, b)) throw AssertionError(msg || 'Expected ' + show(b) + ' but got ' + show(a)); };
assert.notStrictEqual = function (a, b, msg) { if (Object.is(a, b)) throw AssertionError(msg || 'Expected values to differ'); };
assert.deepEqual = function (a, b, msg) { if (!deepEq(a, b, false)) throw AssertionError(msg || 'deepEqual failed: ' + show(a) + ' vs ' + show(b)); };
assert.deepStrictEqual = function (a, b, msg) { if (!deepEq(a, b, true)) throw AssertionError(msg || 'deepStrictEqual failed: ' + show(a) + ' vs ' + show(b)); };
assert.notDeepStrictEqual = function (a, b, msg) { if (deepEq(a, b, true)) throw AssertionError(msg || 'Expected values not to be deep-equal'); };
assert.notDeepEqual = assert.notDeepStrictEqual;
assert.fail = function (msg) { throw AssertionError(msg || 'Failed'); };
assert.match = function (s, re, msg) { if (!re.test(s)) throw AssertionError(msg || show(s) + ' does not match ' + re); };
assert.doesNotMatch = function (s, re, msg) { if (re.test(s)) throw AssertionError(msg || show(s) + ' matches ' + re); };
assert.throws = function (fn, expected, msg) {
  var threw = false, err;
  try { fn(); } catch (e) { threw = true; err = e; }
  if (!threw) throw AssertionError(typeof expected === 'string' ? expected : (msg || 'Missing expected exception.'));
  if (expected instanceof RegExp && !expected.test(String(err && err.message || err))) throw AssertionError('Error message did not match ' + expected);
  if (typeof expected === 'function' && expected.prototype !== undefined && !(err instanceof expected)) throw err;
};
assert.doesNotThrow = function (fn) { fn(); };
assert.rejects = function (p, expected) {
  var pr = typeof p === 'function' ? p() : p;
  return pr.then(function () { throw AssertionError('Missing expected rejection.'); }, function (err) {
    if (expected instanceof RegExp && !expected.test(String(err && err.message || err))) throw AssertionError('Rejection did not match ' + expected);
  });
};
assert.strict = assert;
module.exports = assert;
