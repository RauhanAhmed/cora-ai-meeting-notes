// Settings view: profile, models, MCP config, logs (providers and keys: providers.js).
// Classic script sharing global scope with the other files in index.html (load order matters).

// --- Settings ---
$$('.settings-nav-item').forEach(tab => tab.addEventListener('click', () => {
  $$('.settings-nav-item').forEach(t => t.classList.toggle('active', t === tab));
  $$('.settings-panel').forEach(p => p.hidden = p.dataset.settingsContent !== tab.dataset.settingsPanel);
  if(tab.dataset.settingsPanel === 'recording') return loadMicrophonePicker('#settingsMicrophone');
  if(tab.dataset.settingsPanel === 'beta') return loadBetaSettings();
  if(tab.dataset.settingsPanel === 'connections') return renderConnectionsSettings().catch(error => toast(error.message, true));
}));

// --- Beta (share toggle, name for the Cora team, what is shared, audio retention) ---
const BETA_NUMBER_FIELDS = { '#settingsAudioRetentionDays': 'audio_retention_days', '#settingsAudioCapMb': 'audio_cap_mb' };

async function loadBetaSettings(){
  try{
    const keys = ['share_usage', 'beta_display_name', ...Object.values(BETA_NUMBER_FIELDS)];
    const values = await Promise.all(keys.map(key => api(`/api/settings?key=${key}`).then(r => r.value)));
    const byKey = Object.fromEntries(keys.map((key, i) => [key, values[i]]));
    $('#settingsShareUsage').checked = byKey.share_usage === true;
    $('#settingsBetaName').value = byKey.beta_display_name || '';
    for(const [selector, key] of Object.entries(BETA_NUMBER_FIELDS)){
      $(selector).value = byKey[key] == null ? '' : String(byKey[key]);
      $(selector).dataset.saved = $(selector).value;
    }
  }catch(error){ toast(error.message, true); }
  await loadShareStatus();
}

// What the sender can actually do, under the toggle: a switched-on toggle in a
// build with no receiver used to look like sharing while nothing ever left the Mac.
const SHARE_OFF_TEXT = {
  no_receiver: "This copy of Cora can't share with the Cora team: it was built without the team's receiver. Update to the latest version, or reinstall from the team setup page.",
  lockdown: 'Sharing is off: enterprise lockdown is on.',
};

function shareStatusText(status){
  if(!status || typeof status !== 'object') return '';
  if(status.sharing_off_reason) return SHARE_OFF_TEXT[status.sharing_off_reason] || '';
  if(status.sharing_enabled !== true) return '';
  if(status.last_error) return `Last send failed: ${status.last_error}`;
  const waiting = status.unsent_events ? `${status.unsent_events} events waiting to send.` : '';
  if(status.last_flush_at) return `Last sent ${new Date(status.last_flush_at).toLocaleString()}.${waiting ? ' ' + waiting : ''}`;
  return waiting;
}

async function loadShareStatus(){
  const el = $('#settingsShareStatus');
  if(!el) return;
  let text = '';
  try{ text = shareStatusText(await api('/api/beta/status')); }catch{}
  el.textContent = text;
  el.hidden = !text;
}

$('#settingsShareUsage')?.addEventListener('change', async (e) => {
  try{ await saveSetting('share_usage', e.target.checked); toast(e.target.checked ? 'Sharing with the Cora team' : 'Sharing turned off'); }
  catch(error){ toast(error.message, true); }
  await loadShareStatus();
});

$('#settingsBetaName')?.addEventListener('change', async (e) => {
  try{ await saveSetting('beta_display_name', e.target.value.trim() || null); toast('Saved'); }
  catch(error){ toast(error.message, true); }
});

for(const [selector, key] of Object.entries(BETA_NUMBER_FIELDS)){
  $(selector)?.addEventListener('change', async (e) => {
    const field = e.target;
    try{
      await saveSetting(key, Number(field.value));
      field.dataset.saved = field.value;
      toast('Saved');
    }catch(error){
      field.value = field.dataset.saved ?? '';
      toast(error.message, true);
    }
  });
}

$('#settingsShowShared')?.addEventListener('click', async () => {
  try{
    const res = await api('/api/events/export');
    if(window.electronAPI?.revealPath) await window.electronAPI.revealPath(res.path);
    else await api('/api/open-folder', { method: 'POST', body: '{}' });  // the export sits in the data folder
  }catch(error){ toast(error.message, true); }
});

// --- Microphone picker (Settings > Recording, and the onboarding permissions step) ---
// Options: "System default" (value '', saved as null), then every input
// device by its macOS name, the current system default annotated. Re-listed
// from the capture helper each time it is shown and on Refresh.
const microphoneDevices = {};  // select selector -> devices last listed into it

async function loadMicrophonePicker(selector){
  const select = $(selector);
  if(!select) return;
  try{
    const [list, saved] = await Promise.all([
      api('/api/audio-devices'),
      api('/api/settings?key=microphone'),
    ]);
    const devices = list.devices || [];
    microphoneDevices[selector] = devices;
    const chosen = saved.value || null;
    const match = chosen && (devices.find(d => d.unique_id === chosen.unique_id) || devices.find(d => d.name === chosen.name));
    // A saved choice that is not plugged in stays visibly chosen (recordings
    // still ask for it and fall back to System default), not shown as System default.
    const missing = chosen && !match && chosen.unique_id
      ? [{value: chosen.unique_id, label: `${chosen.name || chosen.unique_id} (not connected)`, attrs: ' selected disabled'}]
      : [];
    const options = [{value: '', label: 'System default'}].concat(missing, devices.map(d => ({
      value: d.unique_id, label: d.name + (d.is_default ? ' (system default)' : ''),
    })));
    select.innerHTML = options.map(o => `<option value="${esc(o.value)}"${o.attrs || ''}>${esc(o.label)}</option>`).join('');
    select.value = match ? match.unique_id : missing.length ? chosen.unique_id : '';
  }catch(error){ toast(error.message, true); }
}

// Saves on change (System default clears the setting); Refresh re-lists.
function wireMicrophonePicker(selector, refreshSelector){
  $(selector)?.addEventListener('change', async (e) => {
    const device = (microphoneDevices[selector] || []).find(d => d.unique_id === e.target.value);
    try{
      await saveSetting('microphone', device ? { unique_id: device.unique_id, name: device.name } : null);
      toast('Saved — used from the next recording');
    }catch(error){ toast(error.message, true); }
  });
  $(refreshSelector)?.addEventListener('click', () => loadMicrophonePicker(selector));
}
wireMicrophonePicker('#settingsMicrophone', '#settingsMicrophoneRefresh');

let settingsSelectedMeetingTypes = new Set();

async function loadSettingsView(){
  const recordingPanel = $$('.settings-panel').find(p => p.dataset.settingsContent === 'recording');
  if(recordingPanel && !recordingPanel.hidden) loadMicrophonePicker('#settingsMicrophone');
  const betaPanel = $$('.settings-panel').find(p => p.dataset.settingsContent === 'beta');
  if(betaPanel && !betaPanel.hidden) loadBetaSettings();
  try{
    const status = await api('/api/onboarding/status');
    if($('#settingsName')) $('#settingsName').value = status.self_name || '';
    if($('#settingsProfession')) $('#settingsProfession').value = status.profession || '';
  }catch(error){ toast(error.message, true); }
  try{
    const [work, contextOn] = await Promise.all(['work_context', 'notes_context_enabled'].map(key =>
      api('/api/settings', { method: 'POST', body: JSON.stringify({ key }) })));
    if($('#settingsWorkContext')) $('#settingsWorkContext').value = work.value || '';
    if($('#settingsNotesContext')) $('#settingsNotesContext').checked = contextOn.value === true;
  }catch{}

  try{
    const retain = await api('/api/settings', { method: 'POST', body: JSON.stringify({ key: 'retain_audio' }) });
    if($('#settingsRetainAudio')) $('#settingsRetainAudio').checked = retain.value !== false;
  }catch{}

  await loadOpenAtLogin();

  try{
    const res = await api('/api/onboarding/meeting-types');
    settingsSelectedMeetingTypes = new Set(res.selected || []);
    const host = $('#settingsMeetingTypes');
    if(host) host.innerHTML = (res.meeting_types || []).map(mt => `
      <label>
        <input type="checkbox" data-settings-meeting-type-id="${esc(mt.id)}" ${settingsSelectedMeetingTypes.has(mt.id) ? 'checked' : ''}>
        <span><span class="option-title">${esc(mt.name)}</span><small class="option-sub">${esc(mt.description)}</small></span>
      </label>
    `).join('');
    $$('[data-settings-meeting-type-id]').forEach(input => input.addEventListener('change', () => {
      const id = Number(input.dataset.settingsMeetingTypeId);
      if(input.checked) settingsSelectedMeetingTypes.add(id); else settingsSelectedMeetingTypes.delete(id);
    }));
  }catch(error){ toast(error.message, true); }

  await loadProcessingControls("#settingsProcessing");
  await renderSettingsModels();
  await loadMcpSettings();
  loadLogsSettings();
  await loadProviderSettings();
}

async function renderSettingsModels(){
  const host = $('#settingsModelRows');
  if(!host) return;
  try{
    const [res, modelStatus] = await Promise.all([
      api('/api/onboarding/models'),
      api('/api/models/status').catch(() => null),
    ]);
    const whisperOptions = res.whisper_options || [];
    const whisperRows = whisperOptions.map((o,i) => `<option value="${esc(o.id)}">${esc(o.label)}${o.already_downloaded ? ' · on your Mac' : ''}</option>`).join('');
    const liquidRows = (res.liquid_options || []).map(o => `<option value="${esc(o.id)}" ${o.id === res.selected_liquid_model ? 'selected' : ''}>${esc(o.label)}${o.built_in ? ' · built in, no AI' : o.already_downloaded ? ' · on your Mac' : ''}</option>`).join('');
    const currentWhisper = modelStatus?.whisper?.model_id || whisperOptions[0]?.id;
    host.innerHTML = `
      <div class="settings-model-row">
        <div class="settings-model-icon">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a3 3 0 013 3v6a3 3 0 01-6 0V5a3 3 0 013-3z"/><path d="M19 10v1a7 7 0 01-14 0v-1M12 18v4M9 22h6"/></svg>
        </div>
        <div><div class="model-title">Transcription</div><div class="model-sub">${esc(res.whisper_options?.[0]?.tradeoff || '')}</div></div>
        <select id="settingsWhisperModel" aria-label="Transcription model">${whisperRows}</select>
        <div id="settingsWhisperModelAction" style="margin-left:8px"></div>
      </div>
      <div class="settings-model-row">
        <div class="settings-model-icon">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19V6a2 2 0 012-2h9l5 5v10a2 2 0 01-2 2H6a2 2 0 01-2-2z"/><path d="M9 15h6M9 11h6"/></svg>
        </div>
        <div><div class="model-title">Notes &amp; summaries</div><div class="model-sub">Used for structured notes and multi-format summaries</div></div>
        <select id="settingsLiquidModel" aria-label="Notes and summaries model">${liquidRows}</select>
        <div id="settingsLiquidModelAction" style="margin-left:8px"></div>
      </div>
      <div class="settings-model-row disabled">
        <div class="settings-model-icon">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/></svg>
        </div>
        <div><div class="model-title">Speaker identification</div><div class="model-sub">macOS Accessibility — no model to pick</div></div>
        <span class="badge">Built-in</span>
      </div>
      <div class="settings-model-row disabled">
        <div class="settings-model-icon">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>
        </div>
        <div><div class="model-title">Live captions (Live transcript)</div><div class="model-sub">Off, on this Mac, or Cloud (Vertex): choose it under Processing → Live captions</div></div>
        <span class="badge">Processing</span>
      </div>
    `;
    $('#settingsWhisperModel').value = currentWhisper;
    // Only show a Download action when the currently-selected option needs
    // it — once it's on your Mac, the dropdown selection itself is enough.
    const updateWhisperAction = () => {
      const selected = whisperOptions.find(o => o.id === $('#settingsWhisperModel')?.value);
      const host = $('#settingsWhisperModelAction');
      if(!host) return;
      if(!selected || selected.already_downloaded){ host.innerHTML = ''; return; }
      host.innerHTML = '<button class="button secondary small model-setup-download">Download</button>';
      host.querySelector('.model-setup-download').onclick = () => startModelDownload(selected.id, host, () => {
        selected.already_downloaded = true;
        updateWhisperAction();
      });
    };
    updateWhisperAction();
    $('#settingsWhisperModel')?.addEventListener('change', async (e) => {
      try{ await saveSetting('whisper_model_choice', e.target.value); toast('Saved — used on the next recording processed'); }
      catch(error){ toast(error.message, true); }
      updateWhisperAction();
    });
    const notesAction = () => offerNotesModelDownload(res.liquid_options, $('#settingsLiquidModel'), $('#settingsLiquidModelAction'));
    notesAction();
    $('#settingsLiquidModel')?.addEventListener('change', async (e) => {
      try{ await saveSetting('liquid_model', e.target.value); notesAction(); toast('Saved — used on the next summary generated'); }
      catch(error){ toast(error.message, true); }
    });
  }catch(error){ toast(error.message, true); }
}

$('#settingsProfileSave')?.addEventListener('click', async () => {
  const name = $('#settingsName').value.trim();
  const profession = $('#settingsProfession').value.trim();
  try{
    if(name) await api('/api/onboarding/name', { method: 'POST', body: JSON.stringify({ name }) });
    await saveSetting('profession', profession);
    if($('#settingsWorkContext')) await saveSetting('work_context', $('#settingsWorkContext').value);
    toast('Profile saved');
  }catch(error){ toast(error.message, true); }
});

$('#settingsNotesContext')?.addEventListener('change', async (e) => {
  try{ await saveSetting('notes_context_enabled', e.target.checked); toast('Saved — used on the next notes run'); }
  catch(error){ toast(error.message, true); }
});

$('#settingsRetainAudio')?.addEventListener('change', async (e) => {
  try{ await saveSetting('retain_audio', e.target.checked); toast('Saved'); }
  catch(error){ toast(error.message, true); }
});

// --- Open Cora at login (Preferences) ---
// The macOS login item, read from and written through main (src/main/menu-bar.js),
// which also stores the choice (open_at_login). Hidden outside the app.
async function loadOpenAtLogin(){
  const row = $('#settingsOpenAtLoginRow');
  const toggle = $('#settingsOpenAtLogin');
  if(!row || !toggle) return;
  const bridge = window.electronAPI;
  row.hidden = !bridge?.getOpenAtLogin;
  if(row.hidden) return;
  try{ toggle.checked = (await bridge.getOpenAtLogin()) === true; }
  catch(error){ toast(error.message, true); }
}

$('#settingsOpenAtLogin')?.addEventListener('change', async (e) => {
  const wanted = e.target.checked;
  try{
    const now = await window.electronAPI.setOpenAtLogin(wanted);
    e.target.checked = now === true;
    toast(now === wanted ? (wanted ? 'Cora will open at login' : 'Cora will not open at login') : 'macOS did not accept the change', now !== wanted);
  }catch(error){
    e.target.checked = !wanted;
    toast(error.message, true);
  }
});

$('#settingsMeetingTypesSave')?.addEventListener('click', async () => {
  try{ await saveSetting('meeting_types', [...settingsSelectedMeetingTypes]); toast('Saved'); }
  catch(error){ toast(error.message, true); }
});

$('#settingsOpenFolder')?.addEventListener('click', () => {
  api('/api/open-folder', { method: 'POST', body: '{}' }).catch(error => toast(error.message, true));
});

// MCP settings
async function loadMcpSettings() {
  try {
    const res = await api('/api/mcp/config');
    if ($('#mcpClaudeConfigJson')) {
      $('#mcpClaudeConfigJson').textContent = JSON.stringify(res.claude_desktop_config, null, 2);
    }
    if ($('#mcpCursorConfigJson')) {
      $('#mcpCursorConfigJson').textContent = JSON.stringify(res.cursor_config, null, 2);
    }
    if ($('#mcpClaudeCodeCmd')) {
      $('#mcpClaudeCodeCmd').textContent = res.claude_code_command || '';
    }
  } catch (e) {
    console.warn('Failed to load MCP config:', e);
  }
}

$('#copyMcpClaudeBtn')?.addEventListener('click', () => {
  const text = $('#mcpClaudeConfigJson')?.textContent;
  if (text) { copyText(text); toast('Copied Claude Desktop configuration to clipboard.'); }
});
$('#copyMcpCursorBtn')?.addEventListener('click', () => {
  const text = $('#mcpCursorConfigJson')?.textContent;
  if (text) { copyText(text); toast('Copied Cursor configuration to clipboard.'); }
});
$('#copyMcpCliBtn')?.addEventListener('click', () => {
  const text = $('#mcpClaudeCodeCmd')?.textContent;
  if (text) { copyText(text); toast('Copied CLI command to clipboard.'); }
});

// --- Notifications & logs ---

const LOG_LEVEL_CLASS = { error: 'needs_diarization', warning: 'needs_diarization', info: 'coached' };

async function loadLogsSettings(){
  const urlInput = $('#settingsLogUploadUrl');
  if(urlInput && !urlInput.dataset.loaded){
    try{
      const res = await api('/api/settings', { method: 'POST', body: JSON.stringify({ key: 'log_upload_url' }) });
      urlInput.value = res.value || '';
      urlInput.dataset.loaded = '1';
    }catch{}
  }
  await Promise.all([renderNotificationsList(), renderLogFilesList()]);
}

async function renderNotificationsList(){
  const host = $('#notificationsList');
  if(!host) return;
  try{
    const res = await api('/api/notifications?limit=50');
    const items = res.notifications || [];
    host.innerHTML = items.length ? items.map(n => `
      <div class="model-select-card">
        <div class="model-select-info">
          <h3>${esc(n.title || 'Cora')} <span class="stage-pill ${LOG_LEVEL_CLASS[n.level] || ''}" style="font-size:10px">${esc(n.level || 'info')}</span></h3>
          <p>${esc(n.body || '')}</p>
          <small class="muted">${esc(n.created_at || '')}</small>
        </div>
      </div>
    `).join('') : '<p class="muted">No notifications yet.</p>';
  }catch(error){
    host.innerHTML = `<p class="muted">Couldn't load notifications: ${esc(error.message)}</p>`;
  }
}

async function renderLogFilesList(){
  const host = $('#logFilesList');
  if(!host) return;
  try{
    const res = await api('/api/logs');
    const files = res.files || [];
    host.innerHTML = files.length ? files.map(f => `
      <div class="model-select-card" data-log-name="${esc(f.name)}">
        <div class="model-select-info">
          <h3>${esc(f.name)}${f.is_error_log ? ' <span class="stage-pill needs_diarization" style="font-size:10px">error log</span>' : ''}</h3>
          <p class="muted">${fmtBytes(f.size_bytes)} · updated ${esc(f.modified_at || '')}</p>
        </div>
        <div class="model-setup-action"><button class="button small" data-view-log="${esc(f.name)}">View</button></div>
      </div>
    `).join('') : '<p class="muted">No log files yet.</p>';
    host.querySelectorAll('[data-view-log]').forEach(btn => {
      btn.addEventListener('click', () => viewLogFile(btn.dataset.viewLog));
    });
  }catch(error){
    host.innerHTML = `<p class="muted">Couldn't load logs: ${esc(error.message)}</p>`;
  }
}

async function viewLogFile(name){
  const viewer = $('#logFileViewer');
  if(!viewer) return;
  viewer.style.display = 'block';
  viewer.textContent = 'Loading…';
  try{
    const res = await api(`/api/logs/file?name=${encodeURIComponent(name)}`);
    viewer.textContent = (res.truncated ? `(showing the last ${fmtBytes(res.content.length)} of ${fmtBytes(res.size_bytes)})\n\n` : '') + (res.content || '(empty)');
  }catch(error){
    viewer.textContent = `Couldn't load ${name}: ${error.message}`;
  }
}

async function sendLogsBundle(send){
  const statusEl = $('#logsBundleStatus');
  const urlInput = $('#settingsLogUploadUrl');
  if(statusEl) statusEl.textContent = send ? 'Bundling and sending…' : 'Bundling…';
  try{
    if(send && urlInput?.value.trim()){
      await saveSetting('log_upload_url', urlInput.value.trim());
    }
    const res = await api('/api/logs/bundle', { method: 'POST', body: JSON.stringify({ send }) });
    if(res.sent){
      statusEl.textContent = `Sent — also saved locally at ${res.saved_to}`;
    } else if(send){
      statusEl.textContent = `Couldn't send: ${res.error || 'unknown error'}. Bundle saved at ${res.saved_to}`;
    } else {
      statusEl.textContent = `Saved to ${res.saved_to} (${fmtBytes(res.size_bytes)})`;
    }
  }catch(error){
    statusEl.textContent = `Failed: ${error.message}`;
  }
}

$('#logsBundleSaveBtn')?.addEventListener('click', () => sendLogsBundle(false));
$('#logsBundleSendBtn')?.addEventListener('click', () => sendLogsBundle(true));

// UI shell v2 (docs/specs/ui-shell-v2.md): the switch is the stored setting
// ui_shell, which the main process reads to pick the page on every launch.
async function tryNewLook(){
  await api('/api/settings', { method: 'POST', body: JSON.stringify({ key: 'ui_shell', value: 'v2' }) });
  trackAction('change_setting');
  location.assign('/v2/');
}
$('#settingsTryNewLook')?.addEventListener('click', () => tryNewLook().catch(error => toast(error.message, true)));
