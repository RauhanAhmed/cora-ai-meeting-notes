const test = require('node:test');
const assert = require('node:assert/strict');
const { createPermissionRequests } = require('../../src/main/permissions');

function rig({ granted = [], grantsOnAsk = true, data = {}, version = '1.1.0' } = {}) {
  const state = { microphone: 'not-determined', screen: 'denied', accessibility: 'not-determined' };
  for (const name of granted) state[name] = 'granted';
  const prompts = [];
  const ask = Object.fromEntries(Object.keys(state).map((name) => [name, async () => {
    prompts.push(name);
    if (grantsOnAsk) state[name] = 'granted';
  }]));
  const waits = [];
  const requests = createPermissionRequests({
    status: async () => ({ ...state }), ask, version, wait: async (ms) => { waits.push(ms); },
    store: { get: (k) => data[k], set: (k, v) => { data[k] = v; } },
  });
  return { requests, prompts, state, data, waits };
}

test('asks only for what is missing, one after the other', async () => {
  const r = rig({ granted: ['microphone'] });
  assert.deepEqual(await r.requests.run(), ['screen', 'accessibility']);
  assert.deepEqual(r.prompts, ['screen', 'accessibility']);
});

test('someone who said no is asked again only by a new version', async () => {
  const data = {};
  const first = rig({ grantsOnAsk: false, data });
  await first.requests.run();
  assert.equal(first.prompts.length, 3);
  const again = rig({ grantsOnAsk: false, data });
  await again.requests.run();
  assert.deepEqual(again.prompts, []);
  const updated = rig({ grantsOnAsk: false, data, version: '1.2.0' });
  await updated.requests.run();
  assert.equal(updated.prompts.length, 3);
});

test('two callers share one round of prompts, and a failing prompt does not stop the rest', async () => {
  const r = rig();
  await Promise.all([r.requests.run(), r.requests.run()]);
  assert.deepEqual(r.prompts, ['microphone', 'screen', 'accessibility']);
  const state = { microphone: 'granted', screen: 'denied', accessibility: 'denied' };
  const prompts = [];
  const broken = createPermissionRequests({
    status: async () => state, version: '1', wait: async () => {}, store: { get() { throw new Error('x'); }, set() { throw new Error('x'); } },
    ask: { screen: async () => { throw new Error('no'); }, accessibility: async () => { prompts.push('ax'); state.accessibility = 'granted'; } },
  });
  await broken.run();
  assert.deepEqual(prompts, ['ax']);
});
