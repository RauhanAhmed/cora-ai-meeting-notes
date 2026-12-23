'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { recordingBarMenu, liveNotice } = require('../../src/main/recording-bar');
const { createLiveTranscript, isEcho } = require('../../src/recording/live-transcript');
const { createRecordingSession } = require('../../src/recording/session');
const { fakeClock, fakeHelpers, fakeApi } = require('./fakes');

const bar = {
  speech: [{ id: 'local:a/b', name: 'Nemotron', local: true, ready: true, current: true },
    { id: 'groq', name: 'Groq', local: false, ready: true, current: false },
    { id: 'openai', name: 'OpenAI', local: false, ready: false, current: false }],
  live: ['off', 'on_device_multilingual'], live_mode: 'off',
};

test('the menu says where speech goes, and an unconnected engine opens Settings instead', () => {
  const calls = [];
  const actions = Object.fromEntries(['speech', 'live', 'connect', 'shrink', 'hide'].map((k) => [k, (v) => calls.push([k, v])]));
  const menu = recordingBarMenu(bar, actions);
  const item = (text) => menu.find((m) => m.label && m.label.includes(text));
  assert.match(item('Groq').label, /sends the speech audio/);
  assert.equal(item('Nemotron').checked, true);
  item('Groq').click(); item('OpenAI').click(); item('30 languages').click(); item('Hide').click();
  assert.deepEqual(calls, [['speech', 'groq'], ['connect', undefined], ['live', 'on_device_multilingual'], ['hide', undefined]]);
  assert.deepEqual(recordingBarMenu(null, actions).map((m) => m.label), ['Shrink bar', 'Hide bar (keeps recording)']);
  assert.match(liveNotice('on_device_multilingual', { downloading: true }), /Downloading/);
});

test('a caption carries whoever spoke during it, not whoever answered', async () => {
  const clock = fakeClock();
  const captions = [];
  const live = createLiveTranscript({ key: 'r', mode: 'on_device_multilingual', clock, onCaption: (c) => captions.push(c) });
  const say = (start, end) => live.event({ type: 'liveText', track: 'sys', seg: start, start, end, text: 'words here', final: true, lagMs: 1000 });
  live.speaker('Asha Verma');
  await clock.advance(5000);
  live.speaker('Ravi Nair');   // answers as Asha's line is closed
  await clock.advance(400);
  say(0, 4.4);
  await clock.advance(4000);
  say(5, 8.4);
  assert.deepEqual(captions.map((c) => c.who), ['Asha Verma', 'Ravi Nair']);
  live.end();
});

test('captions turned on during a recording start at the next resume', async () => {
  const helpers = fakeHelpers();
  let mode = 'off';
  const session = createRecordingSession({ startHelper: helpers.startHelper, api: fakeApi(), clock: fakeClock(), queue: { enqueue() {} },
    live: { mode: async () => mode, helperOptions: (m) => ({ engine: m }), files: null } });
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  session.start({});
  await settle();
  assert.equal('live' in helpers.last().opts, false);
  mode = 'on_device_multilingual';
  await session.pause();
  await session.resume();
  await settle();
  assert.deepEqual(helpers.last().opts.live, { engine: 'on_device_multilingual' });
  assert.equal(session.state().live.mode, 'on_device_multilingual');
  await session.stop('user');
});

test('a captions setting that never answers does not hold up the recording', async () => {
  const helpers = fakeHelpers();
  const clock = fakeClock();
  const session = createRecordingSession({ startHelper: helpers.startHelper, api: fakeApi(), clock, queue: { enqueue() {} },
    live: { mode: () => new Promise(() => {}), helperOptions: (m) => ({ engine: m }), files: null } });
  session.start({});
  await clock.advance(3100);
  assert.equal('live' in helpers.last().opts, false);
  await session.stop('user');
});

test('a reply that repeats the question is kept; its echo is not', () => {
  const asked = [{ start: 8, end: 10, text: 'Can we ship the release on Friday?' }];
  assert.equal(isEcho('Yes we can ship the release on Friday', 10.8, 12.6, asked), false);
  assert.equal(isEcho('can we ship the release on friday', 8.25, 10.3, asked), true);
});
