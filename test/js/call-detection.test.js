// Call detection as main wires it: a fake detector (checkOnce + startWatcher),
// a fake notify that records what was shown, a recorded track(). Assertions
// are on the notifications shown, the Usage events sent and what was asked
// of the Recording session.
const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('events');
const { createCallDetection } = require('../../src/main/call-detection');
const { createDetector, TICK_BUDGET_MS } = require('../../src/meeting-detector');
const { fakeClock } = require('./fakes');

const MEET = { label: 'Google Meet', source: 'browser', url: 'https://meet.google.com/abc-defg-hij', confirmed: true, unanswered: [] };

function harness({ checkOnce = async () => null, check = null, capturing = false, clock = fakeClock(), onPrompted, prompt, onCallLive, paused = false } = {}) {
  const log = [];
  const shown = [];
  const started = [];
  const stopped = [];
  let watcher = null;
  const state = { capturing, paused };
  const detector = {
    checkOnce,
    // check(): { status, call }. Defaults to the checkOnce answer, found or empty.
    check: check || (async () => { const call = await checkOnce(); return { status: call ? 'found' : 'empty', call, unanswered: [] }; }),
    startWatcher(handlers) {
      watcher = handlers;
      return () => { watcher = null; log.push('watcher-stopped'); };
    },
  };
  let last = null;
  const notify = (opts, meta = {}) => {
    const n = new EventEmitter();
    last = n;
    n.show = () => { shown.push(opts); log.push(`shown:${opts.body}`); };
    if (meta.show !== false) n.show();
    n.opts = opts;
    return n;
  };
  const track = (name, payload) => log.push({ name, payload });
  const cd = createCallDetection({
    detector,
    notify,
    track,
    isCapturing: () => state.capturing,
    isPaused: () => state.paused,
    startRecording: (label) => started.push(label),
    stopRecording: (reason) => stopped.push(reason),
    clock,
    onPrompted,
    prompt,
    onCallLive,
  });
  return { cd, clock, log, shown, started, stopped, state, watcher: () => watcher, lastNotification: () => last };
}

test('a Call found by the poll sends call_detected, then offers to record it once', () => {
  const h = harness();
  h.cd.start();
  h.watcher().onDetected(MEET);
  h.watcher().onDetected(MEET);
  assert.deepEqual(h.log, [
    { name: 'call_detected', payload: { app: 'Google Meet', trigger: 'poll', confirmed: true, seconds_to_prompt: null } },
    'shown:Google Meet call detected. Start recording?',
  ]);
  assert.deepEqual(h.shown[0].actions, [{ type: 'button', text: 'Start Recording' }]);
});

test('clicking the notification or its Start Recording action starts a Recording labelled with the Call', () => {
  const h = harness();
  h.cd.start();
  h.watcher().onDetected({ ...MEET, label: 'Zoom', confirmed: false });
  assert.equal(h.shown.length, 1);
  h.lastNotification().emit('action');
  h.lastNotification().emit('click');
  assert.deepEqual(h.started, ['Zoom', 'Zoom']);
});

test('the mic turning on asks the detector once and reports signal mic', async () => {
  let asked = 0;
  const h = harness({ checkOnce: async () => { asked += 1; return { ...MEET, label: 'Slack Huddle', confirmed: false }; } });
  h.cd.start();
  await h.cd.onMicOn();
  assert.equal(asked, 1);
  assert.deepEqual(h.log[0], { name: 'call_detected', payload: { app: 'Slack Huddle', trigger: 'mic', confirmed: false, seconds_to_prompt: 0 } });
  assert.equal(h.shown.length, 1);
});

test('the mic-on check runs on the 8 s tick budget, not the detector\'s 20s default', async () => {
  const budgets = [];
  const h = harness({ check: async (o) => { budgets.push(o && o.budgetMs); return { status: 'empty', call: null, unanswered: [] }; } });
  await h.cd.onMicOn();
  assert.equal(budgets[0], TICK_BUDGET_MS);
  assert.equal(TICK_BUDGET_MS, 8000);
});

test('a mic-on check that finishes after mic-off is dropped: no prompt, no follow-up', async () => {
  let release;
  const h = harness({ check: () => new Promise((r) => { release = r; }) });
  const pending = h.cd.onMicOn();
  await h.clock.advance(0);
  await h.cd.onMicOff();
  release({ status: 'found', call: MEET, unanswered: [] });
  await pending;
  assert.deepEqual(h.log, []);
  assert.equal(h.shown.length, 0);

  let release2;
  const g = harness({ check: () => new Promise((r) => { release2 = r; }) });
  const pending2 = g.cd.onMicOn();
  await g.cd.onMicOff();
  release2({ status: 'empty', call: null, unanswered: [] });
  await pending2;
  assert.equal(g.clock.pendingTimers(), 0, 'no follow-up started for a mic that is off');
});

test('seconds_to_prompt is measured from the mic-on before this prompt, null once a Call has ended since', async () => {
  const h = harness();
  h.cd.start();
  await h.cd.onMicOn();            // mic on at t0, nothing found yet
  await h.clock.advance(7000);
  h.watcher().onDetected(MEET);    // first Call, 7 s after mic-on
  h.watcher().onEnded();           // Call ends, mic stays on
  await h.clock.advance(600000);
  h.watcher().onDetected({ ...MEET, label: 'Zoom' });
  const sent = h.log.filter((e) => e.name === 'call_detected').map((e) => e.payload.seconds_to_prompt);
  assert.deepEqual(sent, [7, null]);
});

test('the mic turning on with no Call shows nothing and sends nothing', async () => {
  const h = harness({ checkOnce: async () => null });
  h.cd.start();
  await h.cd.onMicOn();
  assert.deepEqual(h.log, []);
});

test('while a Recording is capturing, neither signal asks, tracks or notifies', async () => {
  let asked = 0;
  const h = harness({ capturing: true, checkOnce: async () => { asked += 1; return MEET; } });
  h.cd.start();
  await h.cd.onMicOn();
  h.watcher().onDetected(MEET);
  assert.equal(asked, 0);
  assert.deepEqual(h.log, []);
});

test('the Call ending stops a Recording started from its notification and lets the next Call be offered', () => {
  for (const how of ['click', 'action']) {
    const h = harness();
    h.cd.start();
    h.watcher().onDetected(MEET);
    h.lastNotification().emit(how);
    h.state.capturing = true;
    h.watcher().onEnded();
    assert.deepEqual(h.stopped, ['meeting-ended'], how);
    h.state.capturing = false;
    h.watcher().onDetected(MEET);
    assert.equal(h.shown.length, 2, how);
  }
});

test('the Call ending leaves a Recording started elsewhere running', () => {
  const h = harness();
  h.cd.start();
  h.watcher().onDetected(MEET);
  h.state.capturing = true;
  h.watcher().onEnded();
  assert.deepEqual(h.stopped, []);

  const manual = harness({ capturing: true });
  manual.cd.start();
  manual.watcher().onDetected(MEET);
  manual.watcher().onEnded();
  assert.deepEqual(manual.stopped, []);
});

test('once mic-off has stopped a notification-started Recording, a later Call ending leaves a manual one running', () => {
  const h = harness();
  h.cd.start();
  h.watcher().onDetected(MEET);
  h.lastNotification().emit('click');
  h.state.capturing = true;
  h.cd.onMicOff();
  assert.deepEqual(h.stopped, ['mic-off']);
  h.watcher().onEnded();
  assert.deepEqual(h.stopped, ['mic-off']);
});

test('the mic going off stops a capturing Recording and lets the next Call be offered', async () => {
  const h = harness({ checkOnce: async () => MEET });
  h.cd.start();
  await h.cd.onMicOn();
  h.cd.onMicOff();
  assert.deepEqual(h.stopped, []);
  await h.cd.onMicOn();
  assert.equal(h.shown.length, 2);
  h.state.capturing = true;
  h.cd.onMicOff();
  assert.deepEqual(h.stopped, ['mic-off']);
  h.lastNotification().emit('click');
  h.cd.onMicOff();
  assert.deepEqual(h.stopped, ['mic-off', 'mic-off'], 'a notification-started Recording stops on mic-off too');
});

test('the Call ending with nothing capturing stops nothing', () => {
  const h = harness();
  h.cd.start();
  h.watcher().onEnded();
  assert.deepEqual(h.stopped, []);
});

test('a browser that cannot be asked sends detect_fallback js_events_off once per run, and no banner', async (t) => {
  // The real detector, fed a Meet tab that never answers on every poll.
  t.mock.timers.enable({ apis: ['setInterval'] });
  t.mock.method(console, 'log', () => {});
  const raw = 'PROCESSES:Finder\nURLS:https://meet.google.com/abc-defg-hij\nSNAPSHOT:Google Chrome|https://meet.google.com/abc-defg-hij|null';
  const shown = [];
  const events = [];
  const fallbacks = [];
  const notify = (opts) => { shown.push(opts); const n = new EventEmitter(); n.show = () => {}; return n; };
  const cd = createCallDetection({
    detector: createDetector({ run: async () => raw }),
    notify,
    track: (name, payload) => events.push({ name, payload }),
    isCapturing: () => false,
    startRecording: () => {},
    stopRecording: () => {},
    onFallback: (f) => fallbacks.push(f),
  });
  const stop = cd.start();
  for (let i = 0; i < 3; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
    t.mock.timers.tick(20000);
  }
  stop();
  assert.deepEqual(shown.filter((n) => !n.actions), []);
  assert.deepEqual(events.filter((e) => e.name === 'detect_fallback'), [{ name: 'detect_fallback', payload: { reason: 'js_events_off' } }]);
  assert.deepEqual(fallbacks, [{ reason: 'js_events_off', apps: ['Google Chrome'] }]);
});

test('a restarted watcher does not repeat detect_fallback in the same run', () => {
  const h = harness();
  h.cd.start()();
  h.cd.start();
  h.watcher().onUnanswered(['Safari']);
  h.cd.start();
  h.watcher().onUnanswered(['Safari']);
  assert.equal(h.log.filter((e) => e.name === 'detect_fallback').length, 1);
  assert.equal(h.shown.length, 0);
});

test('Accessibility untrusted, seen by the mic-on check or the poll, sends detect_fallback ax_untrusted once', async () => {
  const fallback = { reason: 'ax_untrusted', apps: ['Zoom'] };
  const fallbacks = [];
  const h = harness({ check: async () => ({ status: 'empty', call: null, unanswered: [], fallback }) });
  h.cd = createCallDetection({
    detector: { check: async () => ({ status: 'empty', call: null, unanswered: [], fallback }), startWatcher: (handlers) => { h.w = handlers; return () => {}; } },
    notify: () => { throw new Error('no banner'); }, track: (name, payload) => h.log.push({ name, payload }),
    isCapturing: () => false, startRecording: () => {}, stopRecording: () => {}, clock: h.clock,
    onFallback: (f) => fallbacks.push(f),
  });
  h.cd.start();
  await h.cd.onMicOn();
  h.w.onFallback(fallback);
  assert.deepEqual(h.log.filter((e) => e.name === 'detect_fallback'), [{ name: 'detect_fallback', payload: { reason: 'ax_untrusted' } }]);
  assert.deepEqual(fallbacks, [fallback]);
});

test('closing the prompt sends call_prompt_action with start, dismiss or expired', () => {
  const closed = (act) => {
    const h = harness({ capturing: false, prompt: { show() {}, hide() {} } });
    h.cd.start();
    h.watcher().onDetected(MEET);
    act(h);
    return h.log.filter((e) => e.name === 'call_prompt_action');
  };
  assert.deepEqual(closed((h) => h.cd.promptAction('start')), [{ name: 'call_prompt_action', payload: { action: 'start' } }]);
  assert.deepEqual(closed((h) => h.cd.promptAction('dismiss')), [{ name: 'call_prompt_action', payload: { action: 'dismiss' } }]);
  assert.deepEqual(closed((h) => h.watcher().onEnded()), [{ name: 'call_prompt_action', payload: { action: 'expired' } }]);
});

// Green-room follow-up: the mic is on, no live Call yet (Green room); re-check
// every 3s for 2 minutes from mic-on.
function sequence(results) {
  let i = 0;
  const calls = { n: 0 };
  const check = async () => { calls.n += 1; return results[Math.min(i++, results.length - 1)]; };
  return { check, calls };
}
const EMPTY = { status: 'empty', call: null, unanswered: [] };
const FOUND = { status: 'found', call: MEET, unanswered: [] };

test('follow-up: clicking Join after mic-on prompts on the next 3s re-check, as trigger followup', async () => {
  const s = sequence([EMPTY, EMPTY, FOUND]);
  const prompted = [];
  const h = harness({ check: s.check, onPrompted: (p) => prompted.push(p) });
  h.cd.start();
  await h.cd.onMicOn();
  assert.equal(h.shown.length, 0);
  await h.clock.advance(2999);
  assert.equal(s.calls.n, 1, 'no re-check before 3s');
  await h.clock.advance(1);
  assert.equal(h.shown.length, 0);
  await h.clock.advance(3000);
  assert.equal(h.shown.length, 1);
  assert.deepEqual(h.log[0], { name: 'call_detected', payload: { app: 'Google Meet', trigger: 'followup', confirmed: true, seconds_to_prompt: 6 } });
  assert.deepEqual(prompted, [{ call: MEET, signal: 'followup', secondsFromMicOn: 6 }]);
  const n = s.calls.n;
  await h.clock.advance(30000);
  assert.equal(s.calls.n, n, 'stops once the Call is found');
});

test('follow-up: stops after 2 minutes from mic-on, leaving only the poll', async () => {
  const s = sequence([EMPTY]);
  const h = harness({ check: s.check });
  h.cd.start();
  await h.cd.onMicOn();
  await h.clock.advance(120000);
  assert.equal(s.calls.n, 1 + 40, 'mic-on check plus a re-check every 3s for 120s');
  await h.clock.advance(60000);
  assert.equal(s.calls.n, 41);
  assert.equal(h.clock.pendingTimers(), 0);
});

test('follow-up: stops when the mic goes off', async () => {
  const s = sequence([EMPTY]);
  const h = harness({ check: s.check });
  h.cd.start();
  await h.cd.onMicOn();
  await h.clock.advance(3000);
  h.cd.onMicOff();
  await h.clock.advance(60000);
  assert.equal(s.calls.n, 2);
});

test('follow-up: stops when a Recording starts', async () => {
  const s = sequence([EMPTY]);
  const h = harness({ check: s.check });
  h.cd.start();
  await h.cd.onMicOn();
  h.cd.onRecordingStarted();
  await h.clock.advance(60000);
  assert.equal(s.calls.n, 1);
});

test('follow-up: a Call found by the poll ends it, and Dismiss or Start leaves it ended', async () => {
  for (const action of ['dismiss', 'start']) {
    const s = sequence([EMPTY]);
    const h = harness({ check: s.check });
    h.cd.start();
    await h.cd.onMicOn();
    h.watcher().onDetected(MEET);
    assert.equal(h.clock.pendingTimers(), 0);
    h.cd.promptAction(action);
    await h.clock.advance(60000);
    assert.equal(s.calls.n, 1);
  }
});

test('follow-up: never overlaps, and a failed check keeps it going', async () => {
  let inflight = 0;
  let maxInflight = 0;
  let n = 0;
  const check = async () => {
    n += 1;
    inflight += 1;
    maxInflight = Math.max(maxInflight, inflight);
    await new Promise((r) => setImmediate(r));
    inflight -= 1;
    if (n === 3) return FOUND;
    return n === 2 ? { status: 'failed', call: null, unanswered: [] } : EMPTY;
  };
  const h = harness({ check });
  h.cd.start();
  await h.cd.onMicOn();
  await h.clock.advance(9000);
  assert.equal(maxInflight, 1);
  assert.equal(h.shown.length, 1);
});

test('follow-up: asks with the 8 s tick budget, and does not run while a Recording is capturing', async () => {
  const budgets = [];
  const h = harness({ check: async (o) => { budgets.push(o && o.budgetMs); return EMPTY; } });
  h.cd.start();
  await h.cd.onMicOn();
  await h.clock.advance(3000);
  assert.equal(budgets[1], TICK_BUDGET_MS);
  const c = harness({ capturing: true, check: async () => EMPTY });
  await c.cd.onMicOn();
  assert.equal(c.clock.pendingTimers(), 0);
});

// Under 16 GB main holds the Processing queue while a Call is live (also when
// it is not being recorded), so processing never competes with the call.
test('onCallLive reports a Call found, recorded or not, and its end', async () => {
  const live = [];
  const h = harness({ checkOnce: async () => MEET, onCallLive: (v) => live.push(v) });
  h.cd.start();
  h.watcher().onDetected(MEET);
  h.watcher().onDetected(MEET);
  assert.equal(h.cd.isCallLive(), true);
  h.watcher().onEnded();
  assert.equal(h.cd.isCallLive(), false);
  h.state.capturing = true;
  h.watcher().onDetected(MEET);  // a Call while capturing is still a live Call
  await h.cd.onMicOff();
  assert.deepEqual(live, [true, false, true, false]);
});

// ---- the apps macOS says use the microphone (MIC_APPS) ----
const SLACK = ['com.tinyspeck.slackmacgap.helper'];
const nothing = async () => ({ status: 'empty', call: null, unanswered: [] });

test('Slack using the microphone is a Call at once, though its windows show nothing yet', () => {
  const h = harness({ check: nothing });
  h.cd.onMicApps([]);
  h.cd.onMicApps(SLACK);
  h.cd.onMicApps([...SLACK, 'com.google.Chrome.helper']);
  assert.deepEqual(h.shown.map((n) => n.body), ['Slack Huddle call detected. Start recording?']);
  assert.equal(h.log.find((l) => l.name === 'call_detected').payload.trigger, 'mic');
});

test('other call apps are named too; dictation and Granola are not calls', async () => {
  for (const [id, label] of [['us.zoom.xos', 'Zoom'], ['com.microsoft.teams2.helper', 'Microsoft Teams'], ['com.cisco.webexmeetingsapp', 'Webex'], ['net.whatsapp.WhatsApp', 'WhatsApp'], ['com.apple.avconferenced', 'FaceTime']]) {
    const h = harness({ check: nothing });
    h.cd.onMicApps([id]);
    await h.clock.advance(15000);
    assert.match(h.shown[0].body, new RegExp(`^${label} `));
  }
  const h = harness({ check: nothing });
  h.cd.onMicApps(['com.apple.VoiceMemos', 'com.granola.app.helper', 'com.tinyspeck.slackmacgapother']);
  assert.equal(h.shown.length, 0);
});

test('Teams merely open is no Call where macOS names the apps on the microphone', async () => {
  const teams = async () => ({ status: 'found', call: { label: 'Microsoft Teams', confirmed: false, micGated: true }, unanswered: [] });
  const told = harness({ check: teams });
  told.cd.onMicApps([]);
  await told.cd.onMicOn();
  assert.equal(told.shown.length, 0);
  const older = harness({ check: teams });
  await older.cd.onMicOn();
  assert.equal(older.shown.length, 1);
});

test('the call app letting go of the microphone hides an unanswered prompt', () => {
  const h = harness({ check: nothing });
  h.cd.onMicApps(SLACK);
  h.cd.onMicApps([]);
  assert.equal(h.cd.isCallLive(), false);
  h.cd.onMicApps(SLACK);
  assert.equal(h.shown.length, 2);
});

test('a voice message in WhatsApp is no Call', async () => {
  const h = harness({ check: nothing });
  h.cd.onMicApps(['net.whatsapp.WhatsApp']);
  await h.clock.advance(8000);
  h.cd.onMicApps([]);
  await h.clock.advance(20000);
  assert.equal(h.shown.length, 0);
});

test('muting and unmuting a Call the user said no to does not ask again; the next Call does', async () => {
  const h = harness({ check: nothing, prompt: { show() {}, hide() {} } });
  h.cd.onMicApps(SLACK);
  h.cd.promptAction('dismiss');
  h.cd.onMicApps([]); h.cd.onMicOff();
  await h.clock.advance(5000);
  h.cd.onMicApps(SLACK);
  await h.clock.advance(60000);
  assert.equal(h.log.filter((l) => l.name === 'call_detected').length, 1);
  h.cd.onMicApps([]);
  await h.clock.advance(20000);
  h.cd.onMicApps(SLACK);
  assert.equal(h.log.filter((l) => l.name === 'call_detected').length, 2);
});

test('muting while the Recording is paused does not end it', () => {
  const h = harness({ check: nothing });
  h.cd.onMicApps(SLACK);
  h.lastNotification().emit('action');
  h.state.paused = true;
  h.cd.onMicApps([]); h.cd.onMicOff();
  assert.deepEqual(h.stopped, []);
});

function recordingFromPrompt(check) {
  const h = harness({ check });
  h.cd.onMicApps(SLACK);
  h.lastNotification().emit('action');
  h.state.capturing = true;
  h.cd.onRecordingStarted();
  h.cd.onMicApps([]);
  return h;
}

test('a huddle that is over stops the Recording the prompt started', async () => {
  const h = recordingFromPrompt(nothing);
  await h.clock.advance(5000);
  await h.clock.advance(5000);
  assert.deepEqual(h.stopped, []);
  await h.clock.advance(5000);
  assert.deepEqual(h.stopped, ['meeting-ended']);
});

test('muted is not over: the huddle is still there, or the microphone comes back', async () => {
  const still = recordingFromPrompt(async () => ({ status: 'found', call: { label: 'Slack Huddle', confirmed: true }, unanswered: [] }));
  await still.clock.advance(120000);
  assert.deepEqual(still.stopped, []);
  const back = recordingFromPrompt(nothing);
  await back.clock.advance(5000);
  back.cd.onMicApps(SLACK);
  await back.clock.advance(120000);
  assert.deepEqual(back.stopped, []);
});

test('where Cora cannot tell, it asks once and goes on recording', async () => {
  const h = recordingFromPrompt(async () => ({ status: 'failed', call: null, unanswered: [] }));
  for (let i = 0; i < 40; i++) await h.clock.advance(5000);
  assert.deepEqual(h.stopped, []);
  assert.equal(h.shown.filter((n) => n.title === 'Cora is still recording').length, 1);
});

test('a call that ends while paused ends the Recording it started; a later one is not the prompt\'s', () => {
  const h = harness();
  h.cd.start();
  h.watcher().onDetected(MEET);
  h.lastNotification().emit('action');
  h.state.paused = true;
  h.watcher().onEnded();
  assert.deepEqual(h.stopped, ['meeting-ended']);
  const later = harness();
  later.cd.start();
  later.watcher().onDetected(MEET);
  later.lastNotification().emit('action');
  later.cd.onRecordingStopped();
  later.state.capturing = true;
  later.watcher().onEnded();
  assert.deepEqual(later.stopped, []);
});

// ---- the apps macOS says play sound (SOUND_APPS): Teams, Webex, WhatsApp, FaceTime, Discord ----

const TEAMS = ['com.microsoft.teams2'];
function teamsCall({ prompted = true } = {}) {
  const h = harness();
  h.cd.onMicApps(TEAMS);
  h.cd.onSoundApps([...TEAMS, 'com.spotify.client']);
  if (prompted) h.lastNotification().emit('action');
  h.cd.onRecordingStarted();
  h.state.capturing = true;
  return h;
}

test('leaving a Teams call stops the Recording the prompt started, half a minute after its sound closes', async () => {
  const h = teamsCall();
  h.cd.onMicApps([]);
  h.cd.onSoundApps(['com.spotify.client']);
  await h.clock.advance(29000);
  h.cd.onSoundApps([]);   // another app's sound changes nothing
  assert.deepEqual(h.stopped, []);
  await h.clock.advance(1000);
  assert.deepEqual(h.stopped, ['meeting-ended']);
  assert.equal(h.shown.filter((n) => n.title === 'Cora is still recording').length, 0);
});

test('muted in a Teams call goes on, unasked, and the end is still seen', async () => {
  const h = teamsCall();
  h.cd.onMicApps([]);
  await h.clock.advance(1800000);
  assert.deepEqual(h.stopped, []);
  assert.equal(h.shown.filter((n) => n.title === 'Cora is still recording').length, 0);
  h.cd.onSoundApps([]);
  await h.clock.advance(20000);
  h.cd.onSoundApps(TEAMS);   // only a change of headset
  await h.clock.advance(60000);
  h.cd.onMicApps(TEAMS); h.cd.onMicApps([]);
  assert.deepEqual(h.stopped, []);
  h.cd.onSoundApps([]);
  await h.clock.advance(30000);
  assert.deepEqual(h.stopped, ['meeting-ended']);
});

test('an app that closes its sound during a call, or never opened it, is only asked about', async () => {
  const gaps = teamsCall();
  gaps.cd.onSoundApps([]);
  await gaps.clock.advance(8000);
  gaps.cd.onSoundApps(TEAMS);
  gaps.cd.onMicApps([]); gaps.cd.onSoundApps([]);
  const silent = harness();
  silent.cd.onMicApps(TEAMS);
  silent.lastNotification().emit('action');
  silent.cd.onRecordingStarted();
  silent.state.capturing = true;
  silent.cd.onMicApps([]);
  for (const h of [gaps, silent]) {
    for (let i = 0; i < 30; i++) await h.clock.advance(5000);
    assert.deepEqual(h.stopped, []);
    assert.equal(h.shown.filter((n) => n.title === 'Cora is still recording').length, 1);
  }
});

test('a Recording started by hand is never stopped by a call app closing its sound; the user is asked', async () => {
  const h = teamsCall({ prompted: false });
  h.cd.onMicApps([]); h.cd.onSoundApps([]);
  await h.clock.advance(60000);
  assert.deepEqual(h.stopped, []);
  assert.equal(h.shown.filter((n) => n.title === 'Cora is still recording').length, 1);
});

test('a Teams call left while the Recording is paused ends it; stopped by hand, nothing more happens', async () => {
  const paused = teamsCall();
  paused.state.capturing = false; paused.state.paused = true;
  paused.cd.onMicApps([]); paused.cd.onSoundApps([]);
  await paused.clock.advance(30000);
  assert.deepEqual(paused.stopped, ['meeting-ended']);
  const byHand = teamsCall();
  byHand.cd.onMicApps([]);
  byHand.state.capturing = false; byHand.cd.onRecordingStopped();
  byHand.cd.onSoundApps([]);
  byHand.state.capturing = true;   // the next one, started by hand
  await byHand.clock.advance(120000);
  assert.deepEqual(byHand.stopped, []);
});

const SLACK_MIC = ['com.tinyspeck.slackmacgap.helper'];
const ZOOM_MIC = ['us.zoom.xos'];
const offered = (h) => h.shown.map((s) => s.label || s.body);
function panelHarness() {
  const h = harness({ prompt: { show: (c) => h.shown.push(c), hide() {} } });
  return h;
}

test('a Call in another app is offered whatever was said to the one before, and the refused one stays refused', async () => {
  const h = panelHarness();
  h.cd.onMicApps(SLACK_MIC);
  h.cd.promptAction('dismiss');
  h.cd.onMicApps([]);
  await h.clock.advance(3000);
  h.cd.onMicApps(ZOOM_MIC);
  assert.deepEqual(offered(h), ['Slack Huddle', 'Zoom']);
  h.cd.onMicApps(SLACK_MIC);   // unmuted for a word while in Zoom
  assert.deepEqual(offered(h), ['Slack Huddle', 'Zoom']);
  h.cd.onMicApps([]);
  h.cd.onMicOff();
  await h.clock.advance(60000);
  h.cd.onMicApps(SLACK_MIC);   // a new huddle later
  assert.deepEqual(offered(h), ['Slack Huddle', 'Zoom', 'Slack Huddle']);
});

test('from a recorded Call straight into one in another app: the first Recording ends and the second Call is offered', async () => {
  const h = panelHarness();
  h.stopped.push = (reason) => { h.state.capturing = false; return Array.prototype.push.call(h.stopped, reason); };
  h.cd.onMicApps(SLACK_MIC);
  h.cd.onSoundApps(SLACK_MIC);
  h.cd.promptAction('start');
  h.state.capturing = true;
  h.cd.onRecordingStarted();
  h.cd.onMicApps(ZOOM_MIC);    // Slack only muted: its sound is still open
  await h.clock.advance(20000);
  assert.deepEqual([...h.stopped], []);
  h.cd.onSoundApps(ZOOM_MIC);  // and now left
  await h.clock.advance(3000);
  assert.deepEqual([...h.stopped], ['meeting-ended']);
  assert.deepEqual(offered(h), ['Slack Huddle', 'Zoom']);
});

test('a Recording started by hand goes on from one call app to the next', async () => {
  const h = panelHarness();
  h.state.capturing = true;
  h.cd.onSoundApps(SLACK_MIC);
  h.cd.onMicApps(SLACK_MIC);
  h.cd.onSoundApps(ZOOM_MIC);
  h.cd.onMicApps(ZOOM_MIC);
  await h.clock.advance(20000);
  assert.deepEqual(h.stopped, []);
});

test('the banner of a Call that is over starts nothing', async () => {
  const h = harness({ prompt: { show() { throw new Error('panel down'); }, hide() {} } });
  h.cd.onMicApps(SLACK_MIC);
  const banner = h.lastNotification();
  h.cd.onMicApps([]);
  h.cd.onMicOff();
  await h.clock.advance(60000);
  banner.emit('action');
  assert.deepEqual(h.started, []);
  h.cd.onMicApps(ZOOM_MIC);
  h.lastNotification().emit('click');
  assert.deepEqual(h.started, ['Zoom']);
});
