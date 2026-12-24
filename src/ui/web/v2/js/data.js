// What the v2 sidebar and pages share: the meeting list (GET /api/dashboard,
// polled while something is pending), Folders, stage labels, the pending
// suggestion count, app-level Surface contributions, and the Recording
// session state from the main process (window.electronAPI).
// Classic script sharing global scope with the other v2 files.

const store = { recordings: [], folders: [], stages: {}, suggested: 0, appSurfaces: [], recording: 'idle', loaded: false };
const PENDING = new Set(['recording', 'processing', 'paused']);
// Another try cannot find sound that was never recorded.
const canRetry = r => !['no_audio', 'corrupted_audio'].includes(r.failure?.code);
// More can be recorded for a meeting that has its transcript, while nothing else is being recorded.
const canContinue = r => !PENDING.has(r.analysis_stage) && !['failed', 'needs_diarization'].includes(r.analysis_stage)
  && !r.continuation_status && !['recording', 'paused'].includes(store.recording);
const listeners = [];
function onStoreChange(fn){ listeners.push(fn); }
function storeChanged(){ listeners.forEach(fn => { try{ fn(store); }catch(error){ console.error(error); } }); }

let pollTimer = null;
let processingIds = '';
async function refreshMeetings(){
  let data;
  try{ data = await api('/api/dashboard'); }
  catch(error){   // busy or starting: ask again, or the list stands still for good
    clearTimeout(pollTimer);
    pollTimer = setTimeout(() => refreshMeetings().catch(() => {}), document.hidden ? 20000 : 5000);
    throw error;
  }
  store.recordings = data.recordings || [];
  store.storage = data.storage || null;
  store.loaded = true;
  clearTimeout(pollTimer);
  // A call being recorded changes nothing in the list until it ends, and setRecordingState refreshes then:
  // only processing is worth following closely, and only while someone can see it.
  const processing = store.recordings.some(r => r.analysis_stage === 'processing' || r.continuation_status === 'processing');
  // Just started or stopped: the server is still being told, so the list is behind for a moment.
  const behind = store.recording === 'recording' ? !liveMeeting() : store.recording !== 'paused' && store.recordings.some(r => r.continuation_status === 'recording');
  const soon = (processing || behind) && !document.hidden;
  if(processing || behind || liveMeeting()) pollTimer = setTimeout(() => refreshMeetings().catch(() => {}), behind && soon ? 1000 : soon ? 3000 : 20000);
  storeChanged();
  // A meeting that finished may have brought suggestions.
  const now = store.recordings.filter(r => r.analysis_stage === 'processing').map(r => r.id);
  const finished = processingIds.split(' ').some(id => id && !now.includes(id));
  processingIds = now.join(' ');
  if(finished){ refreshSuggestedCount(); refreshAppSurfaces(); }
}
// Hidden, the list is followed slowly: catch up when the window is back.
if(typeof document !== 'undefined') document.addEventListener?.('visibilitychange', () => { if(!document.hidden && pollTimer) refreshMeetings().catch(() => {}); });
async function refreshFolders(){
  store.folders = (await api('/api/folders')).folders || [];
  storeChanged();
}
async function refreshSuggestedCount(){
  try{ store.suggested = (await api('/api/outbox/count')).count || 0; }catch(error){ store.suggested = 0; }
  storeChanged();
}
async function refreshAppSurfaces(){
  try{ store.appSurfaces = await loadSurfaces('app'); }catch(error){ store.appSurfaces = []; }
  storeChanged();
}
async function refreshStages(){
  try{ store.stages = (await api('/api/plugins')).stages || {}; }catch(error){ store.stages = {}; }
}
async function refreshAll(){
  await Promise.all([refreshMeetings().catch(error => console.error(error)), refreshFolders().catch(() => {}), refreshSuggestedCount(), refreshAppSurfaces(), refreshStages()]);
}

const stageLabel = (stage) => store.stages[stage] || { recording: 'Recording', paused: 'Paused', processing: 'Processing', failed: 'Failed', ready: 'Ready' }[stage] || String(stage || '').replace(/_/g, ' ');
const meetingById = (id) => store.recordings.find(r => r.id === id) || null;
const folderName = (id) => store.folders.find(f => f.id === id)?.name || '';
const liveMeeting = () => store.recordings.find(r => r.analysis_stage === 'recording') || store.recordings.find(r => r.analysis_stage === 'paused')
  || store.recordings.find(r => r.continuation_status === 'recording') || null;   // more being recorded for a finished meeting

// ---- Recording session (main process); the floater, Call prompt and menu bar are unchanged ----
const electron = () => window.electronAPI || null;
let recordingStartedAt = null;   // of the part being recorded; null when it began before this window
let recordedMs = 0;              // before it: Pause ends a part
let stateKnown = false;
let openLiveOnStart = false;
function setRecordingState(state){
  const was = store.recording;
  store.recording = state || 'idle';
  const now = Date.now();
  if(store.recording === 'recording'){
    if(stateKnown && was !== 'recording') recordingStartedAt = now;
  }else if(store.recording === 'paused'){
    if(was === 'recording'){ recordedMs = elapsedMs(now); recordingStartedAt = null; }
  }else{ recordingStartedAt = null; recordedMs = 0; }
  stateKnown = true;
  storeChanged();
  if(store.recording !== was) refreshMeetings().then(() => {
    if(store.recording === 'recording' && openLiveOnStart){ openLiveOnStart = false; const live = liveMeeting(); if(live) go('meeting', { id: live.id, focus: 'notepad' }); }
  }).catch(() => {});
}
async function startRecording(){
  const e = electron();
  if(!e?.startRecording){ toast('Recording is only available in the Cora app.', true); return; }
  if(store.recording === 'recording' || store.recording === 'paused'){ const live = liveMeeting(); if(live) go('meeting', { id: live.id }); return; }
  openLiveOnStart = true;
  try{
    const result = await e.startRecording(null, 'new_note');
    if(result && result.ok === false){ openLiveOnStart = false; toast(result.error || 'Could not start recording.', true); }
  }catch(error){ openLiveOnStart = false; toast(error.message || 'Could not start recording.', true); }
}
async function controlRecording(verb){
  const e = electron();
  const fn = { stop: e?.stopRecording, pause: e?.pauseRecording, resume: e?.resumeRecording }[verb];
  if(!fn){ toast('Recording is only available in the Cora app.', true); return; }
  try{ await fn(); }catch(error){ toast(error.message || `Could not ${verb} recording.`, true); }
}
function elapsedMs(now){
  if(recordingStartedAt) return recordedMs + now - recordingStartedAt;
  const live = liveMeeting();
  const since = new Date((live && !live.continuation_status && live.recorded_at) || NaN).getTime();
  return recordedMs || (Number.isNaN(since) ? 0 : Math.max(0, now - since));
}
function recordingElapsed(){
  const ms = store.recording === 'paused' ? recordedMs : elapsedMs(Date.now());
  return ms ? fmtDuration(ms / 1000) : '';
}
function watchRecordingState(){
  const e = electron();
  if(!e?.onRecordingStateChange) return;
  e.onRecordingStateChange(setRecordingState);
  e.getRecordingState?.().then(setRecordingState).catch(() => {});
}
