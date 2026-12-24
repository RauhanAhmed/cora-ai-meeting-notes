// Shared helpers, app state, API client, view switching, dashboard load.
// Classic script sharing global scope with the other files in index.html (load order matters).

const $ = (q, root=document) => root.querySelector(q);
const $$ = (q, root=document) => [...root.querySelectorAll(q)];
let data = null;
let selectedDetail = null;
// Refreshes the Copy ID button after selectedDetail changes; title-editor.js
// replaces it once the page is set up. A no-op until then (and in pages that
// load only some scripts).
let syncCopyRecordingIdButton = () => {};

// Views: every page in the window registers here by id. Core pages register
// below; plugin pages register from src/ui/web/plugins/<id>.js (see plugin-host.js).
const views = {};
function registerView(id, {title, subtitle, onShow} = {}){
  const view = views[id] || {title: id, subtitle: '', onShow: null};
  views[id] = {
    title: title ?? view.title,
    subtitle: subtitle ?? view.subtitle,
    onShow: onShow ?? view.onShow,
  };
}
registerView('recordings', {title: 'Home', subtitle: 'Click a recording to view its analysis.'});
registerView('recording-detail', {title: 'Detail'});
registerView('people', {title: 'People', subtitle: 'Everyone Cora has recognized across your recordings — auto-matched from voice, editable anytime.', onShow: () => renderPeople()});
registerView('person-detail', {title: 'Person'});
registerView('memory', {title: 'Memory', subtitle: 'Names, terms, and context Cora has picked up from your own meetings, used to bias transcription toward the words you actually say.', onShow: () => loadMemory()});
registerView('settings', {title: 'Settings', onShow: () => loadSettingsView()});

// Stage id -> label, from GET /api/plugins (core stages plus enabled plugins').
let stageLabels = {};
const PENDING_STAGES = new Set(['recording', 'processing', 'paused']);
function toast(message, error=false){ const node=$('#toast'); node.textContent=message; node.classList.toggle('error', error); node.classList.add('show'); setTimeout(()=>node.classList.remove('show'), 3500); }
function stagePill(stage){ return `<span class="stage-pill ${esc(stage)}">${esc(stageLabels[stage] || stage)}</span>`; }
// "Processing failed": the plain-language reason and a Retry that reruns
// processing (see retryProcessing in detail-actions.js). Empty otherwise.
function failureNotice(record){
  if(record?.analysis_stage !== 'failed') return '';
  const message = record.failure?.message || 'Processing did not finish.';
  return `<p class="failure-message">${esc(message)}</p><button type="button" class="button secondary small" data-retry-processing="${esc(record.id)}">Retry</button>`;
}

let currentView = 'recordings';
let selectedRecordingId = null;

function showView(name){
  if(!views[name] || !$(`#view-${name}`)){
    console.warn(`Unknown view "${name}", showing Home instead.`);
    name = 'recordings';
  }
  const view = views[name];
  currentView = name;
  $$('.view').forEach(v => v.classList.toggle('active', v.id === `view-${name}`));
  $$('.nav-item').forEach(v => v.classList.toggle('active', v.dataset.view === name));
  $('#viewTitle').textContent = view.title;
  $('#viewSubtitle').textContent = view.subtitle || '';
  if(name !== 'recording-detail') {
    stopLiveFeedPolling();
    selectedRecordingId = null;
  }
  if(view.onShow) Promise.resolve(view.onShow($(`#view-${name}`))).catch(error => toast(error.message, true));
}

async function renderPeople(){
  const host = $('#peopleList'); if(!host) return;
  host.innerHTML = '<p class="muted">Loading…</p>';
  const { people } = await api('/api/people');
  host.innerHTML = people.length ? people.map(p => `
    <div class="session-row" data-open-person="${esc(p.id)}" role="button" tabindex="0" style="grid-template-columns:2fr 1fr 1fr auto">
      <div><div class="person-name">${esc(p.name)}${p.is_self ? ' <span class="stage-pill coached">You</span>' : ''}</div><p>${esc([p.role, p.organization].filter(Boolean).join(' · ') || 'No role set')}</p></div>
      <span>${esc((p.tags||[]).join(', ')) || '—'}</span>
      <span>${p.recordings_count || 0} recording${p.recordings_count === 1 ? '' : 's'}</span>
      <span>›</span>
    </div>
  `).join('') : '<p class="muted">No people yet. Add someone above, or confirm a speaker on a recording.</p>';
}

async function openPerson(id){
  showView('person-detail');
  $('#personDetailTitle').textContent = 'Loading...';
  const { person, recordings } = await api(`/api/person?id=${encodeURIComponent(id)}`);
  $('#personDetailTitle').textContent = person.name;
  const host = $('#personDetail');
  const otherPeople = (await api('/api/people')).people.filter(p => p.id !== person.id);
  host.innerHTML = `
    <article class="panel">
      <span class="kicker">IDENTITY</span>
      <div class="speaker-fields" style="margin-top:12px">
        <input data-person-field="name" value="${esc(person.name)}" placeholder="Name">
        <input data-person-field="role" value="${esc(person.role||'')}" placeholder="Role">
        <input data-person-field="organization" value="${esc(person.organization||'')}" placeholder="Organization">
      </div>
      <div class="workflow-actions" style="margin-top:12px"><button class="button primary" data-save-person="${esc(person.id)}">Save</button></div>
    </article>
    <article class="panel" id="personAccounts" style="margin-top:16px" hidden></article>
    <article class="panel" style="margin-top:16px">
      <span class="kicker">SEEN IN</span><h2>${recordings.length} recording${recordings.length === 1 ? '' : 's'}</h2>
      ${recordings.length ? `<div style="display:flex; flex-direction:column; gap:8px; margin-top:12px">${recordings.map(r => `
        <div data-open-id="${esc(r.id)}" role="button" tabindex="0" style="display:flex; justify-content:space-between; padding:10px 0; border-top:1px solid var(--hairline); cursor:pointer">
          <span>${esc(r.title)}</span><small class="muted">${fmtDate(r.recorded_at)} · ${esc(r.confidence)}${r.confirmed ? ' · confirmed' : ''}</small>
        </div>`).join('')}</div>` : '<p class="muted">Not yet matched in any recording.</p>'}
    </article>
    ${otherPeople.length ? `<article class="panel" style="margin-top:16px">
      <span class="kicker">DUPLICATE?</span><h2>Merge into another person</h2>
      <p class="muted">If this is the same person as someone else in the list, merge their recordings here and remove this entry.</p>
      <div class="workflow-controls" style="margin-top:12px; display:flex; gap:12px">
        <select id="mergeTarget">${otherPeople.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('')}</select>
        <button class="button secondary" data-merge-person="${esc(person.id)}">Merge into selected</button>
      </div>
    </article>` : ''}
  `;
  renderPersonAccounts(person.id);
}

let pollTimer = null;
// Hidden, the list is followed slowly: catch up when the window is back.
document.addEventListener?.('visibilitychange', () => { if (!document.hidden && pollTimer) load(); });
async function load(){
  data = await api('/api/dashboard');
  renderSessions(); renderStorage();

  // A recording with a live continuation_status is NOT itself pending (it's
  // a finished meeting with a pause/resume or "Continue this meeting"
  // segment running) — the segment itself is hidden from this list on
  // purpose (api/views.all_recordings), so without this check it would be
  // the only sign anything is still happening, and polling would stop
  // before that in-progress banner ever got to update or clear.
  const hasPending = (data.recordings || []).some(r => PENDING_STAGES.has(r.analysis_stage) || r.continuation_status);
  clearTimeout(pollTimer);
  // A call being recorded changes nothing in the list until it ends (main.js says so then):
  // reloading every meeting every 3 s for the whole call was a sixth of a core.
  const processing = (data.recordings || []).some(r => PENDING_STAGES.has(r.analysis_stage) && !['recording', 'paused'].includes(r.analysis_stage));
  if (hasPending) pollTimer = setTimeout(load, processing && !document.hidden ? 3000 : 20000);

  // Auto-refresh the open recording if currently viewing details and it changed
  if (selectedRecordingId && currentView === 'recording-detail') {
    const freshRec = (data.recordings || []).find(r => r.id === selectedRecordingId);
    if (freshRec && (!selectedDetail || freshRec.duration_seconds !== selectedDetail.duration_seconds || freshRec.analysis_stage !== selectedDetail.analysis_stage || freshRec.title !== selectedDetail.title || freshRec.continuation_status !== selectedDetail.continuation_status)) {
      await loadSelectedRecording(selectedRecordingId);
    }
  }
}

// Set by New note (new-note.js): the next jump to the live Recording also
// puts the cursor in its Notepad.
let focusNotepadOnLiveOpen = false;

async function jumpToLiveRecording(){
  await load();
  const recordings = data?.recordings || [];
  const live = recordings.find(r => r.analysis_stage === 'recording') || recordings.find(r => r.analysis_stage === 'paused');
  const focusNotepad = focusNotepadOnLiveOpen;
  focusNotepadOnLiveOpen = false;
  if (!live) return;
  await openInRecordings(live.id);
  if (focusNotepad) $('#notepadNotes')?.focus();
}


$('#createPersonForm')?.addEventListener('submit', async event => {
  event.preventDefault();
  const name = $('#createPersonName').value.trim();
  const feedback = $('#createPersonFeedback');
  if(!name){ feedback.textContent = 'Enter a name.'; return; }
  const button = $('#createPersonBtn');
  button.disabled = true;
  feedback.textContent = 'Saving…';
  try{
    const result = await api('/api/people/create', {method:'POST', body:JSON.stringify({
      name, role:$('#createPersonRole').value.trim(), organization:$('#createPersonOrganization').value.trim()
    })});
    track('person_added', { source: 'people_page' });
    $('#createPersonForm').reset();
    feedback.textContent = `Added ${result.person.name}.`;
    await renderPeople();
  }catch(error){ feedback.textContent = error.message; }
  finally{ button.disabled = false; }
});
