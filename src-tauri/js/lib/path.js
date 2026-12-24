// POSIX path subset of Node's `path`, enough for the shared modules.
'use strict';
function normalizeParts(p) {
  var abs = p.charAt(0) === '/', parts = [];
  p.split('/').forEach(function (s) {
    if (s === '' || s === '.') return;
    if (s === '..') { if (parts.length && parts[parts.length - 1] !== '..') parts.pop(); else if (!abs) parts.push('..'); }
    else parts.push(s);
  });
  return { abs: abs, body: parts.join('/') };
}
function normalize(p) {
  if (p === '') return '.';
  var r = normalizeParts(p);
  var out = (r.abs ? '/' : '') + r.body;
  if (p.slice(-1) === '/' && r.body && out.slice(-1) !== '/') out += '/';
  return out || (r.abs ? '/' : '.');
}
function join() {
  var parts = Array.prototype.filter.call(arguments, function (a) { return a !== ''; });
  return parts.length ? normalize(parts.join('/')) : '.';
}
function resolve() {
  var out = '';
  for (var i = arguments.length - 1; i >= 0 && out.charAt(0) !== '/'; i--) {
    if (!arguments[i]) continue;
    out = arguments[i] + (out ? '/' + out : '');
  }
  if (out.charAt(0) !== '/') out = (global.process && global.process.cwd && global.process.cwd() || '/') + '/' + out;
  var r = normalizeParts(out);
  return '/' + r.body;
}
function basename(p, ext) {
  var s = p.replace(/\/+$/, '');
  var b = s.slice(s.lastIndexOf('/') + 1);
  if (ext && b.slice(-ext.length) === ext && b !== ext) b = b.slice(0, -ext.length);
  return b;
}
function dirname(p) {
  var s = p.replace(/\/+$/, '');
  var i = s.lastIndexOf('/');
  if (i < 0) return '.';
  if (i === 0) return '/';
  return s.slice(0, i);
}
function extname(p) {
  var b = basename(p);
  var i = b.lastIndexOf('.');
  return i <= 0 ? '' : b.slice(i);
}
function isAbsolute(p) { return p.charAt(0) === '/'; }
function relative(from, to) {
  var a = resolve(from).split('/').filter(Boolean), b = resolve(to).split('/').filter(Boolean);
  var i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  var up = a.slice(i).map(function () { return '..'; });
  return up.concat(b.slice(i)).join('/');
}
module.exports = {
  sep: '/', delimiter: ':', normalize: normalize, join: join, resolve: resolve,
  basename: basename, dirname: dirname, extname: extname, isAbsolute: isAbsolute, relative: relative,
};
module.exports.posix = module.exports;
