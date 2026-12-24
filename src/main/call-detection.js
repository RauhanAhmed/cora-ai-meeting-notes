// Call detection as Electron main uses it (see GLOSSARY.md, Call): one
// detector, two signals. The mic turning on asks the detector once (signal
// 'mic'); the watcher polls as a backstop (signal 'poll'). Each Call is
// offered once: a call_detected Usage event, then a notification whose click
// or action starts a Recording labelled with the Call. Main supplies the
// adapters; this module holds no Electron or HTTP of its own.

const { initialPromptState, promptStep } = require('./call-prompt-state');
const { createFollowup } = require('./call-followup');
const { callUsingMic, isAmong } = require('./mic-apps');
const { TICK_BUDGET_MS } = require('../meeting-detector');

const DISMISSED_MS = 20000;   // a dismissed Call that lets go of the microphone this briefly was only muted
const LEFT_LOOKS = 3;
const LEFT_CHECK_MS = 5000;   // between two looks at a call app that let go of the microphone
const LEFT_ASK_MS = 60000;    // then the user is asked, when Cora cannot tell
const SWITCH_MS = 3000;       // another call app on the microphone, and the recorded one silent, for this long: a new call
const QUIET_MS = 30000;       // an app off the microphone that has closed its sound this long has left the call
const SOUND_GAP_MS = 5000;    // an app that closes its sound this long during a call says nothing by it

// prompt (optional): { show(call), hide() } for the Call prompt panel; show may
// throw, which falls back to the macOS banner. onPromptClosed(action, call):
// action is 'start' | 'dismiss' | 'expired' (Call ended or a Recording started
// elsewhere). onPrompted({call, signal, secondsFromMicOn}) fires when a Call
// is offered (signal 'mic' | 'poll' | 'followup'; secondsFromMicOn is null when
// no mic-on is known): the hook for Usage events. clock = { now, setTimeout,
// clearTimeout } drives the green-room follow-up (injectable for tests). Main feeds the panel's buttons into promptAction(action) and
// recording starts into onRecordingStarted().
function createCallDetection({ detector, notify, startRecording, stopRecording, track, isCapturing, isPaused = () => false, prompt = null, onPromptClosed = () => {}, onPrompted = () => {}, onFallback = () => {}, onCallLive = () => {}, clock = { now: Date.now, setTimeout, clearTimeout } }) {
  let micOnAt = null;
  // Bumped on every mic-on and mic-off: a mic-on check that finishes under a
  // different token is stale (the mic went off meanwhile) and is dropped.
  let micToken = 0;
  const followup = createFollowup({
    check: async (opts) => checked(await detector.check(opts)),
    onFound: (call) => { if (counts(call)) detected(call, 'followup'); },
    timers: clock,
  });
  let promptState = initialPromptState();
  let currentCall = null;
  // A Call is live from the moment any signal finds one until it ends,
  // whether or not it is offered or recorded (main holds processing on a
  // Mac short of memory while one is live).
  let callLive = false;
  function setCallLive(value) {
    if (callLive === value) return;
    callLive = value;
    try { onCallLive(value); } catch (err) { console.warn('[call-detect] onCallLive failed:', err && err.message); }
  }
  // The capturing Recording was started from a Call notification (click or
  // action), so the poll seeing that Call end may stop it.
  let startedFromCall = false;

  // What macOS says about the microphone (mic-watch MIC_APPS): the call app using it, null for
  // none, undefined where macOS does not tell (before 14.2).
  let micCall;
  let dismissed = false;   // the last prompt was answered with Dismiss
  let refused = null;      // the app of a dismissed Call, once another app's Call is offered: not to be offered again
  let micIds = [];
  let sourceHeard = false; // the app of the Call being recorded has had its sound open
  // What macOS says about sound played (mic-watch SOUND_APPS). A call app keeps its sound open through a
  // call, muted or not, and closes it on leaving: for the apps Cora cannot look into, that is the end.
  let sounds = [];
  let heard = false;       // the app on the microphone has had its sound open
  let steady = true;       // and never closed it for long in this Call
  let soundOffAt = null;
  let leftCall = null;     // the app that let go of the microphone, while its sound is watched
  let leftSounding = null;
  let left = 0;            // bumped to end the checks on a call app that let go of the microphone
  // "The app is running and a microphone is on" is a guess, and not needed where macOS names the app.
  const counts = (call) => !(call.micGated && micCall === null);

  // Detection ran with less than it needs: desktop apps counted from the
  // process alone (ax_untrusted) or a browser would not answer (js_events_off).
  // Reported once per reason per run; never a banner (main shows the hint in
  // the permissions area).
  const reported = new Set();
  function fallback(reason, apps) {
    if (!reason || reported.has(reason)) return;
    reported.add(reason);
    track('detect_fallback', { reason });
    onFallback({ reason, apps: [...new Set(apps || [])] });
  }

  // A check's answer may carry either fallback.
  function checked(result) {
    if (!result) return result;
    if (result.fallback) fallback(result.fallback.reason, result.fallback.apps);
    if (result.unanswered && result.unanswered.length) fallback('js_events_off', result.unanswered);
    return result;
  }

  // Feeds the reducer and performs its effects. `call` is the Call the prompt
  // is about; the banner path is the old notification, unchanged.
  function step(event) {
    const r = promptStep(promptState, event);
    promptState = r.state;
    for (const effect of r.effects) {
      if (effect.type === 'show') showPrompt();
      else if (effect.type === 'banner') showBanner();
      else if (effect.type === 'hide') { try { prompt.hide(); } catch (err) { console.warn('[call-prompt] hide failed:', err && err.message); } }
      else if (effect.type === 'closed') {
        // Dismiss or Start ends the follow-up; so does a Recording starting.
        followup.stop();
        track('call_prompt_action', { action: effect.action });
        onPromptClosed(effect.action, currentCall);
      }
    }
  }

  const startFromCall = () => {
    startedFromCall = true;
    sourceHeard = isAmong(currentCall.label, sounds);
    startRecording(currentCall.label);
  };

  // Always built (not shown) so the notifications-table entry is written
  // whichever surface the user sees.
  let notification = null;

  function showPrompt() {
    notification = notify({
      title: 'Cora',
      body: `${currentCall.label} call detected. Start recording?`,
      actions: [{ type: 'button', text: 'Start Recording' }],
      closeButtonText: 'Dismiss',
    }, { show: false });
    try {
      if (!prompt) throw new Error('no panel');
      prompt.show(currentCall);
    } catch (err) {
      if (prompt) console.warn('[call-prompt] panel failed, using banner:', err && err.message);
      step({ type: 'show-failed' });
    }
  }

  function showBanner() {
    const call = currentCall;   // macOS keeps the banner: one for a Call that is over starts nothing
    const start = () => { if (promptState.phase === 'banner' && currentCall === call && !isCapturing()) startFromCall(); };
    notification.on('click', start);
    notification.on('action', start);
    notification.show();
  }

  function detected(call, signal) {
    followup.stop(); // a live Call found by any signal ends the follow-up
    setCallLive(true);
    if (signal === 'mic' && call.label === refused) return;
    // Another call app on the microphone is another Call, whatever was said to the one before.
    if (promptState.phase !== 'idle' && !isCapturing() && signal === 'mic' && currentCall && call.label !== currentCall.label) {
      refused = dismissed ? currentCall.label : null;
      step({ type: 'call-ended' });
    }
    if (promptState.phase !== 'idle' || isCapturing()) return;
    currentCall = call;
    dismissed = false;
    const secondsFromMicOn = micOnAt === null ? null : Math.round((clock.now() - micOnAt) / 1000);
    track('call_detected', { app: call.label, trigger: signal, confirmed: Boolean(call.confirmed), seconds_to_prompt: secondsFromMicOn });
    step({ type: 'detected', capturing: false });
    onPrompted({ call, signal, secondsFromMicOn });
  }

  // The panel's buttons ('start' | 'dismiss').
  function promptAction(action) {
    if (promptState.phase !== 'visible') return;
    if (action === 'start') {
      step({ type: 'start' });
      startFromCall();
    } else if (action === 'dismiss') {
      dismissed = true;
      step({ type: 'dismiss' });
    }
  }

  // A Recording that ended takes "the prompt started it" with it.
  const onRecordingStopped = () => { startedFromCall = false; left += 1; leftCall = null; };

  const onRecordingStarted = () => { followup.stop(); step({ type: 'recording-started' }); };

  // The mic turning on is the fast, OS-level signal; the detector still has
  // to find a known app, tab or huddle, so dictation or Voice Memos never
  // prompt.
  async function onMicOn() {
    if (promptState.phase !== 'idle' || isCapturing()) return;
    micOnAt = clock.now();
    const token = ++micToken;
    const { call } = checked(await detector.check({ budgetMs: TICK_BUDGET_MS }));
    if (token !== micToken) return;
    if (call && counts(call)) detected(call, 'mic');
    else if (promptState.phase === 'idle' && !isCapturing()) followup.start(micOnAt);
  }

  // The apps using a microphone changed. A call app among them is a Call at once: no window or tab
  // has to be read first, which takes seconds and in Slack shows nothing at the start of a huddle.
  function onMicApps(ids) {
    const was = micCall;
    micCall = callUsingMic(ids);
    micIds = ids;
    movedOn();
    if (micCall) {
      left += 1;
      if (!(was || leftCall) || (was || leftCall).label !== micCall.label) { heard = false; steady = true; }
      if (!was) soundOffAt = null;
      leftCall = null;
      listen();
      if (was && was.label === micCall.label) { micCall = was; return; }
      if (micOnAt === null) micOnAt = clock.now();
      const call = micCall;
      if (!call.waitMs) detected(call, 'mic');
      else clock.setTimeout(() => { if (micCall === call) detected(call, 'mic'); }, call.waitMs);
    } else if (was) {
      if (soundOffAt !== null && clock.now() - soundOffAt >= SOUND_GAP_MS) steady = false;
      if ((isCapturing() || isPaused()) && !was.checked && heard && steady) {
        leftCall = was;
        leftSounding = null;
        watchSound();
      } else if (isCapturing()) appLeft(was);
      else released();
    }
  }

  function onSoundApps(ids) {
    sounds = ids;
    if (startedFromCall && isAmong(currentCall.label, sounds)) sourceHeard = true;
    movedOn();
    listen();
    watchSound();
  }

  // From one call straight into another in a different app: the Recording of the first ends and the
  // second is offered. Still open (muted, or on hold), the first goes on.
  function movedOn() {
    const next = micCall;
    const other = () => startedFromCall && micCall && micCall.label === next.label && next.label !== currentCall.label
      && sourceHeard && !isAmong(currentCall.label, sounds) && !isAmong(currentCall.label, micIds);
    if (!next || !other()) return;
    clock.setTimeout(() => {
      if (!other() || !(isCapturing() || isPaused())) return;
      ended('meeting-ended');
      detected(next, 'mic');
    }, Math.max(SWITCH_MS, next.waitMs));
  }

  function listen() {
    if (!micCall) return;
    if (isAmong(micCall.label, sounds)) {
      if (soundOffAt !== null && clock.now() - soundOffAt >= SOUND_GAP_MS) steady = false;
      soundOffAt = null;
      heard = true;
    } else if (heard && soundOffAt === null) soundOffAt = clock.now();
  }

  // With its sound open the user is only muted, for as long as it takes. Once closed, the Call is over:
  // a Recording the prompt started ends, any other is the user's to stop.
  function watchSound() {
    if (!leftCall) return;
    const call = leftCall;
    const on = isAmong(call.label, sounds);
    if (on === leftSounding) return;
    leftSounding = on;
    const id = ++left;
    if (on) return;
    clock.setTimeout(() => {
      if (id !== left || !(isCapturing() || isPaused())) return;
      leftCall = null;
      if (startedFromCall) ended('meeting-ended');
      else if (isCapturing()) askIfOver(call);
    }, startedFromCall ? QUIET_MS : LEFT_ASK_MS);
  }

  // Nothing is being recorded and the microphone is free. A Call the user said no to may only be muted:
  // it is over once the microphone stays free, or every unmute would bring the prompt back.
  function released() {
    if (isPaused()) return;   // muted or over? the poll sees which
    if (!dismissed) { ended('mic-off'); return; }
    const id = ++left;
    clock.setTimeout(() => { if (id === left && !micCall && !isCapturing()) ended('mic-off'); }, DISMISSED_MS);
  }

  // The call app let go of the microphone while recording: the call is over, or the user is muted.
  // Where Cora can look into the app, three looks without a call end a Recording the prompt started.
  // Otherwise the user is asked once, and the Recording goes on.
  async function appLeft(call) {
    const id = ++left;
    const since = clock.now();
    const pause = (ms) => new Promise((resolve) => clock.setTimeout(resolve, ms));
    let gone = 0;
    while (call.checked && startedFromCall && gone < LEFT_LOOKS && clock.now() - since < LEFT_ASK_MS) {
      await pause(LEFT_CHECK_MS);
      if (id !== left || !isCapturing()) return;
      const result = checked(await detector.check({ budgetMs: TICK_BUDGET_MS }).catch(() => null));
      if (id !== left || !isCapturing()) return;
      if (result && result.call && !result.call.micGated) return;   // muted: the poll sees this Call end
      gone = result && result.status === 'empty' ? gone + 1 : 0;
    }
    if (gone >= LEFT_LOOKS) { ended('meeting-ended'); return; }
    await pause(Math.max(0, LEFT_ASK_MS - (clock.now() - since)));
    if (id !== left || !isCapturing()) return;
    askIfOver(call);
  }

  function askIfOver(call) {
    notify({ title: 'Cora is still recording', body: `${call.label} stopped using your microphone a minute ago. If the call is over, stop the recording.` });
  }

  // The Call ended: the next one may be offered. The app releasing the mic
  // stops any capturing Recording, as before; the poll no longer seeing the
  // tab or window stops only a Recording that Cora's prompt started, so a
  // Recording started from the tray or floater outlives a Call it overlaps.
  function ended(reason) {
    dismissed = false;
    refused = null;
    micOnAt = null; // a later Call is not timed from a mic-on that preceded this one
    setCallLive(false);
    step({ type: 'call-ended' });
    const fromCall = startedFromCall;
    startedFromCall = false;
    if (isPaused()) { if (fromCall) stopRecording(reason); return; }   // or it would go on for good once resumed
    if (!isCapturing()) return;
    if (reason === 'mic-off' || fromCall) stopRecording(reason);
  }

  // With a call app still on another microphone the Call goes on.
  const onMicOff = () => { if (micCall) return; followup.stop(); micToken += 1; if (isCapturing()) ended('mic-off'); else released(); };

  function start() {
    return detector.startWatcher({
      relaxed: isCapturing,
      onDetected: (call) => detected(call, 'poll'),
      onEnded: () => ended('meeting-ended'),
      onUnanswered: (browsers) => fallback('js_events_off', browsers),
      onFallback: (f) => fallback(f.reason, f.apps),
    });
  }

  return { start, onMicOn, onMicOff, onMicApps, onSoundApps, promptAction, onRecordingStarted, onRecordingStopped, isCallLive: () => callLive };
}

module.exports = { createCallDetection };
