// Installed before any page script in every Cora window. Exposes the same
// window.electronAPI shape the UI scripts already call, implemented over Tauri
// IPC. Each window can only call the commands its capability grants.
(function () {
  if (window.electronAPI) return;
  const I = window.__TAURI_INTERNALS__;
  const invoke = (cmd, args) => I.invoke(cmd, args || {});
  const listen = (event, cb) => {
    const handler = I.transformCallback((e) => cb(e.payload));
    return invoke('plugin:event|listen', { event, target: { kind: 'Any' }, handler });
  };
  window.electronAPI = {
    getRecordingState: () => invoke('get_recording_state'),
    onRecordingStateChange: (cb) => listen('recording-state', cb),
    startRecording: (continuesRecordingId, startedFrom) =>
      invoke('start_recording', { continuesRecordingId: continuesRecordingId ?? null, startedFrom: startedFrom ?? null }),
    stopRecording: () => invoke('stop_recording'),
    getPermissionStatus: () => invoke('get_permission_status'),
    onAudioLevel: (cb) => listen('audio-level', cb),
    onMicDevice: (cb) => listen('mic-device', cb),
    getMicDevice: () => Promise.resolve(null),
    onLiveCaption: (cb) => listen('live-caption', cb),
    onLiveStatus: (cb) => listen('live-status', cb),
    // Not in Electron's preload either (the UI guards it); kept absent on purpose.
  };
  window.__CORA_SHELL__ = { kind: 'tauri' };
})();
