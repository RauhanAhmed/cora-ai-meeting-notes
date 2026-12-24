// Recording session: the live capture of a Recording, from start to stop.
//
// Interface
//   session.state() -> { phase, recordingId, rootId, startedAt, elapsedMs, muted, meeting, finishing, micDevice, live }
//     phase: 'idle' | 'recording' | 'paused'
//     recordingId: the chunk being captured (or the paused chunk); null when idle
//     rootId: the Recording this one continues (pause/resume chain or "Continue meeting"), else null
//     finishing: ids of stopped Recordings still being finalized in the background
//     micDevice: name of the Microphone the helper reports it opened; null
//       until it does, and when idle
//     live: { state, mode, engine, code } of the Live transcript while one
//       runs (state 'starting' | 'running' | 'paused'), else null
//   session.start({ meeting, continues, startedFrom }) -> { ok, id } | { ok: false, error }
//     startedFrom: new_note | tray | call_prompt | continue (STARTED_FROM);
//     anything else is reported as other
//     never refused because an earlier Recording is still finishing; the
//     Microphone setting is resolved once per start (see resolveMicrophone)
//     and reused by every pause/resume chunk of it
//   session.stop(reason) -> Promise   idempotent; back to idle at once; the
//     promise resolves once that Recording is handed to the Processing queue
//   session.shutdown() -> Promise     stop, then wait for every finishing Recording
//   session.pause() -> { ok, id, status } | { ok: false, error }
//   session.resume() -> Promise<{ ok, status } | { ok: false, error }>
//   session.startCaptions() -> Promise<'running' | 'later' | 'blocked' | 'off'>
//     the live setting was just turned on: start its engine in this Recording
//     now ('later': nothing is capturing, so the next start or resume does it)
//   session.setMuted(bool) -> { ok, isMuted }
//   session.appendNote(text) -> Promise<bool>
//   'state' event: emitted with state() on every change (mute included)
//   'level' event: { mic, sys } meter readings, not state
//   'stopped' event: { recordingId, reason, warning } once per stop
//   'caption' event: one line of the Live transcript (live-transcript.js onCaption),
//     partial or final, for the floater and the Transcript tab only
//   'liveStatus' event: live state changes ({ state, mode, engine, code })
//   'device' event: { name, recordingId, notice } on every MIC_DEVICE line;
//     notice is user-facing text when the device opened at start is not the
//     chosen one, or the device changed since the last line; else null. It
//     never changes the phase.
//
// Usage events (through the optional api.recordEvent, fire and forget):
// live_transcript once per stop with the Live transcript on (counts only),
// recording_started once the Microphone is resolved, recording_stopped and,
// once the helpers exit, participants_captured per stop (pause/resume
// chunks count as one Recording, under its first chunk id), error
// {scope: capture} when a helper dies, manual_notes_written per floater note.
//
// Adapters: startHelper({ recordingId, selfName, deviceId, live? }) -> helper handle;
// optional live = { mode() -> 'off' | 'on_device' | 'cloud_vertex' (may be a
// promise; read once per start, like the Microphone), helperOptions(mode) ->
// what startHelper gets as `live` (null: no live engine), files: { open(key) ->
// { append, close } } }. Without it, or with mode off, no Live transcript.
// A live failure never touches capture: the Recording goes on, captions pause.
// optional microphone = { chosen() -> { unique_id, name } | null (may be a
// promise), devices() -> [{ name, uniqueID, isDefault }], the last known
// device list, read synchronously (anything else counts as no list) }.
// Without it every helper spawns on System default.
//
// Invariants: recordingId is null whenever idle; a capture helper exiting on
// its own while recording stops with a warning and is processed like a stop;
// stop is idempotent; finishing a stopped Recording (helper exit, status
// updates) runs in the background, tracked by id, and never blocks the next
// start; every chunk of a pause/resume chain is handed to the Processing
// queue, root first, exactly once, and Recordings are handed over in the
// order they were stopped.
const { EventEmitter } = require('events');
const { classifyMeeting, endedBy } = require('./usage');
const { createLiveTranscript, liveUsagePayload } = require('./live-transcript');

const SPEAKER_DEBOUNCE_MS = 1500;
const SETTING_MS = 3000;   // the longest a start waits for a setting
// Draft notes from the Live transcript run before the hand-over to processing
// (so they never compete with it for the notes model), for at most this long.
const DRAFT_NOTES_TIMEOUT_MS = 90000;

function recordingIdAt(ms) {
  return `meeting_${new Date(ms).toISOString().replace(/[:.]/g, '-')}`;
}

// The Microphone setting resolved for a start -> { chosenName, deviceId },
// deviceId null = System default (no --device). Never rejects.
//
// Only the setting read is awaited; the spawn never waits for a fresh
// --list-devices (up to 5 s). The stored unique_id is passed as is, and the
// helper falls back to System default itself when that device is absent.
// The last known device list (refreshed in the background by main.js) is
// used only for the name fallback: when it shows the id gone but a device
// with the same name present (a uniqueID can change with the USB port), that
// device's id is used. Trade-off: a list older than a port change misses the
// name match for one start, and the Recording falls back to System default
// with a notice, rather than every chosen-mic start paying for a listing.
async function resolveMicrophone(microphone, clock) {
  // Capture waits for this answer: with a service too busy to give it, record with the system's microphone.
  let timer = null;
  const late = new Promise((resolve) => { timer = clock.setTimeout(() => resolve(null), SETTING_MS); });
  const chosen = await Promise.race([Promise.resolve().then(() => microphone.chosen()).catch(() => null), late]);
  clock.clearTimeout(timer);
  const id = chosen && typeof chosen.unique_id === 'string' ? chosen.unique_id : null;
  const name = chosen && typeof chosen.name === 'string' ? chosen.name : null;
  if (!id && !name) return { chosenName: null, deviceId: null };
  let known = [];
  try { known = microphone.devices(); } catch { known = []; }
  const list = Array.isArray(known) ? known : [];
  const byId = id && list.find((d) => d.uniqueID === id);
  const byName = !byId && name && list.find((d) => d.name === name);
  return {
    chosenName: name || (byId && byId.name) || null,
    deviceId: byId ? id : byName ? byName.uniqueID : id,
  };
}

// A helper handle whose process is spawned once its options resolve (the
// Microphone lookup), so start() stays synchronous. Stopped before then, it
// never spawns. A spawn that throws is reported like a helper that died at
// once: an 'error' event, then 'exit' with code -1; stop() still resolves.
function deferredHelper(startHelper, optsPromise) {
  const h = new EventEmitter();
  let real = null;
  let stopped = false;
  let muted = null;
  const ready = optsPromise.then((opts) => {
    if (stopped) return;
    try {
      real = startHelper(opts);
    } catch (err) {
      h.emit('event', { type: 'error', message: (err && err.message) || String(err) });
      h.emit('exit', { code: -1, signal: null });
      return;
    }
    real.on('event', (ev) => h.emit('event', ev));
    real.on('exit', (info) => h.emit('exit', info));
    if (muted !== null) real.setMuted(muted);
  });
  h.setMuted = (value) => { if (real) real.setMuted(value); else muted = value; };
  h.startLive = (options) => { if (real) real.startLive(options); };
  h.ready = ready;
  h.stop = async () => {
    stopped = true;
    await ready;
    if (real) await real.stop();
  };
  return h;
}

// startHelper, but one that throws (no room to write, a vanished disk) ends the Recording
// with a reason like any helper that dies at once, instead of leaving it half started.
function startOrFail(startHelper, opts) {
  try {
    return startHelper(opts);
  } catch (err) {
    return deferredHelper(() => { throw err; }, Promise.resolve(opts));
  }
}

// Where a Recording was started from, as recording_started reports it.
const STARTED_FROM = new Set(['new_note', 'tray', 'call_prompt', 'continue']);

// The live setting for a start -> { mode, helper } (helper: startHelper's
// `live`, null when off). Never rejects: an unreadable setting is off.
async function resolveLive(live) {
  const mode = await Promise.resolve().then(() => live.mode()).catch(() => 'off');
  if (!LIVE_MODES.has(mode)) return { mode: 'off', helper: null };
  const helper = await Promise.resolve().then(() => live.helperOptions(mode)).catch((err) => {
    console.warn('[Cora live] live engine not available:', err && err.message);
    return null;
  });
  // Refused (e.g. cloud under lockdown): the Live transcript shows paused with
  // the code; no engine runs, and none is swapped in.
  if (helper && helper.blocked) return { mode, helper: null, blocked: String(helper.blocked) };
  return helper ? { mode, helper } : { mode: 'off', helper: null };
}

const LIVE_MODES = new Set(['on_device', 'on_device_multilingual', 'on_device_hinglish', 'cloud_vertex']);

function createRecordingSession({ startHelper, api, clock, queue, people = {}, microphone = null, live: liveAdapter = null, newRecordingId = recordingIdAt, permissions = {}, resources = null }) {
  const events = new EventEmitter();
  const selfName = people.selfName || (() => null);
  const labelSpeaker = people.labelSpeaker || ((name) => name);

  let phase = 'idle';
  let recordingId = null;
  let rootId = null;
  let chunks = [];          // live chunk ids of this session, in capture order
  let startedAt = null;     // ms, start of the current chunk
  let pausedAt = null;      // ms, when a paused chunk ended
  let recordedMs = 0;       // the chunks before it
  let muted = false;
  let meeting = null;
  let helper = null;
  let flushing = null;      // helper.stop() of a paused chunk
  const issued = new Set(); // every chunk id handed out by this session
  let generation = 0;       // bumped per start, so a stale resume can tell
  const finishing = new Map(); // first chunk id -> promise of its background finish
  let handedOver = Promise.resolve(); // last finish in stop order
  let lastSpeaker = '';
  let lastSpeakerAt = 0;
  // Microphone, resolved once per start and reused by every chunk of it.
  let micPending = null;    // Promise of the resolution, while it runs
  let mic = null;           // { chosenName, deviceId } once resolved
  let micDevice = null;     // name the helper last reported opening
  // Live transcript, resolved once per start like the Microphone.
  let livePending = null;   // Promise of { mode, helper }, while it resolves
  let liveSetting = null;   // { mode, helper } once resolved
  let live = null;          // createLiveTranscript of this Recording session, when on
  let sessionStartedAt = null; // ms, start of the first chunk (live line times)

  const log = (label) => (err) => console.error(`[Cora session] ${label}:`, err && err.message);

  // Usage events (POST /api/events through api.recordEvent): fire and
  // forget; a failure is a logged warning and never touches capture.
  function track(name, payload) {
    if (typeof api.recordEvent !== 'function') return;
    Promise.resolve()
      .then(() => api.recordEvent(name, payload))
      .catch((err) => console.warn(`[Cora usage] ${name} not recorded:`, err && err.message));
  }
  // One doing action toward the day's Effort (POST /api/activity through
  // api.countAction): stop, pause and resume. A start is counted from its
  // recording_started event, so it is not counted here. Fire and forget.
  function countAction(action) {
    if (typeof api.countAction !== 'function') return;
    Promise.resolve()
      .then(() => api.countAction(action))
      .catch((err) => console.warn(`[Cora usage] ${action} not counted:`, err && err.message));
  }
  // Stops the person asked for; quitting, a helper crash and the call
  // detector's auto-stop are not actions.
  const COUNTED_STOPS = new Set(['user', 'cancel']);
  // What the usage events of the live Recording need, from start to stop.
  let usage = null;

  function state() {
    return {
      phase,
      recordingId,
      rootId,
      startedAt,
      recordedMs,
      elapsedMs: startedAt == null ? 0 : (phase === 'paused' ? pausedAt : clock.now()) - startedAt,
      muted,
      meeting,
      finishing: [...finishing.keys()],
      micDevice,
      live: live ? live.status() : null,
    };
  }

  function emit() {
    events.emit('state', state());
  }

  function onHelperEvent(h, ev) {
    const liveEvent = ev.type === 'liveText' || ev.type === 'liveEngine' || ev.type === 'liveStatus';
    // A stopping helper still delivers its engines' last words to its own
    // Live transcript; nothing else from it counts any more.
    if (h !== helper) {
      if (liveEvent && h.live) feedLive(h.live, ev);
      return;
    }
    if (ev.type === 'level') {
      events.emit('level', { mic: ev.mic, sys: ev.sys });
    } else if (ev.type === 'error') {
      h.lastError = ev.message;
    } else if (ev.type === 'meetingTitle') {
      if (usage) usage.titles.add(ev.title);
      api.setTitle(recordingId, ev.title).catch(log('title'));
    } else if (ev.type === 'speakerActive') {
      if (usage && ev.app) usage.apps.add(ev.app);
      if (live) live.speaker(labelSpeaker(ev.name, recordingId));
      onSpeaker(ev.name);
    } else if (liveEvent) {
      if (h.live) feedLive(h.live, ev);
    } else if (ev.type === 'warning') {
      events.emit('warning', { recordingId, message: ev.message });
    } else if (ev.type === 'device') {
      // A helper prints MIC_DEVICE when it opens the mic; every later line
      // from the same helper is a reopen (unplugged, switched): a reconnect.
      if (h.openedMic && usage) usage.micReconnects += 1;
      h.openedMic = true;
      onDevice(ev.name);
    }
  }

  // The helper (re)opened a Microphone. Never changes the recording phase.
  // A notice (user-facing text) comes with the event when the opened device
  // is not the chosen one at start, and on every later change of device.
  function onDevice(name) {
    const previous = micDevice;
    micDevice = name;
    let notice = null;
    const chosen = mic && mic.chosenName;
    if (previous === null && chosen && name !== chosen) {
      notice = `${chosen} is not available. Recording on ${name} instead.`;
    } else if (previous !== null && name !== previous) {
      notice = `Microphone changed. Recording continues on ${name}.`;
    }
    events.emit('device', { name, recordingId, notice });
    emit();
  }

  function onSpeaker(rawName) {
    const now = clock.now();
    const name = labelSpeaker(rawName, recordingId);
    if (name === lastSpeaker || now - lastSpeakerAt < SPEAKER_DEBOUNCE_MS) return;
    lastSpeaker = name;
    lastSpeakerAt = now;
    // Speaker timeline only: who spoke when, never text (that is the Live transcript).
    api.addLiveEntry({
      id: recordingId,
      type: 'speaker_change',
      speaker_id: name,
      at_seconds: (now - startedAt) / 1000,
      text: null,
    }).catch(log('live entry'));
  }

  function onHelperExit(h, { code }) {
    if (h !== helper || h.expectedExit || phase !== 'recording') return;
    const warning = h.lastError
      ? `Recording stopped: ${h.lastError}`
      : `Recording stopped unexpectedly (capture helper exited with code ${code}).`;
    // Only a code goes out, never the helper's message (it can name devices).
    const errorCode = code === -1 ? 'helper_spawn_failed' : code == null ? 'helper_killed' : `helper_exit_${code}`;
    track('error', { scope: 'capture', code: errorCode });
    stop('helper-exit', warning);
  }

  function startChunk(continues) {
    let id = newRecordingId(clock.now());
    // Same-millisecond pause/resume or stop/start must still get a distinct id.
    for (let n = 2; issued.has(id); n++) id = `${newRecordingId(clock.now())}-${n}`;
    issued.add(id);
    recordingId = id;
    chunks.push(id);
    startedAt = clock.now();
    lastSpeaker = '';
    lastSpeakerAt = 0;
    api.createRecording({
      id,
      startedAt: new Date(startedAt).toISOString(),
      meetingTool: meeting,
      continues: continues || null,
    }).catch(log('create recording'));
    if (continues) api.setContinuationStatus(rootId, 'recording', id).catch(log('continuation status'));

    const opts = { recordingId: id, selfName: selfName() };
    if (sessionStartedAt == null) sessionStartedAt = startedAt;
    const withLive = (o, l) => (l && l.helper ? { ...o, live: l.helper } : o);
    const chunkOffset = startedAt - sessionStartedAt;
    const ready = (mic || !micPending) && (liveSetting || !livePending);
    const h = ready
      ? startOrFail(startHelper, withLive({ ...opts, deviceId: mic ? mic.deviceId : null }, liveSetting))
      : deferredHelper(startHelper, Promise.all([micPending, livePending]).then(([m, l]) => {
        h.captioned = Boolean(l && l.helper);
        onLiveResolved(l, id, chunkOffset, h);
        return withLive({ ...opts, deviceId: m ? m.deviceId : null }, l);
      }));
    if (ready) onLiveResolved(liveSetting, id, chunkOffset, h);
    h.captioned = Boolean(ready && liveSetting && liveSetting.helper);
    helper = h;
    h.on('event', (ev) => onHelperEvent(h, ev));
    h.on('exit', (info) => onHelperExit(h, info || {}));
    if (muted) h.setMuted(true);
    phase = 'recording';
    return id;
  }

  function feedLive(lt, ev) {
    try { lt.event(ev); } catch (err) { log('live event')(err); }
  }

  // The live setting is known for this chunk: open the Live transcript at the
  // first chunk of a session that has it on, and tell it where each chunk starts.
  function onLiveResolved(...args) {
    try { openLive(...args); } catch (err) { log('live captions')(err); }   // never the recording's problem
  }

  function openLive(setting, chunkId, offsetMs, h) {
    if (!setting || !LIVE_MODES.has(setting.mode) || !chunks.includes(chunkId)) return;
    if (!live) {
      const key = chunks[0];
      let file = null;
      try { file = liveAdapter.files ? liveAdapter.files.open(key) : null; } catch (err) { log('live file')(err); }
      live = createLiveTranscript({
        key, mode: setting.mode, file, clock, selfName,
        onCaption: (c) => events.emit('caption', c),
        onStatus: (st) => { events.emit('liveStatus', st); emit(); },
      });
      if (usage) usage.live = live;
      events.emit('liveStatus', live.status());
      if (setting.blocked) live.event({ type: 'liveStatus', track: null, state: 'paused', code: setting.blocked });
    }
    live.chunk(chunkId, offsetMs);
    if (h) h.live = live;
    emit();
  }

  function readLiveSetting() {
    if (!liveAdapter) return;
    const gen = generation;
    // Capture waits for this answer, so it gets a moment and no more.
    let timer = null;
    const late = new Promise((resolve) => { timer = clock.setTimeout(() => resolve({ mode: 'off', helper: null }), SETTING_MS); });
    const pending = Promise.race([resolveLive(liveAdapter), late]).finally(() => clock.clearTimeout(timer));
    liveSetting = null;
    livePending = pending;
    pending.then((l) => { if (gen === generation) liveSetting = l; });
  }

  function start({ meeting: tool = null, continues = null, startedFrom = null } = {}) {
    if (phase === 'recording' || phase === 'paused') return { ok: false, error: 'Already recording.' };
    generation += 1;
    chunks = [];
    rootId = continues || null;
    meeting = tool;
    muted = false;
    micDevice = null;
    mic = null;
    micPending = null;
    live = null;
    liveSetting = null;
    livePending = null;
    sessionStartedAt = null;
    readLiveSetting();
    if (microphone) {
      const gen = generation;
      const pending = resolveMicrophone(microphone, clock);
      micPending = pending;
      pending.then((m) => { if (gen === generation) mic = m; });
    }
    const id = startChunk(continues);
    usage = { id, startedAt: clock.now(), meeting: tool, apps: new Set(), titles: new Set(),
      pauses: 0, micReconnects: 0, micKind: 'default',
      startedFrom: STARTED_FROM.has(startedFrom) ? startedFrom : 'other' };
    const u = usage;
    if (resources) {
      try { resources.start(); } catch (err) { console.warn('[Cora usage] resource sampling not started:', err && err.message); }
    }
    // perm_*: the permission snapshot at start (permissions.snapshot, main's
    // get-permission-status), or nothing if it cannot be read.
    const perms = Promise.resolve()
      .then(() => (permissions.snapshot ? permissions.snapshot() : {}))
      .catch(() => ({}));
    Promise.all([micPending, perms]).then(([m, p]) => {
      u.micKind = m && (m.deviceId || m.chosenName) ? 'named' : 'default';
      track('recording_started', { recording_id: id, ...classifyMeeting({ meeting: tool }), microphone_kind: u.micKind, started_from: u.startedFrom, ...(p || {}) });
    });
    emit();
    return { ok: true, id };
  }

  // participants_captured, once the helpers have written their files: the
  // roster of every chunk (GET /api/recording, merged with People links),
  // each name once. method: browser_js when speaker-watch reported a speaker
  // from the browser page script, accessibility for any other source of
  // names, none when nothing was captured. Nothing is sent if a lookup fails.
  async function reportParticipants(u, ids) {
    let records;
    try {
      records = await Promise.all(ids.map((id) => api.getRecording(id)));
    } catch (err) {
      console.warn('[Cora usage] participants_captured not recorded:', err && err.message);
      return;
    }
    const people = new Map();
    const warnings = new Set();
    for (const r of records) {
      for (const p of (r && Array.isArray(r.participants) ? r.participants : [])) {
        const name = String(p.raw_name || p.display_name || '').toLowerCase();
        if (name && !people.has(name)) people.set(name, p.person_id || null);
      }
      const w = r && r.participant_capture && r.participant_capture.warnings;
      if (Array.isArray(w)) w.forEach((x) => warnings.add(x));
    }
    const apps = [...u.apps];
    const method = apps.includes('Browser meeting') ? 'browser_js'
      : apps.length || people.size ? 'accessibility' : 'none';
    track('participants_captured', {
      recording_id: u.id,
      count: people.size,
      method,
      warnings: warnings.size,
      linked_people: [...people.values()].filter(Boolean).length,
    });
    // A Call recorded with no names while Accessibility is not granted (Slack
    // and Zoom desktop name people only through it): say so on the Recording,
    // with a button to the pane, instead of failing silently.
    if (people.size === 0 && u.meeting && permissions.accessibilityTrusted && api.setCaptureNotice) {
      let trusted = true;
      try { trusted = permissions.accessibilityTrusted() !== false; } catch { trusted = true; }
      if (!trusted) {
        api.setCaptureNotice(u.id, 'ax_untrusted')
          .catch((err) => console.warn('[Cora capture] notice not stored:', err && err.message));
      }
    }
  }

  // Finalize a stopped Recording in the background: wait for its helpers,
  // mark it processing, then hand its chunks to the queue after every
  // Recording stopped before it.
  function finish({ h, pending, done, root, u, live: lt }) {
    const before = handedOver;
    return (async () => {
      try {
        if (h) await h.stop();
        if (pending) await pending;
      } catch (err) {
        log('helper stop')(err);
      }
      // The engines' last lines are in: close the Live transcript file, then
      // draft notes from it (marked Draft until the full notes replace them).
      let liveSummary = null;
      if (lt) {
        try { liveSummary = lt.end(); } catch (err) { log('live end')(err); }
        if (liveSummary) track('live_transcript', liveUsagePayload(done[0], liveSummary));
      }
      if (liveSummary && liveSummary.finals > 0 && typeof api.draftNotes === 'function') {
        let timer = null;
        await Promise.race([
          Promise.resolve().then(() => api.draftNotes(done[0])).catch(log('draft notes')),
          new Promise((resolve) => { timer = clock.setTimeout(resolve, DRAFT_NOTES_TIMEOUT_MS); }),
        ]);
        clock.clearTimeout(timer);
      }
      // Not awaited: the roster is read while the hand-over goes on.
      if (u) reportParticipants(u, done);
      await Promise.all(done.map((id) => api.setStatus(id, 'processing').catch(log('status'))));
      if (root && !done.includes(root)) {
        await api.setContinuationStatus(root, 'processing').catch(log('continuation status'));
      }
      await before;
      for (const id of done) queue.enqueue(id);
    })();
  }

  function stop(reason, warning = null) {
    if (phase !== 'recording' && phase !== 'paused') return handedOver;
    if (COUNTED_STOPS.has(reason)) countAction('stop_recording');
    const h = helper;
    if (h) h.expectedExit = true;
    const job = { h, pending: flushing, done: chunks.slice(), root: rootId, u: usage, live };
    const key = job.done[0];
    helper = null;
    flushing = null;
    chunks = [];
    recordingId = null;
    rootId = null;
    startedAt = null;
    recordedMs = 0;
    meeting = null;
    muted = false;
    micDevice = null;
    live = null;
    phase = 'idle';
    const u = usage;
    usage = null;
    let costs = {};
    if (resources) {
      try { costs = resources.stop() || {}; } catch (err) { console.warn('[Cora usage] resource sampling not stopped:', err && err.message); }
    }
    if (u) {
      // duration_s is wall-clock from start to stop, pauses included;
      // app_*/helpers_*/python_* are the app's own costs (main/app-resources.js).
      track('recording_stopped', {
        recording_id: u.id,
        ...classifyMeeting({ meeting: u.meeting, apps: [...u.apps], titles: [...u.titles] }),
        duration_s: Math.round((clock.now() - u.startedAt) / 1000),
        chunks: job.done.length,
        pauses: u.pauses,
        mic_reconnects: u.micReconnects,
        ended_by: endedBy(reason),
        ...costs,
      });
    }

    const p = finish(job).catch(log('finish')).finally(() => {
      finishing.delete(key);
      emit();
    });
    handedOver = p;
    finishing.set(key, p);
    events.emit('stopped', { recordingId: key, reason, warning });
    emit();
    return handedOver;
  }

  async function shutdown() {
    stop('quit');
    await Promise.all([...finishing.values()]);
  }

  function pause() {
    if (phase !== 'recording') return { ok: false, error: 'Not currently recording.' };
    const h = helper;
    h.expectedExit = true;
    helper = null;
    flushing = Promise.resolve(h.stop());
    phase = 'paused';
    pausedAt = clock.now();
    recordedMs += pausedAt - startedAt;
    // The first chunk becomes the root the rest of the chain continues.
    if (!rootId) rootId = recordingId;
    if (usage) usage.pauses += 1;
    countAction('pause_recording');
    api.setStatus(recordingId, 'paused').catch(log('status'));
    emit();
    return { ok: true, id: recordingId, status: 'paused' };
  }

  async function resume() {
    if (phase === 'idle') {
      const r = start({});
      return r.ok ? { ok: true, status: 'recording' } : r;
    }
    if (phase !== 'paused') return { ok: false, error: 'Not paused.' };
    const gen = generation;
    if (flushing) await flushing;
    // stop() (and maybe a new start) may have happened while the chunk was flushing.
    if (phase !== 'paused' || gen !== generation) return { ok: false, error: 'Not paused.' };
    flushing = null;
    if (!live) readLiveSetting();   // captions turned on during the call start here
    startChunk(rootId);
    countAction('resume_recording');
    emit();
    return { ok: true, status: 'recording' };
  }

  async function startCaptions() {
    if (!liveAdapter || phase !== 'recording') return 'later';
    if (helper && helper.ready) await helper.ready;   // the recorder is still being spawned
    const setting = await resolveLive(liveAdapter);
    const h = helper;   // the one capturing now: a pause or stop may have come meanwhile
    if (phase !== 'recording' || !h) return 'later';
    if (h.captioned) return 'running';
    if (setting.blocked) return 'blocked';
    if (!setting.helper) return 'off';
    // One that never had an engine (refused at start) gives way to the real one.
    if (live && !live.status().engine) { live.end(); live = null; }
    liveSetting = setting;
    h.captioned = true;
    onLiveResolved(setting, recordingId, clock.now() - sessionStartedAt, h);
    if (live && lastSpeaker) live.speaker(lastSpeaker);
    h.startLive(setting.helper);
    return 'running';
  }

  function setMuted(value) {
    muted = Boolean(value);
    if (helper) helper.setMuted(muted);
    emit();
    return { ok: true, isMuted: muted };
  }

  async function appendNote(text) {
    if (!text || (phase !== 'recording' && phase !== 'paused') || !recordingId) return false;
    try {
      await api.appendNote(recordingId, text);
      if (usage) track('manual_notes_written', { recording_id: usage.id, chars: String(text).length, phase: 'during' });
      return true;
    } catch (err) {
      log('append note')(err);
      return false;
    }
  }

  return {
    state,
    start,
    stop,
    shutdown,
    pause,
    resume,
    startCaptions,
    setMuted,
    appendNote,
    on: (name, fn) => { events.on(name, fn); return () => events.off(name, fn); },
  };
}

module.exports = { createRecordingSession, recordingIdAt };
