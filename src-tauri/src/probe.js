// Test-only (CORA_PROBE_FILE set): reports what the page can see back to the harness.
(function () {
  const role = location.protocol === 'tauri:' ? 'floater' : 'main';
  const report = (payload) => {
    const I = window.__TAURI_INTERNALS__;
    if (I) I.invoke('probe_report', { payload: { ...payload, role, href: location.href, t: Date.now() } }).catch(() => {});
  };
  window.addEventListener('DOMContentLoaded', () => report({ event: 'dom-content-loaded' }));
  window.addEventListener('load', () => {
    report({ event: 'load', title: document.title, electronAPI: typeof window.electronAPI });
    setTimeout(async () => {
      const text = document.body ? document.body.innerText : '';
      let apiStatus = null;
      try { apiStatus = (await fetch('/api/onboarding/status', { credentials: 'include' })).status; } catch (e) { apiStatus = 'err:' + e.message; }
      let state = null;
      try { state = await window.electronAPI.getRecordingState(); } catch (e) { state = 'err:' + e; }
      if (role === 'floater') {
        // Capability check: the recording bar may stop but must not start.
        let start = null; try { start = await window.__TAURI_INTERNALS__.invoke('start_recording', {}); } catch (e) { start = 'denied: ' + String(e); }
        report({ event: 'floater-capability', startAttempt: start });
      }
      report({ event: 'snapshot', bodyChars: text.length, bodySample: text.slice(0, 160), elements: document.getElementsByTagName('*').length,
        apiStatus, recordingState: state, audioSupport: typeof HTMLMediaElement !== 'undefined' });
    }, 2500);
  });
})();

// Capture round trip through the shim (main window). Driven by the Rust side when CORA_PROBE_CAPTURE is set.
window.__coraReport = (event, extra) => {
  const I = window.__TAURI_INTERNALS__;
  if (I) I.invoke('probe_report', { payload: { event, ...extra, role: 'main', href: location.href, t: Date.now() } }).catch(() => {});
};
window.__coraCaptureTest = async () => {
  try { await window.__coraCaptureTestInner(); } catch (e) { const I = window.__TAURI_INTERNALS__; I.invoke('probe_report', { payload: { event: 'capture-test-error', message: String(e && e.stack || e) } }); }
};
window.__coraCaptureTestInner = async () => {
  const api = window.electronAPI;
  const report2 = (event, extra) => window.__coraReport(event, extra);
  const step = async (name, fn) => {
    try { return await fn(); } catch (e) {
      report2('capture-step-error', { step: name, name: e && e.name, message: String(e && (e.message || e)), type: typeof e });
      throw e;
    }
  };
  const t0 = performance.now();
  const captions = [];
  const levels = [];
  const states = [];
  await step('listen-caption', () => api.onLiveCaption((c) => captions.push({ at: Math.round(performance.now() - t0), final: c.final, track: c.track, text: c.text })));
  await step('listen-level', () => api.onAudioLevel((l) => levels.push(l)));
  await step('listen-state', () => api.onRecordingStateChange((s) => states.push([Math.round(performance.now() - t0), s])));
  const start = await step('start', () => api.startRecording(null, 'new_note'));
  const duringStart = await step('state-during', () => api.getRecordingState());
  await new Promise((r) => setTimeout(r, 4000));
  const tStop = performance.now();
  const stopped = await step('stop', () => api.stopRecording());
  const stopMs = Math.round(performance.now() - tStop);
  report2('capture-stop-via-shim', { start, duringStart, stopped, stopMs,
    captionsBeforeStop: captions.length, levels: levels.length, finals: captions.filter((c) => c.final).map((c) => c.track + ':' + c.text) });
  const start2 = await step('start2', () => api.startRecording(null, 'new_note'));
  const t2 = performance.now();
  await new Promise((r) => setTimeout(r, 14000));
  report2('capture-natural-end', { start2, stateAfter: await step('state-after', () => api.getRecordingState()),
    msSinceStart2: Math.round(performance.now() - t2), states, captions: captions.length, finals: captions.filter((c) => c.final).length, levels: levels.length });
};
