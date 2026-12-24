const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
    getRecordingState: () => ipcRenderer.invoke('get-recording-state'),
    onRecordingStateChange: (callback) => ipcRenderer.on('recording-state', (_event, state) => callback(state)),
    getPermissionStatus: () => ipcRenderer.invoke('get-permission-status'),
    requestPermissions: () => ipcRenderer.invoke('request-permissions'),
    requestMicrophoneAccess: () => ipcRenderer.invoke('request-microphone-access'),
    openMicrophoneSettings: () => ipcRenderer.invoke('open-microphone-settings'),
    openScreenRecordingSettings: () => ipcRenderer.invoke('open-screen-recording-settings'),
    openAccessibilitySettings: () => ipcRenderer.invoke('open-accessibility-settings'),
    stopRecording: () => ipcRenderer.invoke('stop-recording'),
    pauseRecording: () => ipcRenderer.invoke('pause-recording'),
    resumeRecording: () => ipcRenderer.invoke('resume-recording'),
    // continuesRecordingId: null for a new Recording; startedFrom: 'new_note' from the New note button.
    startRecording: (continuesRecordingId, startedFrom) => ipcRenderer.invoke('start-recording', continuesRecordingId, startedFrom),
    snapScreenshot: () => ipcRenderer.invoke('snap-screenshot'),
    onAudioLevel: (callback) => ipcRenderer.on('audio-level', (_event, levels) => callback(levels)),
    onRecordingInfo: (callback) => ipcRenderer.on('recording-info', (_event, info) => callback(info)),
    openMainWindow: () => ipcRenderer.invoke('open-main-window'),
    appendNote: (text) => ipcRenderer.invoke('append-note', text),
    expandFloater: (height, compact) => ipcRenderer.invoke('expand-floater', height, compact),
    // The recording bar: its ⋯ menu, the CC button (-> { message } to show), and a message from a menu pick.
    openFloaterMenu: (compact) => ipcRenderer.invoke('floater-menu', compact),
    turnOnCaptions: () => ipcRenderer.invoke('floater-captions'),
    onFloaterMessage: (callback) => ipcRenderer.on('floater-message', (_event, message) => callback(message)),
    onFloaterShrink: (callback) => ipcRenderer.on('floater-shrink', () => callback()),
    toggleMuteMic: (state) => ipcRenderer.invoke('toggle-mute-mic', state),
    onMicMuteState: (callback) => ipcRenderer.on('mic-mute-state', (_event, isMuted) => callback(isMuted)),
    // Name of the Microphone the recording is actually using (null until known / when idle).
    getMicDevice: () => ipcRenderer.invoke('get-mic-device'),
    // Export: save dialog for a Recording's Markdown -> { outcome: saved|cancelled|failed, name?, error? }.
    saveMarkdown: (request) => ipcRenderer.invoke('save-markdown', request),
    onMicDevice: (callback) => ipcRenderer.on('mic-device', (_event, name) => callback(name)),
    // Live transcript captions while recording (floater and the meeting's Transcript tab only):
    // { recordingId, chunkId, track, who, speaker, seg, start, end, text, final }.
    onLiveCaption: (callback) => ipcRenderer.on('live-caption', (_event, caption) => callback(caption)),
    // Live transcript status: null when off, else { state: starting|running|paused, mode, engine, code }.
    onLiveStatus: (callback) => ipcRenderer.on('live-status', (_event, status) => callback(status)),
    getLiveStatus: () => ipcRenderer.invoke('get-live-status'),
    // In-app update banner (src/updater.js state; Update / Later).
    getUpdateState: () => ipcRenderer.invoke('get-update-state'),
    onUpdateState: (callback) => ipcRenderer.on('update-state', (_event, state) => callback(state)),
    updateNow: () => ipcRenderer.invoke('update-now'),
    updateLater: () => ipcRenderer.invoke('update-later'),
    // Detection-fallback hint for the permissions area (null when none / already shown once).
    getDetectHint: () => ipcRenderer.invoke('get-detect-hint'),
    onDetectHint: (callback) => ipcRenderer.on('detect-hint', (_event, hint) => callback(hint)),
    // Call prompt panel: action is 'start' | 'dismiss'; the call label is shown in the text.
    callPromptAction: (action) => ipcRenderer.invoke('call-prompt-action', action),
    onCallPromptCall: (callback) => ipcRenderer.on('call-prompt-call', (_event, label) => callback(label)),
    // true when starting this call would run Cloud live captions (badge "Live: Cloud").
    onCallPromptLive: (callback) => ipcRenderer.on('call-prompt-live', (_event, cloud) => callback(cloud)),
    // Settings > Preferences > Open Cora at login (macOS login item) -> boolean.
    getOpenAtLogin: () => ipcRenderer.invoke('get-open-at-login'),
    setOpenAtLogin: (enabled) => ipcRenderer.invoke('set-open-at-login', enabled),
});
