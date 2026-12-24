// The part of Electron's main-process API that src/main.js uses, on top of the Rust side
// (src/ui.rs), so the same main.js runs in both shells. `require('electron')` returns this.
'use strict';
const EventEmitter = require('events');
const path = require('path');
const { pathToFileURL } = require('url');

function native(op, args) {
  const r = JSON.parse(__host(`ui.${op}`, JSON.stringify(args || {})));
  if ('err' in r) throw new Error(r.err);
  return r.ok;
}
const pending = new Map();   // answers that arrive later, by id
let nextId = 1;
function later(op, args) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    try { native(op, { ...args, reply: id }); } catch (err) { pending.delete(id); reject(err); }
  });
}

const boot = native('boot');   // { name, version, packaged, resources, exe, userData, downloads, home, uiDir, systemVersion, translated, openedAtLogin }
Object.assign(process, { env: boot.env, pid: boot.pid, resourcesPath: boot.resources, getSystemVersion: () => boot.systemVersion, umask: (mask) => native('umask', { mask }) });
const quiet = { write: () => true, end() {} };
process.stdout = quiet;
process.stderr = quiet;

// ---- app ------------------------------------------------------------------------------
const app = new EventEmitter();
let quitting = false;
Object.assign(app, {
  name: boot.name, isPackaged: boot.packaged, runningUnderARM64Translation: boot.translated,
  getVersion: () => boot.version,
  getPath: (name) => ({ userData: boot.userData, exe: boot.exe, downloads: boot.downloads, home: boot.home }[name]),
  whenReady: () => Promise.resolve(),
  dock: { show: async () => native('dock', { visible: true }), hide: () => native('dock', { visible: false }), setIcon() {} },
  getLoginItemSettings: () => ({ openAtLogin: native('login.get'), wasOpenedAtLogin: boot.openedAtLogin }),
  setLoginItemSettings: ({ openAtLogin }) => native('login.set', { on: openAtLogin === true }),
  getAppMetrics: () => native('metrics').map((m) => ({ pid: m.pid, cpu: { percentCPUUsage: m.cpu }, memory: { workingSetSize: m.rssKb } })),
  relaunch: () => native('relaunch'),
  exit: (code) => native('exit', { code: code || 0 }),
  // As in Electron: before-quit listeners may cancel; nothing else holds the app open.
  quit() {
    if (quitting) return;
    const event = cancellable();
    app.emit('before-quit', event);
    if (event.defaultPrevented) return;
    quitting = true;
    setTimeout(() => native('exit', { code: 0 }), 50);   // lets the signals just sent to children go out
  },
});
const cancellable = () => ({ defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } });

// ---- windows --------------------------------------------------------------------------
const windows = new Map();   // by window id
const fileUrl = (file) => pathToFileURL(file).href;
// The two bar pages are files. Tauri serves them as cora://localhost/<name>; main.js knows them by file: URL.
const PAGE_SCHEME = 'cora://localhost/';
const shownUrl = (url) => (url.startsWith(PAGE_SCHEME) ? fileUrl(path.join(boot.uiDir, url.slice(PAGE_SCHEME.length))) : url);

class WebContents extends EventEmitter {
  constructor(id) { super(); this.id = id; this._loading = true; this._gone = false; this._held = []; }
  isLoading() { return this._loading; }
  isDestroyed() { return this._gone; }
  // What is sent while the page loads is handed over once it is there: the page asked for its state as
  // its scripts ran, and would miss a change made between that and the end of loading.
  send(channel, ...args) {
    if (this._gone) return;
    if (!this._loading) native('win.send', { win: this.id, channel, args });
    else { this._held.push([channel, args]); if (this._held.length > 200) this._held.shift(); }
  }
  _loaded() {
    this._loading = false;
    for (const [channel, args] of this._held.splice(0)) this.send(channel, ...args);
  }
  executeJavaScript(code) { return later('win.run', { win: this.id, code }); }
}

class BrowserWindow extends EventEmitter {
  constructor(o) {
    super();
    this.id = nextId++;
    this._kind = o.type === 'panel' ? 'panel' : 'main';
    this._visible = o.show !== false;
    this._gone = false;
    this.webContents = new WebContents(this.id);
    windows.set(this.id, this);
    native('win.create', {
      win: this.id, kind: this._kind, title: o.title || boot.name, width: o.width, height: o.height, x: o.x, y: o.y,
      minWidth: o.minWidth, minHeight: o.minHeight, show: this._visible, lights: o.trafficLightPosition, cookies,
    });
    if (this._visible) setTimeout(() => this.emit('show'), 0);
  }
  _load(url) {
    this.webContents._loading = true;
    this.webContents._held = [];
    native('win.load', { win: this.id, url });
    // WebKit reports no failed load: no finished page in a while counts as one.
    clearTimeout(this._loadTimer);
    this._loadTimer = setTimeout(() => { if (!this._gone && this.webContents._loading) this.webContents.emit('did-fail-load'); }, 10000);
  }
  loadURL(url) { this._load(url); }
  loadFile(file) { this._load(PAGE_SCHEME + path.basename(file)); }
  isDestroyed() { return this._gone; }
  isVisible() { return !this._gone && this._visible; }
  _setVisible(on, op) {
    if (this._gone) return;
    native(op, { win: this.id });
    if (this._visible === on) return;
    this._visible = on;
    this.emit(on ? 'show' : 'hide');
  }
  show() { this._setVisible(true, 'win.show'); }
  showInactive() { this._setVisible(true, 'win.showInactive'); }
  hide() { this._setVisible(false, 'win.hide'); }
  focus() { if (!this._gone) native('win.focus', { win: this.id }); }
  setSize(width, height) { if (!this._gone) native('win.size', { win: this.id, width, height }); }
  setBounds(b) { if (!this._gone) native('win.bounds', { win: this.id, ...b }); }
  setAlwaysOnTop() {}            // a panel already is, over full-screen apps and on every Space (win.create)
  setVisibleOnAllWorkspaces() {}
  destroy() {
    if (this._gone) return;
    this._gone = true; this._visible = false; this.webContents._gone = true;
    clearTimeout(this._loadTimer);
    windows.delete(this.id);
    native('win.destroy', { win: this.id });
    this.emit('closed');
  }
  static all() { return [...windows.values()]; }
  static getFocusedWindow() { return null; }   // the save panel is its own window
}

// ---- menus, menu bar icon ---------------------------------------------------------------
let clicks = {};   // item id -> its click, per menu
class Menu {
  constructor(items) { this.items = items; }
  static buildFromTemplate(items) { return new Menu(items); }
  _native(owner) {
    const mine = clicks[owner] = new Map();
    const walk = (items) => items.map((it) => {
      if (it.type === 'separator') return { type: 'separator' };
      const id = `${owner}:${mine.size}`;
      mine.set(id, it.click);
      return { id, label: it.label || '', enabled: it.enabled !== false, checked: Boolean(it.checked),
        type: it.submenu ? 'submenu' : (it.type === 'radio' || it.type === 'checkbox') ? 'check' : 'item', items: it.submenu ? walk(it.submenu) : undefined };
    });
    return walk(this.items);
  }
  popup({ window }) { native('menu.popup', { win: window.id, items: this._native('popup') }); }
}
class Tray {
  constructor(image) { native('tray.create', { icon: image.path }); this._shown = ''; }
  setToolTip(text) { native('tray.tip', { text }); }
  setContextMenu(menu) {
    const items = menu._native('tray');
    const json = JSON.stringify(items);
    if (json === this._shown) return;   // rebuilt on every state change; mostly the same
    this._shown = json;
    native('tray.menu', { items });
  }
}

// ---- the rest -----------------------------------------------------------------------------
const notifications = new Map();
class Notification extends EventEmitter {
  constructor(opts) { super(); this.opts = opts; this.id = `n${nextId++}`; }
  show() {
    notifications.set(this.id, this);
    if (notifications.size > 50) notifications.delete(notifications.keys().next().value);
    const { title, body, actions } = this.opts;
    native('notify', { id: this.id, title: title || '', body: body || '', action: actions && actions[0] ? actions[0].text : null });
  }
}

const handlers = new Map();
const ipcMain = { handle: (channel, fn) => handlers.set(channel, fn) };

const cookies = [];
const session = { defaultSession: {
  clearCache: async () => {},   // the local server sends no-store; nothing of it is cached
  setPermissionRequestHandler() {}, setPermissionCheckHandler() {},   // src/ui.rs refuses every page permission
  cookies: { set: async (c) => { cookies.push({ name: c.name, value: c.value, host: /^https?:\/\/([^/:]+)/.exec(c.url)[1] }); } },
} };

const point = (p) => ({ x: Math.round(p.x), y: Math.round(p.y) });
const screen = {
  getCursorScreenPoint: () => point(native('cursor')),
  getPrimaryDisplay: () => ({ bounds: native('displays')[0] }),
  getDisplayNearestPoint(p) {
    const far = (b) => Math.hypot(Math.max(b.x - p.x, 0, p.x - b.x - b.width), Math.max(b.y - p.y, 0, p.y - b.y - b.height));
    const all = native('displays');
    return all.length ? { bounds: all.reduce((a, b) => (far(b) < far(a) ? b : a)) } : null;
  },
};

const powerMonitor = new EventEmitter();
const dialog = {
  showErrorBox: (title, body) => native('dialog.error', { title, body }),
  showSaveDialog: (...a) => {
    const o = a[a.length - 1];
    return later('dialog.save', { title: o.title || '', folder: path.dirname(o.defaultPath), name: path.basename(o.defaultPath) })
      .then((filePath) => ({ canceled: !filePath, filePath: filePath || undefined }));
  },
};
const systemPreferences = {
  isTrustedAccessibilityClient: () => native('tcc.accessibility'),
  getMediaAccessStatus: (kind) => native('tcc.status', { kind }),
  askForMediaAccess: () => later('tcc.askMicrophone'),
};
const shell = { openExternal: async (url) => native('open', { url }) };
const nativeImage = { createFromPath: (file) => ({ path: file, setTemplateImage() {} }) };

// ---- what the Rust side reports ------------------------------------------------------------
const from = {
  reply({ id, value, error }) {
    const p = pending.get(id);
    pending.delete(id);
    if (p) error ? p.reject(new Error(error)) : p.resolve(value);
  },
  async invoke({ rid, win, url, channel, args }) {
    const answer = (ok, value) => native('answer', { rid, ok, value: value === undefined ? null : value });
    try {
      const handler = handlers.get(channel);
      if (!handler) throw new Error(`No handler registered for '${channel}'`);
      answer(true, await handler({ senderFrame: { url: shownUrl(url) }, sender: windows.get(win)?.webContents }, ...args));
    } catch (err) { answer(false, String((err && err.message) || err)); }
  },
  loaded({ win }) {
    const w = windows.get(win);
    if (!w) return;
    clearTimeout(w._loadTimer);
    w.webContents._loaded();
    w.webContents.emit('did-finish-load');
  },
  close({ win }) {
    const w = windows.get(win), event = cancellable();
    if (!w) return;
    w.emit('close', event);
    if (!event.defaultPrevented) w.destroy();
  },
  menu({ id }) { const fn = clicks[id.split(':')[0]]?.get(id); if (fn) fn(); },
  notification({ id, action }) { const n = notifications.get(id); if (n) { notifications.delete(id); n.emit(action ? 'action' : 'click'); } },
  activate() { app.emit('activate'); },
  quit() { app.quit(); },
  shutdown() { powerMonitor.emit('shutdown'); app.quit(); },
  resume() { powerMonitor.emit('resume'); },
};
globalThis.__fromShell = (msg) => from[msg.type](msg);

module.exports = { app, BrowserWindow, Tray, Menu, Notification, session, systemPreferences, shell, dialog, powerMonitor, screen, nativeImage, ipcMain };
