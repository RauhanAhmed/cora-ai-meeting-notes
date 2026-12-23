// Asks macOS for the permissions Cora still needs, one at a time, so nobody has
// to look for them in System Settings. macOS decides what a prompt can do: the
// microphone is granted in the prompt; Screen & System Audio Recording and
// Accessibility only add Cora to their list, where the user turns the switch on.
//
//   createPermissionRequests({ status, ask, store, version, wait }) -> { run() }
//     status() -> Promise<{ microphone, screen, accessibility }>   ('granted' or not)
//     ask = { microphone, screen, accessibility }         show that prompt
//     store = { get, set }   when each was last asked: once per app version, so
//                            someone who said no is not asked at every launch
//     wait(ms)               resolves later; run() moves on once a permission is
//                            granted, or after GRANT_WAIT_MS without an answer
const ORDER = ['microphone', 'screen', 'accessibility'];
const POLL_MS = 1500;
const GRANT_WAIT_MS = 3 * 60 * 1000;

function createPermissionRequests({ status, ask, store, version, wait, log = () => {} }) {
  let running = null;

  async function requestAll() {
    const asked = [];
    for (const name of ORDER) {
      if ((await status())[name] === 'granted') continue;
      const key = `permission_asked_${name}`;
      let last;
      try { last = store.get(key); } catch { /* unreadable: ask */ }
      if (last === version) continue;
      try { store.set(key, version); } catch (err) { log(`not stored: ${err && err.message}`); }
      asked.push(name);
      try {
        await ask[name]();
      } catch (err) {
        log(`could not ask for ${name}: ${err && err.message}`);
        continue;
      }
      for (let waited = 0; waited < GRANT_WAIT_MS; waited += POLL_MS) {
        const now = (await status())[name];
        if (now === 'granted' || (name === 'microphone' && now === 'denied')) break; // answered
        await wait(POLL_MS);
      }
    }
    return asked;
  }

  // One run at a time: two callers share the prompts already on screen.
  return { run: () => (running = running || requestAll().finally(() => { running = null; })) };
}

module.exports = { createPermissionRequests };
