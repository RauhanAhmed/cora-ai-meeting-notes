// Runs before any script of every Cora page. preload.js (shared with Electron) is evaluated as it is,
// with an `electron` whose ipcRenderer goes through the one command the pages may call.
(function () {
  const invoke = (cmd, args) => window.__TAURI_INTERNALS__.invoke(cmd, args);
  const listeners = {};
  const electron = {
    contextBridge: { exposeInMainWorld: (name, api) => Object.defineProperty(window, name, { value: Object.freeze(api) }) },
    ipcRenderer: {
      invoke: (channel, ...args) => invoke('cora_invoke', { channel, args: args.map((a) => (a === undefined ? null : a)) }),
      on: (channel, fn) => { (listeners[channel] = listeners[channel] || []).push(fn); },
    },
  };
  Object.defineProperty(window, '__coraDeliver', { value: (channel, args) => (listeners[channel] || []).forEach((fn) => fn({}, ...args)) });
  (function (require) {
/*PRELOAD*/
  })(() => electron);

  // WebKit ignores -webkit-app-region, which says where a page can be dragged by. Read it from the styles.
  const drag = [], still = [];
  function read(css) {
    for (const [, selectors, body] of css.replace(/\/\*[^]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      const region = /-webkit-app-region:\s*(no-)?drag/.exec(body);
      if (region) (region[1] ? still : drag).push(...selectors.split(',').map((s) => s.trim()));
    }
  }
  addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('style').forEach((s) => read(s.textContent));
    document.querySelectorAll('link[rel=stylesheet]').forEach((l) => fetch(l.href).then((r) => r.text()).then(read).catch(() => {}));
  });
  addEventListener('mousedown', (event) => {
    if (event.button !== 0 || !event.target.closest) return;
    if (event.target.closest('button, input, select, textarea, a, [contenteditable]')) return;
    if (still.some((s) => event.target.closest(s))) return;
    const on = drag.some((s) => {
      const bare = s.replace(/::?(before|after)$/, '');
      const el = event.target.closest(bare);
      return el && (bare === s || event.clientY - el.getBoundingClientRect().top < 40);   // ::before draws a 40 px top strip
    });
    if (!on) return;
    event.preventDefault();
    invoke('cora_drag', { zoom: event.detail === 2 });
  });
})();
