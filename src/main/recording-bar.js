// The recording bar's choices (the floater's ⋯ menu and its CC button), as a
// native menu so the bar never has to grow to show it. Pure: main supplies the
// data (GET /api/recording-bar) and the actions.

const LIVE_NAMES = {
  off: 'Off',
  on_device_multilingual: 'On this Mac · 30 languages, with Hindi',
  on_device: 'On this Mac · Apple speech, English',
  on_device_hinglish: 'On this Mac · Hinglish (Whisper Turbo)',
  cloud_vertex: 'Google Cloud · streams the call audio to Google',
};

// Why the captions made on this Mac are greyed out here (GET /api/recording-bar live_refused).
const TOO_HEAVY = {
  low_memory: 'not available: needs 16 GB of memory',
  too_slow: 'not available: too heavy for this Mac',
};

function speechLabel(choice) {
  if (choice.local) return `${choice.name} · on this Mac${choice.ready ? '' : ', downloads on first use'}`;
  return `${choice.name} · ${choice.ready ? 'sends the speech audio' : 'connect it in Settings…'}`;
}

// data: { speech: [{ id, name, local, ready, current }], live: [mode], live_mode }, or null when it could not be read.
// actions: { speech(id), live(mode), connect(), shrink(), hide() }
function recordingBarMenu(data, actions, { compact = false } = {}) {
  const template = [];
  if (data) {
    template.push({ label: 'Speech to text, after you stop', enabled: false });
    for (const c of data.speech) {
      template.push({ label: speechLabel(c), type: 'radio', checked: Boolean(c.current),
        click: () => (c.ready || c.local ? actions.speech(c.id) : actions.connect()) });
    }
    template.push({ type: 'separator' }, { label: 'Live captions', enabled: false });
    for (const mode of data.live) {
      template.push({ label: LIVE_NAMES[mode] || mode, type: 'radio', checked: mode === data.live_mode, click: () => actions.live(mode) });
    }
    if (TOO_HEAVY[data.live_refused] && !data.live.includes('on_device_multilingual')) {
      template.push({ label: `${LIVE_NAMES.on_device_multilingual} · ${TOO_HEAVY[data.live_refused]}`, type: 'radio', checked: false, enabled: false });
    }
    template.push({ type: 'separator' });
  }
  template.push(
    { label: compact ? 'Expand bar' : 'Shrink bar', click: () => actions.shrink() },
    { label: 'Hide bar (keeps recording)', click: () => actions.hide() },
  );
  return template;
}

// What to tell the user after picking a live mode; started: session.startCaptions().
function liveNotice(mode, { downloading = false, started = 'later' } = {}) {
  if (mode === 'off') return 'Captions off from the next recording';
  if (downloading) return 'Downloading the caption model (0.5 GB). Captions start when it is ready';
  if (started === 'running') return 'Captions are on';
  if (started === 'later') return 'Captions start when recording does';
  return 'Captions cannot run with the current settings';
}

module.exports = { recordingBarMenu, liveNotice };
