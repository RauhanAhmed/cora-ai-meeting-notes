// Home in the v2 shell: the meeting list with date, duration, people and
// status, processing progress and failures on the row, every classic filter
// (search, Folder, stage, meeting type, person, date range) and the
// recording controls. Classic script sharing global scope with the other v2 files.

const homeFilters = { q: '', folder: '', stage: '', type: '', person: '', from: '', to: '' };
let meetingTypes = null;
let filtersOpen = false;
const PANEL_FILTERS = ['person', 'type', 'stage', 'from', 'to'];   // a folder already shows as the page title
const filtersInUse = () => PANEL_FILTERS.filter(k => homeFilters[k]).length;
const progressCache = {};

function filteredMeetings(f = homeFilters){
  const q = f.q.trim().toLowerCase();
  return store.recordings.filter(r => {
    if(q){
      const hay = [r.title, r.call_summary?.overview, ...(r.participant_names || [])].join(' ').toLowerCase();
      if(!hay.includes(q)) return false;
    }
    if(f.folder && r.folder_id !== f.folder) return false;
    if(f.stage && r.analysis_stage !== f.stage) return false;
    if(f.type && String(r.archetype_id ?? '') !== f.type) return false;
    if(f.person && !(r.participant_names || []).includes(f.person)) return false;
    if(f.from && (!r.recorded_at || r.recorded_at.slice(0, 10) < f.from)) return false;
    if(f.to && (!r.recorded_at || r.recorded_at.slice(0, 10) > f.to)) return false;
    return true;
  });
}

function statusCell(r){
  const stage = r.analysis_stage;
  // Ready is the normal state: saying so on every row is noise.
  const pill = stage === 'ready' ? '' : `<span class="status ${esc(stage)}">${esc(stageLabel(stage))}</span>`;
  const p = progressCache[r.id];
  const progress = stage === 'processing' && p?.active ? `<div class="progress" role="progressbar" aria-valuenow="${Math.round(p.percent || 0)}" aria-valuemin="0" aria-valuemax="100" title="${esc(p.stage || '')}"><i style="width:${Math.min(100, Math.max(5, p.percent || 10))}%"></i></div>` : '';
  const cont = r.continuation_status ? `<div class="s">${r.continuation_status === 'recording' ? 'Recording more audio…' : 'Processing more audio…'}</div>` : '';
  const fail = stage === 'failed' ? `<div class="fail">${esc(r.failure?.message || 'Processing did not finish.')}${canRetry(r) ? ` <button type="button" class="btn sm" data-retry="${esc(r.id)}">Retry</button>` : ''}</div>` : '';
  const run = stage === 'needs_diarization' && r.audio_url ? ` <button type="button" class="btn sm" data-retry="${esc(r.id)}">Process</button>` : '';
  return `${pill}${run}${progress}${cont}${fail}`;
}

const dayKey = value => (value ? new Date(value).toDateString() : '');
function dayLabel(value){
  if(!value) return 'No date';
  const day = new Date(value), now = new Date(), ago = n => new Date(now.getFullYear(), now.getMonth(), now.getDate() - n).toDateString();
  if(day.toDateString() === ago(0)) return 'Today';
  if(day.toDateString() === ago(1)) return 'Yesterday';
  return day.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', ...(day.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) });
}
const timeOfDay = value => (value ? new Date(value).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '');

function meetingRow(r){
  const names = r.participant_names || [];
  const folder = !homeFilters.folder && r.folder_id && folderName(r.folder_id);
  const about = [folder, r.call_summary?.overview].filter(Boolean).join(' · ');
  return `<div class="mrow meet" role="button" tabindex="0" data-go="meeting" data-id="${esc(r.id)}">
    <span class="when" title="${esc(fmtDate(r.recorded_at))}">${esc(timeOfDay(r.recorded_at))}</span>
    <div><div class="t">${esc(r.title || 'Untitled meeting')}</div>${about ? `<div class="s">${esc(about)}</div>` : ''}${statusCell(r)}</div>
    <div class="avs" title="${esc(names.join(', '))}">${names.slice(0, 4).map(avatar).join('')}${names.length > 4 ? `<span class="s">+${names.length - 4}</span>` : ''}</div>
    <span class="len">${esc(fmtDuration(r.duration_seconds))}</span></div>`;
}
function meetingDays(rows){
  let day = null;
  return rows.map(r => {
    const head = dayKey(r.recorded_at) === day ? '' : `<h2 class="day">${esc(dayLabel(r.recorded_at))}</h2>`;
    day = dayKey(r.recorded_at);
    return head + meetingRow(r);
  }).join('');
}

// Written only when it differs: the list is drawn on every poll, and new elements would drop the focus
// and any click under way.
function setHtml(host, html){
  if(host._html === html && host.firstChild) return false;
  host._html = html; host.innerHTML = html;
  return true;
}
function renderMeetingRows(){
  const host = $('#homeRows'); if(!host) return;
  if(!store.loaded){ host.innerHTML = '<p class="loading"><span class="spin"></span> Loading meetings…</p>'; return; }
  const rows = filteredMeetings();
  setHtml(host, rows.length ? meetingDays(rows)
    : store.recordings.length ? '<div class="empty"><strong>No meetings match.</strong>Try clearing a filter.</div>'
      : '<div class="empty"><strong>No meetings yet.</strong>Start a new note, or join a call and Cora will offer to record it.</div>');
  for(const r of rows.filter(x => x.analysis_stage === 'processing')) refreshProgress(r.id);
}

async function refreshProgress(id){
  try{
    const p = await api(`/api/recording/progress?id=${encodeURIComponent(id)}`);
    const changed = JSON.stringify(progressCache[id]) !== JSON.stringify(p);
    progressCache[id] = p;
    if(changed && shell.page === 'home') renderMeetingRows();
  }catch(error){ /* progress is a hint */ }
}

function homeControls(){
  const people = [...new Set(store.recordings.flatMap(r => r.participant_names || []))].sort();
  const opt = (v, label, cur) => `<option value="${esc(v)}"${String(v) === String(cur) ? ' selected' : ''}>${esc(label)}</option>`;
  const live = store.recording === 'recording' || store.recording === 'paused';
  return `<div class="home-head"><div><h1 class="ptitle">${esc(homeFilters.folder ? folderName(homeFilters.folder) || 'Folder' : 'Home')}</h1></div>
    <div class="rec-actions">${live ? `<span class="status recording">${store.recording === 'recording' ? '<i class="rec-dot"></i>Recording' : 'Paused'} ${esc(recordingElapsed())}</span>
      ${store.recording === 'recording' ? '<button class="btn" type="button" data-rec="pause">Pause</button>' : '<button class="btn" type="button" data-rec="resume">Resume</button>'}
      <button class="btn danger" type="button" data-rec="stop">Stop</button>${liveMeeting() ? `<button class="btn" type="button" data-go="meeting" data-id="${esc(liveMeeting().id)}">Open live note</button>` : ''}`
      : '<button class="btn pri" type="button" data-rec="start"><i class="rec-dot"></i>New note</button>'}</div></div>
    <div class="find" role="search">
      <label class="find-in">${glyph('search')}<input type="search" class="inp" id="homeSearch" placeholder="Search titles, summaries and people" aria-label="Search meetings" value="${esc(homeFilters.q)}"></label>
      <button type="button" class="btn${filtersInUse() ? ' using' : ''}" id="homeFiltersBtn" aria-expanded="${filtersOpen}" aria-controls="homeFilters">${glyph('filter')}<span>Filter</span>${filtersInUse() ? `<b>${filtersInUse()}</b>` : ''}</button>
    </div>
    <div class="filters" id="homeFilters"${filtersOpen ? '' : ' hidden'}>
      <select class="inp" data-filter="folder" aria-label="Folder">${opt('', 'Any folder', homeFilters.folder)}${store.folders.map(f => opt(f.id, f.name, homeFilters.folder)).join('')}</select>
      <select class="inp" data-filter="person" aria-label="Person">${opt('', 'Anyone', homeFilters.person)}${people.map(n => opt(n, n, homeFilters.person)).join('')}</select>
      <select class="inp" data-filter="type" aria-label="Meeting type">${opt('', 'Any type', homeFilters.type)}${(meetingTypes || []).map(t => opt(t.id, t.name, homeFilters.type)).join('')}</select>
      <select class="inp" data-filter="stage" aria-label="Status">${opt('', 'Any status', homeFilters.stage)}${Object.entries(store.stages).map(([id, label]) => opt(id, label, homeFilters.stage)).join('')}</select>
      <span class="dates"><label>From <input type="date" class="inp" data-filter="from" aria-label="From date" value="${esc(homeFilters.from)}"></label> <label>to <input type="date" class="inp" data-filter="to" aria-label="To date" value="${esc(homeFilters.to)}"></label></span>
      <button type="button" class="btn q sm" id="homeFiltersClear"${filtersInUse() ? '' : ' hidden'}>Clear</button>
    </div>`;
}

async function renderHome(host, params = {}){
  if(params.folder !== undefined) homeFilters.folder = params.folder || '';
  if(params.q !== undefined) homeFilters.q = params.q;
  setCrumb(homeFilters.folder ? [{ label: 'Home', go: 'home', params: { folder: '' } }, { label: folderName(homeFilters.folder) || 'Folder' }] : [{ label: 'Home' }]);
  if(meetingTypes === null){
    meetingTypes = [];
    api('/api/onboarding/meeting-types').then(r => { meetingTypes = r.meeting_types || []; if(shell.page === 'home') drawHome(); }).catch(() => {});
  }
  host.innerHTML = '<div class="page" id="homePage"></div>';
  drawHome();
}
function drawHome(){
  const page = $('#homePage'); if(!page) return;
  const focused = document.activeElement?.id === 'homeSearch';
  setHtml(page, `${homeControls()}<div id="homeRows"></div>`);
  renderMeetingRows();
  if(focused){ const s = $('#homeSearch'); s.focus(); }
}
definePage('home', { title: 'Home', render: renderHome });
onStoreChange(() => { if(shell.page === 'home') { if(document.activeElement?.closest?.('.find,.filters')) renderMeetingRows(); else drawHome(); } });

function markFilters(){
  const n = filtersInUse(), b = $('#homeFiltersBtn'); if(!b) return;
  b.classList.toggle('using', n > 0);
  b.innerHTML = `${glyph('filter')}<span>Filter</span>${n ? `<b>${n}</b>` : ''}`;
  $('#homeFiltersClear').hidden = !n;
}
addEventListener('click', event => {
  if(event.target.closest('#homeFiltersBtn')){
    filtersOpen = !filtersOpen;
    $('#homeFilters').hidden = !filtersOpen;
    $('#homeFiltersBtn').setAttribute('aria-expanded', String(filtersOpen));
  }else if(event.target.closest('#homeFiltersClear')){
    PANEL_FILTERS.forEach(k => { homeFilters[k] = ''; });
    drawHome();
  }
});
addEventListener('input', event => {
  if(event.target.id !== 'homeSearch') return;
  homeFilters.q = event.target.value;
  trackActionSettled('search', homeFilters.q);
  renderMeetingRows();
});
addEventListener('change', event => {
  const f = event.target.closest('[data-filter]');
  if(f){
    homeFilters[f.dataset.filter] = f.value;
    trackAction('filter');
    if(f.dataset.filter === 'folder') drawHome(); else { renderMeetingRows(); markFilters(); }
    markNav();
    return;
  }
  if(event.target.id === 'homeSearch' && event.target.value.trim()) track('search_used', { where: 'meetings' });
});
// Retry reruns processing (the request returns when it finishes); the row
// shows progress meanwhile from the polled meeting list.
function retryProcessing(id){
  trackAction('retry');
  toast('Processing started. You can keep working.');
  api('/api/process-recording', { method: 'POST', body: JSON.stringify({ id }) })
    .then(() => toast('Processing finished.'))
    .catch(error => toast(error.message, true))
    .finally(() => refreshMeetings().catch(() => {}));
  setTimeout(() => refreshMeetings().catch(() => {}), 600);
}
addEventListener('click', event => {
  const retry = event.target.closest('[data-retry]');
  if(!retry) return;
  event.stopPropagation();
  retry.disabled = true;
  retryProcessing(retry.dataset.retry);
}, true);
