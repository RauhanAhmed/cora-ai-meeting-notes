// Node-surface shim for the shared Cora modules, backed by the Rust host (`__host`).
// Evaluated once at engine start. Exposes require(), and __deliver() for async results.
(function (global) {
  'use strict';
  var host = global.__host;
  var builtins = {};
  var ERRNO = { 1: 'EPERM', 2: 'ENOENT', 13: 'EACCES', 17: 'EEXIST', 20: 'ENOTDIR', 21: 'EISDIR', 28: 'ENOSPC', 30: 'EROFS', 66: 'ENOTEMPTY' };
  function call(op, args) {
    var out = JSON.parse(host(op, JSON.stringify(args || {})));
    if (out.err !== undefined) {
      var e = new Error(out.err);
      var no = /\(os error (\d+)\)/.exec(out.err);
      if (no) e.code = ERRNO[no[1]];
      else if (/No such file|not found|no such file/i.test(out.err)) e.code = 'ENOENT';
      throw e;
    }
    return out.ok;
  }

  // ---- Buffer (subset): bytes kept as a Uint8Array --------------------------------
  function utf8Bytes(str) {
    var out = [];
    for (var i = 0; i < str.length; i++) {
      var c = str.charCodeAt(i);
      if (c >= 0xd800 && c <= 0xdbff && i + 1 < str.length) {
        var d = str.charCodeAt(i + 1);
        if (d >= 0xdc00 && d <= 0xdfff) { c = 0x10000 + ((c - 0xd800) << 10) + (d - 0xdc00); i++; }
      }
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return out;
  }
  function utf8String(bytes) {
    var s = '';
    for (var i = 0; i < bytes.length;) {
      var b = bytes[i], cp, n;
      if (b < 0x80) { cp = b; n = 1; }
      else if (b >= 0xf0) { cp = ((b & 7) << 18) | ((bytes[i + 1] & 63) << 12) | ((bytes[i + 2] & 63) << 6) | (bytes[i + 3] & 63); n = 4; }
      else if (b >= 0xe0) { cp = ((b & 15) << 12) | ((bytes[i + 1] & 63) << 6) | (bytes[i + 2] & 63); n = 3; }
      else if (b >= 0xc0) { cp = ((b & 31) << 6) | (bytes[i + 1] & 63); n = 2; }
      else { cp = 0xfffd; n = 1; }
      s += String.fromCodePoint(cp);
      i += n;
    }
    return s;
  }
  var B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  function toB64(bytes) {
    var s = '';
    for (var i = 0; i < bytes.length; i += 3) {
      var n = (bytes[i] << 16) | ((bytes[i + 1] || 0) << 8) | (bytes[i + 2] || 0);
      s += B64[(n >> 18) & 63] + B64[(n >> 12) & 63];
      s += i + 1 < bytes.length ? B64[(n >> 6) & 63] : '=';
      s += i + 2 < bytes.length ? B64[n & 63] : '=';
    }
    return s;
  }
  function fromB64(s) {
    var out = [], acc = 0, bits = 0;
    for (var i = 0; i < s.length; i++) {
      var c = s.charAt(i);
      if (c === '=') break;
      var v = B64.indexOf(c);
      if (v < 0) continue;
      acc = (acc << 6) | v; bits += 6;
      if (bits >= 8) { bits -= 8; out.push((acc >> bits) & 255); }
    }
    return out;
  }
  function Buffer(bytes) { return Object.setPrototypeOf(Uint8Array.from(bytes), Buffer.prototype); }
  Buffer.prototype = Object.create(Uint8Array.prototype);
  Buffer.prototype.constructor = Buffer;
  Buffer.from = function (v, enc) {
    if (typeof v === 'string') {
      if (enc === 'base64') return new Buffer(fromB64(v));
      if (enc === 'hex') { var h = []; for (var i = 0; i + 1 < v.length; i += 2) h.push(parseInt(v.substr(i, 2), 16)); return new Buffer(h); }
      return new Buffer(utf8Bytes(v));
    }
    return new Buffer(v);
  };
  Buffer.alloc = function (n) { return new Buffer(new Array(n).fill(0)); };
  Buffer.byteLength = function (s) { return typeof s === 'string' ? utf8Bytes(s).length : s.length; };
  Buffer.concat = function (list) { var out = []; list.forEach(function (b) { for (var i = 0; i < b.length; i++) out.push(b[i]); }); return new Buffer(out); };
  Buffer.isBuffer = function (b) { return b instanceof Buffer; };
  Buffer.prototype.toString = function (enc) {
    if (enc === 'base64') return toB64(this);
    if (enc === 'hex') { var h = ''; for (var i = 0; i < this.length; i++) h += (this[i] < 16 ? '0' : '') + this[i].toString(16); return h; }
    return utf8String(this);
  };
  Buffer.prototype.toJSON = function () { return { type: 'Buffer', data: Array.from(this) }; };
  function bufFromB64(s) { return new Buffer(fromB64(s)); }

  // ---- events ----------------------------------------------------------------------
  function EventEmitter() { this._events = {}; }
  EventEmitter.prototype.on = function (ev, fn) {
    (this._events[ev] = this._events[ev] || []).push(fn);
    return this;
  };
  EventEmitter.prototype.addListener = EventEmitter.prototype.on;
  EventEmitter.prototype.once = function (ev, fn) {
    var self = this;
    function w() { self.off(ev, w); return fn.apply(this, arguments); }
    w.listener = fn;
    return this.on(ev, w);
  };
  EventEmitter.prototype.off = function (ev, fn) {
    var l = this._events[ev];
    if (l) this._events[ev] = l.filter(function (f) { return f !== fn && f.listener !== fn; });
    return this;
  };
  EventEmitter.prototype.removeListener = EventEmitter.prototype.off;
  EventEmitter.prototype.removeAllListeners = function (ev) { if (ev === undefined) this._events = {}; else delete this._events[ev]; return this; };
  EventEmitter.prototype.emit = function (ev) {
    var l = (this._events && this._events[ev]) || [];
    var args = Array.prototype.slice.call(arguments, 1);
    if (ev === 'error' && l.length === 0) throw args[0];
    l.slice().forEach(function (f) { f.apply(this, args); }, this);
    return l.length > 0;
  };
  EventEmitter.prototype.listenerCount = function (ev) { return ((this._events && this._events[ev]) || []).length; };
  EventEmitter.EventEmitter = EventEmitter;

  // ---- timers ----------------------------------------------------------------------
  var timers = {}, nextTimer = 1;
  function setTimeoutShim(fn, ms) {
    var args = Array.prototype.slice.call(arguments, 2), id = nextTimer++;
    timers[id] = { fn: fn, args: args };
    host('timer.start', JSON.stringify({ id: id, ms: Math.max(0, ms | 0) }));
    return id;
  }
  function clearTimeoutShim(id) { delete timers[id]; }
  function setIntervalShim(fn, ms) {
    var args = Array.prototype.slice.call(arguments, 2), id = nextTimer++;
    function tick() {
      if (!timers[id]) return;
      fn.apply(null, args);
      if (timers[id]) host('timer.start', JSON.stringify({ id: id, ms: Math.max(1, ms | 0) }));
    }
    timers[id] = { fn: tick, args: [] };
    host('timer.start', JSON.stringify({ id: id, ms: Math.max(1, ms | 0) }));
    return id;
  }

  // ---- fs --------------------------------------------------------------------------
  function enc(opts) { return typeof opts === 'string' ? opts : opts && opts.encoding; }
  var fs = {
    readFileSync: function (p, opts) {
      var buf = bufFromB64(call('fs.read', { p: String(p) }));
      return enc(opts) ? buf.toString(enc(opts)) : buf;
    },
    writeFileSync: function (p, data, opts) {
      var b = typeof data === 'string' ? Buffer.from(data) : data;
      call('fs.write', { p: String(p), b64: toB64(b) });
      if (opts && opts.mode !== undefined) call('fs.chmod', { p: String(p), mode: opts.mode });
    },
    appendFileSync: function (p, data, opts) {
      var b = typeof data === 'string' ? Buffer.from(data) : data;
      call('fs.write', { p: String(p), b64: toB64(b), append: true });
      if (opts && opts.mode !== undefined) call('fs.chmod', { p: String(p), mode: opts.mode });
    },
    existsSync: function (p) { return call('fs.exists', { p: String(p) }); },
    statSync: function (p) {
      var s = call('fs.stat', { p: String(p) });
      return { size: s.size, mtimeMs: s.mtimeMs, mtime: new Date(s.mtimeMs), mode: s.mode, isFile: function () { return s.isFile; }, isDirectory: function () { return s.isDirectory; } };
    },
    mkdirSync: function (p) { call('fs.mkdir', { p: String(p) }); },
    readdirSync: function (p) { return call('fs.readdir', { p: String(p) }); },
    rmSync: function (p, opts) { call('fs.rm', { p: String(p), recursive: !!(opts && opts.recursive) }); },
    renameSync: function (a, b) { call('fs.rename', { from: String(a), to: String(b) }); },
    mkdtempSync: function (prefix) { return call('fs.mkdtemp', { prefix: String(prefix) }); },
    cpSync: function (from, to) { call('fs.cp', { from: String(from), to: String(to) }); },
    unlinkSync: function (p) { call('fs.rm', { p: String(p), recursive: false }); },
    chmodSync: function (p, mode) { call('fs.chmod', { p: String(p), mode: mode }); },
    utimesSync: function (p, atime, mtime) {
      var sec = function (v) { return v instanceof Date ? v.getTime() / 1000 : Number(v); };
      call('fs.utimes', { p: String(p), atime: sec(atime), mtime: sec(mtime) });
    },
    createWriteStream: function (p, opts) {
      var flags = (opts && opts.flags) || 'w';
      if (flags === 'w') fs.writeFileSync(p, '');
      var ws = new Writable();
      ws._write = function (chunk, cb) { fs.appendFileSync(p, chunk); cb(); };
      ws.path = p; ws._fresh = flags === 'w'; ws._mode = opts && opts.mode;
      return ws;
    },
    createReadStream: function (p) {
      var rs = new Readable();
      rs._file = String(p);
      setTimeoutShim(function () { if (!rs._file || rs._temp) return; var d = fs.readFileSync(p); if (d.length) rs.push(d); rs.push(null); }, 0);
      return rs;
    },
  };
  fs.promises = {};
  Object.keys(fs).forEach(function (k) {
    if (/Sync$/.test(k)) {
      var name = k.replace(/Sync$/, '');
      fs.promises[name] = function () {
        var args = arguments;
        return new Promise(function (res, rej) { try { res(fs[k].apply(null, args)); } catch (e) { rej(e); } });
      };
    }
  });

  // ---- os / crypto / url -------------------------------------------------------------
  var osInfo = null;
  function info() { return osInfo || (osInfo = call('os.info', {})); }
  var os = {
    homedir: function () { return info().homedir; },
    tmpdir: function () { return info().tmpdir; },
    arch: function () { return info().arch === 'aarch64' ? 'arm64' : 'x64'; },
    platform: function () { return 'darwin'; },
    cpus: function () { return new Array(info().cpus).fill({ model: '', speed: 0 }); },
    totalmem: function () { return info().totalmem; },
    release: function () { return ''; },
    EOL: '\n',
  };
  function randomBytes(n) { return bufFromB64(call('crypto.random', { n: n })); }
  var crypto = {
    randomBytes: randomBytes,
    randomUUID: function () {
      var b = randomBytes(16); b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
      var h = b.toString('hex');
      return h.slice(0, 8) + '-' + h.slice(8, 12) + '-' + h.slice(12, 16) + '-' + h.slice(16, 20) + '-' + h.slice(20);
    },
    createHash: function (alg) {
      var chunks = [], whole = null, h = Object.assign(new EventEmitter(), {
        _takeFile: function (p) { whole = call('crypto.hashFile', { alg: alg, p: p }); this.emit('finish'); },
        update: function (d) { chunks.push(typeof d === 'string' ? Buffer.from(d) : d); return this; },
        write: function (d) { this.update(d); return true; },
        end: function (d) { if (d !== undefined) this.update(d); var self = this; setTimeoutShim(function () { self.emit('finish'); }, 0); return this; },
        digest: function (e) { return whole || call('crypto.hash', { alg: alg, b64: toB64(Buffer.concat(chunks)) }); },
      });
      return h;
    },
  };
  function pathToFileURL(p) { return { href: 'file://' + encodeURI(String(p)), toString: function () { return this.href; } }; }

  // ---- stream (subset: Readable push/data/end, Writable write/end/finish, pipeline) ----
  function Readable(opts) { EventEmitter.call(this); this._enc = null; this._ended = false; this._queued = []; }
  Readable.prototype = Object.create(EventEmitter.prototype);
  Readable.from = function (iter) {
    var r = new Readable();
    setTimeoutShim(async function () {
      for await (var x of iter) r.push(x);
      r.push(null);
    }, 0);
    return r;
  };
  Readable.prototype.setEncoding = function (e) { this._enc = e; return this; };
  Readable.prototype.push = function (chunk) {
    if (chunk === null) { this._ended = true; this.emit('end'); return false; }
    var c = chunk;
    if (typeof c === 'string' && this._enc !== 'utf8' && this._enc !== 'utf-8') c = Buffer.from(c);
    this.emit('data', c);
    return true;
  };
  Readable.prototype._push = function (bytes) {
    if (this._enc !== 'utf8' && this._enc !== 'utf-8') { this.push(new Buffer(bytes)); return; }
    // A read can end inside a character (Hindi takes three bytes each): keep its start for the next one.
    if (this._part) { var all = new Uint8Array(this._part.length + bytes.length); all.set(this._part); all.set(bytes, this._part.length); bytes = all; this._part = null; }
    var end = bytes.length, i = end - 1;
    while (i >= 0 && i > end - 4 && (bytes[i] & 0xc0) === 0x80) i--;
    if (i >= 0 && bytes[i] >= 0xc0 && i + (bytes[i] >= 0xf0 ? 4 : bytes[i] >= 0xe0 ? 3 : 2) > end) end = i;
    if (end < bytes.length) { this._part = bytes.slice(end); bytes = bytes.slice(0, end); }
    if (bytes.length) this.push(utf8String(bytes));
  };
  Readable.prototype._finish = function () { if (this._ended) return; if (this._part) { this._part = null; this.push('\ufffd'); } this.push(null); };
  Readable.prototype.pipe = function (dest) {
    this.on('data', function (c) { dest.write(c); });
    this.on('end', function () { dest.end(); });
    return dest;
  };
  Readable.prototype[Symbol.asyncIterator] = function () {
    var self = this, items = [], done = false, wake = null;
    self.on('data', function (c) { items.push(c); if (wake) { wake(); wake = null; } });
    self.on('end', function () { done = true; if (wake) { wake(); wake = null; } });
    return {
      next: async function () {
        while (!items.length && !done) await new Promise(function (r) { wake = r; });
        if (items.length) return { value: items.shift(), done: false };
        return { value: undefined, done: true };
      },
      return: async function () { return { done: true }; },
    };
  };
  function Writable() { EventEmitter.call(this); this._ended = false; }
  Writable.prototype = Object.create(EventEmitter.prototype);
  Writable.prototype.write = function (chunk, cb) {
    var self = this;
    this._write(chunk, function (err) { if (cb) cb(err); });
    return true;
  };
  Writable.prototype.end = function (chunk, cb) {
    if (typeof chunk === 'function') { cb = chunk; chunk = undefined; }
    if (chunk !== undefined) this.write(chunk);
    this._ended = true;
    var self = this;
    setTimeoutShim(function () { self.emit('finish'); self.emit('close'); if (cb) cb(); }, 0);
    return this;
  };
  Writable.prototype._write = function () {};
  var streamModule = { Readable: Readable, Writable: Writable };
  streamModule.pipeline = function () {
    var args = Array.prototype.slice.call(arguments), cb = typeof args[args.length - 1] === 'function' ? args.pop() : null;
    var src = args[0], to = args[1];
    // A download or a file on its way to one place (an update): the bytes stay in Rust.
    if (args.length === 2 && src._file && (to._takeFile || to._fresh)) {
      var file = src._file; src._file = null;
      setTimeoutShim(function () {
        try {
          if (to._takeFile) to._takeFile(file);
          else { if (src._temp) fs.renameSync(file, to.path); else fs.cpSync(file, to.path); if (to._mode !== undefined) fs.chmodSync(to.path, to._mode); }
          if (cb) cb(null);
        } catch (e) { if (cb) cb(e); }
      }, 0);
      return to;
    }
    for (var i = 1; i < args.length; i++) src = src.pipe ? src.pipe(args[i]) : src;
    var last = args[args.length - 1];
    last.on('finish', function () { cb && cb(null); });
    last.on('error', function (e) { cb && cb(e); });
    return last;
  };
  var streamPromises = {
    pipeline: function () {
      var args = Array.prototype.slice.call(arguments);
      return new Promise(function (res, rej) {
        streamModule.pipeline.apply(null, args.concat([function (e) { e ? rej(e) : res(); }]));
      });
    },
  };
  Readable.fromWeb = function (b) { return b; };
  builtins['stream'] = streamModule;
  builtins['stream/promises'] = streamPromises;

  // ---- http / https ------------------------------------------------------------------
  var pendingRes = {};
  var pendingReq = {};
  function IncomingMessage() { EventEmitter.call(this); this.headers = {}; this.statusCode = 0; }
  IncomingMessage.prototype = Object.create(EventEmitter.prototype);
  IncomingMessage.prototype.setEncoding = function () { return this; };
  function ServerResponse(id) {
    EventEmitter.call(this);
    this.id = id; this.statusCode = 200; this._headers = {}; this._body = []; this._done = false;
  }
  ServerResponse.prototype = Object.create(EventEmitter.prototype);
  ServerResponse.prototype.setHeader = function (k, v) { this._headers[k] = String(v); };
  ServerResponse.prototype.writeHead = function (status, headers) {
    this.statusCode = status;
    Object.keys(headers || {}).forEach(function (k) { this._headers[k] = String(headers[k]); }, this);
  };
  ServerResponse.prototype.write = function (d) { this._body.push(typeof d === 'string' ? Buffer.from(d) : d); return true; };
  ServerResponse.prototype.end = function (d) {
    if (this._done) return;
    this._done = true;
    if (d !== undefined) this.write(d);
    var b = Buffer.concat(this._body);
    call('http.respond', { id: this.id, status: this.statusCode, headers: this._headers, b64: toB64(b) });
  };
  function Server(handler) { EventEmitter.call(this); this._handler = handler; this._srv = null; this._port = 0; }
  Server.prototype = Object.create(EventEmitter.prototype);
  Server.prototype.listen = function (port, host, cb) {
    if (typeof host === 'function') { cb = host; host = '127.0.0.1'; }
    var r = call('http.listen', { port: port | 0, host: host || '127.0.0.1' });
    this._srv = r.id; this._port = r.port;
    servers[r.id] = this;
    if (cb) setTimeoutShim(cb, 0);
    return this;
  };
  Server.prototype.address = function () { return { port: this._port, address: '127.0.0.1', family: 'IPv4' }; };
  Server.prototype.close = function (cb) { delete servers[this._srv]; if (cb) setTimeoutShim(cb, 0); return this; };
  var servers = {};
  function deliverReq(m) {
    var srv = servers[m.srv];
    if (!srv) return;
    var req = new IncomingMessage();
    req.method = m.method; req.url = m.url; req.headers = m.headers;
    var res = new ServerResponse(m.id);
    srv._handler && srv._handler(req, res);
    setTimeoutShim(function () { req.emit('data', fromB64(m.b64).length ? bufFromB64(m.b64) : Buffer.from('')); req.emit('end'); }, 0);
  }
  function ClientRequest(url, method, cb) {
    EventEmitter.call(this);
    var self = this;
    this._id = nextTimer++; this._url = url; this._method = method; this._body = []; this._cb = cb;
    pendingReq[this._id] = this;
    this._send = function () {
      call('http.request', { id: self._id, url: self._url, method: self._method, headers: self._headers || {}, b64: toB64(Buffer.concat(self._body)) });
    };
    this._headers = {};
    setTimeoutShim(function () { if (!self._sent) { self._sent = true; self._send(); } }, 0);
  }
  ClientRequest.prototype = Object.create(EventEmitter.prototype);
  ClientRequest.prototype.setHeader = function (k, v) { this._headers[k] = String(v); };
  ClientRequest.prototype.write = function (d) { this._body.push(typeof d === 'string' ? Buffer.from(d) : d); return true; };
  ClientRequest.prototype.end = function (d) { if (d !== undefined) this.write(d); return this; };
  ClientRequest.prototype.destroy = function () {};
  function request(url, opts, cb) {
    if (typeof url === 'object' && url !== null && !(url instanceof String)) {
      if (typeof url.href === 'string') url = url.href;
      else { if (typeof opts === 'function') cb = opts; opts = url; url = (url.protocol || 'http:') + '//' + (url.hostname || url.host || '127.0.0.1') + (url.port ? ':' + url.port : '') + (url.path || '/'); }
    }
    if (typeof opts === 'function') { cb = opts; opts = {}; }
    var req = new ClientRequest(String(url), (opts && opts.method) || 'GET', cb);
    if (opts && opts.headers) Object.keys(opts.headers).forEach(function (k) { req.setHeader(k, opts.headers[k]); });
    if (cb) req.on('response', cb);
    return req;
  }
  function get(url, opts, cb) { var r = request(url, opts, cb); r.end(); return r; }
  builtins['http'] = { createServer: function (h) { return new Server(h); }, request: request, get: get, IncomingMessage: IncomingMessage, ServerResponse: ServerResponse };
  builtins['https'] = builtins['http'];

  // ---- child_process -----------------------------------------------------------------
  var procs = {};
  function spawn(cmd, args, opts) {
    if (!Array.isArray(args)) { opts = args; args = []; }
    opts = opts || {};
    var cp = new EventEmitter();
    cp.stdout = new Readable(); cp.stderr = new Readable();
    cp.stdin = Object.assign(new EventEmitter(), {
      destroyed: false,
      write: function (d) {   // to one that has ended: an 'error' later, as in Node, never a throw
        try { if (cp.stdin.destroyed) throw new Error('write EPIPE'); call('child.write', { id: cp._id, b64: toB64(typeof d === 'string' ? Buffer.from(d) : d) }); return true; }
        catch (e) { cp.stdin.destroyed = true; setTimeoutShim(function () { if (cp.stdin.listenerCount('error')) cp.stdin.emit('error', e); }, 0); return false; }
      },
      end: function () { if (!cp.stdin.destroyed) { cp.stdin.destroyed = true; try { call('child.end', { id: cp._id }); } catch (e) { /* it has ended */ } } },
    });
    cp.exitCode = null; cp.signalCode = null;
    cp.kill = function (sig) { if (cp._id && cp.exitCode === null && cp.signalCode === null) call('child.kill', { id: cp._id, signal: sig || 'SIGTERM' }); return true; };
    var r;
    try {
      r = call('child.spawn', { cmd: cmd, args: args, cwd: opts.cwd, env: opts.env });
    } catch (e) {
      setTimeoutShim(function () { cp.emit('error', e); }, 0);
      return cp;
    }
    cp._id = r.id; cp.pid = r.pid;
    procs[r.id] = cp;
    return cp;
  }
  function execFile(cmd, args, opts, cb) {
    if (typeof args === 'function') { cb = args; args = []; opts = {}; }
    else if (typeof opts === 'function') { cb = opts; opts = {}; }
    var out = [], errs = [], cp = spawn(cmd, args, opts);
    var timer = null;
    if (opts && opts.timeout) {
      timer = setTimeoutShim(function () { timedOut = true; cp.kill(opts.killSignal || 'SIGTERM'); }, opts.timeout);
    }
    var timedOut = false;
    cp.stdout.on('data', function (d) { out.push(d); });
    cp.stderr.on('data', function (d) { errs.push(d); });
    cp.on('error', function (e) { cb && cb(e, '', ''); cb = null; });
    cp.on('close', function (code) {
      if (timer !== null) clearTimeoutShim(timer);
      if (!cb) return;
      var so = out.join(''), se = errs.join('');
      var e = code === 0 && !timedOut ? null : Object.assign(new Error('Command failed: ' + cmd), { code: code, stdout: so, stderr: se, killed: timedOut });
      cb(e, so, se);
    });
    return cp;
  }
  var child_process = { spawn: spawn, execFile: execFile };

  // ---- readline (line splitting over a readable) ------------------------------------------
  var readline = {
    createInterface: function (opts) {
      var rl = new EventEmitter(), buf = '';
      opts.input.setEncoding && opts.input.setEncoding('utf8');
      opts.input.on('data', function (d) {
        buf += d;
        var i;
        while ((i = buf.indexOf('\n')) >= 0) { var line = buf.slice(0, i); buf = buf.slice(i + 1); rl.emit('line', line.replace(/\r$/, '')); }
      });
      opts.input.on('end', function () { if (buf) rl.emit('line', buf); buf = ''; rl.emit('close'); });
      rl.close = function () { rl.emit('close'); };
      return rl;
    },
  };

  // ---- process / console -------------------------------------------------------------
  var processObj = {
    env: {}, argv: ['cora'], platform: 'darwin', arch: os.arch(), versions: { node: '0' },
    get execPath() { return info().execPath; },
    cwd: function () { return ''; }, exitCode: undefined,
  };
  var console = {
    log: function () { global.__log && global.__log('log', Array.prototype.slice.call(arguments).map(String).join(' ')); },
    info: function () { console.log.apply(null, arguments); },
    warn: function () { global.__log && global.__log('warn', Array.prototype.slice.call(arguments).map(String).join(' ')); },
    error: function () { global.__log && global.__log('error', Array.prototype.slice.call(arguments).map(String).join(' ')); },
    debug: function () {},
  };

  Object.assign(builtins, {
    fs: fs, os: os, crypto: crypto, events: EventEmitter, child_process: child_process,
    readline: readline, url: { pathToFileURL: pathToFileURL }, timers: { setTimeout: setTimeoutShim, clearTimeout: clearTimeoutShim, setInterval: setIntervalShim, clearInterval: clearTimeoutShim },
    buffer: { Buffer: Buffer },
  });
  builtins['fs/promises'] = fs.promises;

  var cache = {};
  // Source is read from disk on first use. `__LIB` is the directory of the lib/ shims.
  function readSource(file) {
    try {
      return utf8String(fromB64(call('fs.read', { p: file })));
    } catch (e) {
      return undefined;
    }
  }
  function isFile(file) {
    try { return call('fs.stat', { p: file }).isFile; } catch (e) { return false; }
  }

  function dirname(p) { var i = p.lastIndexOf('/'); return i <= 0 ? '/' : p.slice(0, i); }
  function normalize(p) {
    var abs = p.charAt(0) === '/', parts = [];
    p.split('/').forEach(function (s) {
      if (s === '' || s === '.') return;
      if (s === '..') { if (parts.length && parts[parts.length - 1] !== '..') parts.pop(); else if (!abs) parts.push('..'); }
      else parts.push(s);
    });
    return (abs ? '/' : '') + parts.join('/') || (abs ? '/' : '.');
  }
  function loadFile(file) {
    if (cache[file]) return cache[file].exports;
    var src = readSource(file);
    if (src === undefined) throw new Error("Cannot find module '" + file + "'");
    var module = { exports: {}, filename: file };
    cache[file] = module;
    if (/\.json$/.test(file)) { module.exports = JSON.parse(src); return module.exports; }
    var fn = new Function('module', 'exports', 'require', '__filename', '__dirname', src + '\n//# sourceURL=' + file);
    fn.call(module.exports, module, module.exports, makeRequire(dirname(file)), file, dirname(file));
    return module.exports;
  }
  function resolveFile(base) {
    var cands = [base, base + '.js', base + '.json', base + '/index.js'];
    for (var i = 0; i < cands.length; i++) if (isFile(cands[i])) return cands[i];
    return null;
  }
  function makeRequire(dir) {
    return function require(name) {
      if (name.indexOf('node:') === 0) name = name.slice(5);
      if (name.charAt(0) === '.' || name.charAt(0) === '/') {
        var base = normalize(name.charAt(0) === '/' ? name : dir + '/' + name);
        var file = resolveFile(base);
        if (!file) throw new Error("Cannot find module '" + name + "' from " + dir);
        return loadFile(file);
      }
      if (name === 'path') return loadFile(global.__LIB + '/path.js');
      if (name === 'assert' || name === 'assert/strict') return loadFile(global.__LIB + '/assert.js');
      if (name === 'test' || name === 'node:test') return loadFile(global.__LIB + '/node-test.js');
      if (builtins[name] !== undefined && builtins[name] !== null) return builtins[name];
      if (name === 'electron') return global.__electron || {};
      throw new Error("Module '" + name + "' is not provided by the Cora host");
    };
  }

  // The parts of URL the shared modules read (web and file addresses).
  function URL(text) {
    var m = /^([a-z][a-z0-9+.-]*:)(?:\/\/(?:([^\/?#@]*)@)?(\[[^\]]*\]|[^\/?#:]*)(?::(\d*))?)?([^?#]*)(\?[^#]*)?(#.*)?$/i.exec(String(text).trim());
    if (!m || (/^(https?|ws|wss):$/i.test(m[1]) && !m[3])) throw new TypeError('Invalid URL');
    this.protocol = m[1].toLowerCase(); this.hostname = (m[3] || '').toLowerCase(); this.port = m[4] || '';
    this.host = this.hostname + (this.port ? ':' + this.port : '');
    this.pathname = m[5] || (this.hostname ? '/' : ''); this.search = m[6] && m[6] !== '?' ? m[6] : ''; this.hash = m[7] && m[7] !== '#' ? m[7] : '';
    this.origin = this.protocol + '//' + this.host;
    this.href = this.protocol + (m[3] !== undefined ? '//' + (m[2] ? m[2] + '@' : '') + this.host : '') + this.pathname + this.search + this.hash;
  }
  URL.prototype.toString = function () { return this.href; };
  if (!global.URL) global.URL = URL;
  global.global = global;
  // Stack traces in JSC omit the "Name: message" header that Node prints; add it so logs match.
  (function () {
    var OrigError = global.Error;
    function WrappedError(message, options) {
      var e = new OrigError(message, options);
      var head = e.name + (e.message ? ': ' + e.message : '');
      if (typeof e.stack === 'string' && e.stack.indexOf(head) !== 0) e.stack = head + '\n' + e.stack;
      return e;
    }
    WrappedError.prototype = OrigError.prototype;
    WrappedError.captureStackTrace = OrigError.captureStackTrace;
    global.Error = WrappedError;
  })();
  // Global fetch on top of the host HTTP client (status, headers, text/json/arrayBuffer).
  function Headers(init) { this._h = {}; var self = this; Object.keys(init || {}).forEach(function (k) { self._h[k.toLowerCase()] = String(init[k]); }); }
  Headers.prototype.get = function (k) { var v = this._h[String(k).toLowerCase()]; return v === undefined ? null : v; };
  global.fetch = function (url, opts) {
    opts = opts || {};
    return new Promise(function (resolve, reject) {
      var req = request(String(url), { method: opts.method || 'GET', headers: opts.headers || {} }, function (res) {
        var chunks = [];
        res.on('data', function (c) { chunks.push(typeof c === 'string' ? Buffer.from(c) : c); });
        res.on('end', function () {
          var ok = res.statusCode >= 200 && res.statusCode < 300;
          if (res._file) {   // large: left in a file, see http.request in host.rs
            var from = fs.createReadStream(res._file); from._temp = true;
            var bytes = function () { var b = fs.readFileSync(res._file); fs.rmSync(res._file); return b; };
            if (!ok) fs.rmSync(res._file);
            resolve({ ok: ok, status: res.statusCode, headers: new Headers(res.headers), body: ok ? from : null,
              text: async function () { return utf8String(bytes()); }, json: async function () { return JSON.parse(utf8String(bytes())); }, arrayBuffer: async function () { return Uint8Array.from(bytes()).buffer; } });
            return;
          }
          var body = Buffer.concat(chunks);
          resolve({
            ok: res.statusCode >= 200 && res.statusCode < 300,
            status: res.statusCode,
            headers: new Headers(res.headers),
            body: Readable.from([body]),
            text: async function () { return utf8String(body); },
            json: async function () { return JSON.parse(utf8String(body)); },
            arrayBuffer: async function () { return Uint8Array.from(body).buffer; },
          });
        });
      });
      req._keepsFile = true;
      req.on('error', reject);
      if (opts.body !== undefined) req.write(typeof opts.body === 'string' ? Buffer.from(opts.body) : opts.body);
      req.end();
    });
  };
  global.require = makeRequire('/');
  global.Buffer = Buffer;
  global.console = console;
  global.process = processObj;
  global.setTimeout = setTimeoutShim;
  global.clearTimeout = clearTimeoutShim;
  global.setInterval = setIntervalShim;
  global.clearInterval = clearTimeoutShim;
  global.setImmediate = function (fn) { var a = Array.prototype.slice.call(arguments, 1); return setTimeoutShim.apply(null, [function () { fn.apply(null, a); }, 0]); };
  global.__timers = timers;
  global.__deliver = function (msg) {
    var ev = msg.ev;
    if (ev === 'timer') {
      var t = timers[msg.id];
      if (t) { delete timers[msg.id]; t.fn.apply(null, t.args); }
    } else if (ev === 'stdout' || ev === 'stderr') {
      var cp = procs[msg.id];
      if (cp) cp[ev]._push(fromB64(msg.b64));
    } else if (ev === 'ui') {
      global.__fromShell(msg);
    } else if (ev === 'req') {
      deliverReq(msg);
    } else if (ev === 'res') {
      var rq = pendingReq[msg.id];
      if (rq) {
        delete pendingReq[msg.id];
        var inc = new IncomingMessage();
        inc.statusCode = msg.status; inc.headers = msg.headers || {};
        var body = bufFromB64(msg.b64 || '');
        if (msg.file && rq._keepsFile) inc._file = msg.file;
        else if (msg.file) { try { body = fs.readFileSync(msg.file); fs.rmSync(msg.file); } catch (e) { rq.emit('error', e); return; } }
        rq.emit('response', inc);
        inc.emit('data', (inc._enc === 'utf8' || inc._enc === 'utf-8') ? utf8String(body) : body);
        inc.emit('end');
      }
    } else if (ev === 'reqerr') {
      var rq2 = pendingReq[msg.id];
      if (rq2) { delete pendingReq[msg.id]; rq2.emit('error', new Error(msg.message)); }
    } else if (ev === 'exit') {
      var p = procs[msg.id];
      if (p) { p.exitCode = msg.code; p.signalCode = msg.signal || null; p.stdin.destroyed = true; p.emit('exit', msg.code, p.signalCode); }
    } else if (ev === 'close') {
      var c = procs[msg.id];
      if (c) { delete procs[msg.id]; c.stdout._finish(); c.stderr._finish(); c.emit('close', c.exitCode, c.signalCode); }
    }
  };
  global.__log = function (level, text) { host('log', JSON.stringify({ level: level, text: text })); };
  global.__bootstrapRequire = function (file) { return loadFile(file); };
  global.__utf8 = { bytes: utf8Bytes, string: utf8String };
  global.__EventEmitter = EventEmitter;
})(this);
