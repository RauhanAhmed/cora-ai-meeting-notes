// Clean transcript: view, copy with speakers/timestamps, edit speakers and text.
// Classic script sharing global scope with the other files in index.html (load order matters).

// --- Clean transcript (view, copy, edit) ---
let transcriptEditing = false;
let transcriptEditingFor = null;

function transcriptSegments(record){
  // Structured per-turn segments from the diarization (preferred — they carry
  // speaker ids for editing); fall back to parsing transcript_diarized.md.
  if(Array.isArray(record?.transcript_segments) && record.transcript_segments.length){
    return record.transcript_segments.map((seg, index) => ({
      index, start: seg.start || '', end: seg.end || '', text: (seg.text || '').trim(),
      speaker: seg.speaker_id === 'You' ? (record.self_name || 'You') : (seg.speaker_name || seg.speaker_id || 'Unknown'),
      speakerId: seg.speaker_id || '',
      source: seg.speaker_source || '',
      // Which engine produced the turn: a cloud Window the cloud engine kept
      // rejecting is transcribed locally ("local") or left as a gap ("gap").
      engine: seg.engine || '', reason: seg.reason || '',
    }));
  }
  const out = [];
  for(const part of (record?.transcript || '').split(/\n(?=\*\*\d{2}:\d{2})/g)){
    const m = part.match(/^\*\*(\d{2}:\d{2})[–-](\d{2}:\d{2})\s*·\s*([^*]+)\*\*\s*\n+([\s\S]*)$/);
    if(m) out.push({ index: null, start: m[1], end: m[2], speaker: m[3].trim(), speakerId: m[3].trim(), text: m[4].trim(), source: '' });
  }
  return out;
}

function speakerChoices(record, segments){
  const self = record?.self_name || 'You';
  const names = new Set();
  (record?.participants || []).forEach(p => p.display_name && names.add(p.display_name));
  segments.forEach(s => { if(s.speakerId !== 'You' && s.speaker && s.speaker !== self && s.speakerId !== 'Participant') names.add(s.speaker); });
  return { self, others: [...names].filter(n => n !== self).sort((a, b) => a.localeCompare(b)) };
}

function transcriptAsText(segments){
  return segments.filter(isShownTurn)
    .map(s => s.engine === 'gap' ? `[${s.start}–${s.end}] ${gapText(s)}` : `[${s.start}–${s.end}] ${s.speaker}: ${s.text}`).join('\n\n');
}

const voiceStyle = name => (window.voiceColor ? ` style="--v:${window.voiceColor(name)}"` : '');   // v2/js/voices.js
const isShownTurn = s => s.engine === 'gap' || (s.text && s.text !== '!');
const gapText = s => `[not transcribed: ${s.reason || 'unknown reason'}]`;

// --- Live transcript (captions while recording) ---
// GLOSSARY "Live transcript". Read from GET /api/recording/live-transcript
// with a byte cursor (the 2 s detail poll calls renderCleanTranscript), and
// topped up by live-caption IPC from main for partials between polls.
let liveView = null;   // { id, cursor, lines: Map key -> line, loading }

const LIVE_ROWS = 300;   // lines kept on the page, about ten minutes of talk: thousands cost hundreds of MB
const liveAt = l => [l.start, l.track === 'mic' ? 0 : 1];   // in order of time, yours first
const isAfter = (a, b) => a[0] > b[0] || (a[0] === b[0] && a[1] > b[1]);

const liveKey = l => `${l.recording_id || l.chunkId}:${l.track}:${l.seg}`;

function liveViewFor(id){
  if(!liveView || liveView.id !== id) liveView = { id, cursor: 0, lines: new Map(), changed: new Set(), loading: null, limit: LIVE_ROWS };
  return liveView;
}

function setLiveLine(view, key, line){
  if(line) view.lines.set(key, line); else view.lines.delete(key);
  view.changed.add(key);
}

// Only the lines that changed are drawn, and only the latest are kept on the page
// (the rest on request): a caption costs the same however long the call is.
function drawLiveTranscript(view, label){
  const host = $('#notepadTranscript');
  if(!host || !liveView || liveView !== view) return;
  const head = `${esc(label)}${view.retry ? ` <button type="button" class="button secondary small" data-retry-processing="${esc(view.id)}">Retry</button>` : ''}`;
  if(!view.list || view.list.parentNode !== host){   // first time, or something else was shown here
    host.innerHTML = '';
    view.head = document.createElement('p');
    view.head.className = 'muted live-transcript-label';
    view.list = document.createElement('div');
    view.empty = document.createElement('p');
    view.empty.className = 'muted';
    view.empty.textContent = 'Captions appear here as people speak.';
    view.earlier = document.createElement('button');
    view.earlier.type = 'button';
    view.earlier.className = 'button secondary small btn sm';
    view.earlier.textContent = 'Show earlier lines';
    view.earlier.onclick = () => {
      const top = view.oldest;
      view.limit += LIVE_ROWS;
      view.list = null;
      drawLiveTranscript(view, label);
      view.rows.get(top)?.scrollIntoView();
    };
    host.append(view.head, view.earlier, view.list, view.empty);
    view.rows = new Map();
    view.cut = null;   // where the lines on the page begin, once some are left out
    const all = [...view.lines].sort(([, a], [, b]) => isAfter(liveAt(a), liveAt(b)) ? 1 : -1);
    const left = all.length - view.limit;
    if(left > 0) view.cut = liveAt(all[left - 1][1]);
    view.changed = new Set(all.slice(-view.limit).map(([key]) => key));
    view.headShown = null;
  }
  if(view.headShown !== head){ view.head.innerHTML = head; view.headShown = head; }
  for(const key of view.changed) drawLiveLine(view, key);
  view.changed.clear();
  while(view.rows.size > view.limit) dropOldest(view);
  view.oldest = view.list.firstElementChild?.liveKey;
  view.earlier.hidden = view.lines.size <= view.rows.size;
  view.empty.hidden = view.lines.size > 0;
}

function dropOldest(view){
  const row = view.list.firstElementChild;
  view.cut = row.liveAt;
  view.rows.delete(row.liveKey);
  row.remove();
  return row;
}

function liveRow(){
  const make = (tag, className, ...kids) => { const el = document.createElement(tag); el.className = className; el.append(...kids); return el; };
  const who = make('span', 'timeline-speaker'), time = make('span', 'timeline-time'), text = make('p', 'timeline-text');
  const row = make('div', '', make('div', 'timeline-turn-head', who, time), text);
  row.parts = { who, time, text };
  return row;
}

function drawLiveLine(view, key){
  const l = view.lines.get(key);
  let row = view.rows.get(key);
  if(!l){ row?.remove(); view.rows.delete(key); return; }
  const at = liveAt(l);
  if(!row){
    if(view.cut && !isAfter(at, view.cut)) return;
    if(view.rows.size >= view.limit && !isAfter(at, view.list.firstElementChild.liveAt)){ view.cut = at; return; }
    // A full page reuses its oldest row: new ones all call long are memory that is slow to come back.
    row = view.rows.size >= view.limit ? dropOldest(view) : liveRow();
    row.liveKey = key;
    view.rows.set(key, row);
  }
  const who = l.track === 'mic' ? 'You' : (l.speaker || 'Them');
  row.className = `timeline-turn live-turn${l.final ? '' : ' live-partial'}`;
  if(window.voiceColor) row.setAttribute('style', `--v:${window.voiceColor(who)}`);
  row.parts.who.textContent = who;
  row.parts.time.textContent = fmtDuration(l.start);
  row.parts.text.textContent = l.text;
  row.liveAt = at;   // new lines belong at the end, so look from there
  let next = null, prev = view.list.lastElementChild;
  while(prev && (prev === row || isAfter(prev.liveAt, at))){ if(prev !== row) next = prev; prev = prev.previousElementSibling; }
  if(row.parentNode !== view.list || row.nextElementSibling !== next) view.list.insertBefore(row, next);
}

async function renderLiveTranscript(record, label = 'Live captions · a draft until processing finishes', retry = false){
  ['#editTranscriptBtn', '#saveTranscriptBtn', '#cancelTranscriptBtn', '#transcriptEditHint'].forEach(sel => { if($(sel)) $(sel).hidden = true; });
  const view = liveViewFor(record.id);
  view.retry = retry;
  drawLiveTranscript(view, label);
  if(view.loading) return;
  view.loading = (async () => {
    try{
      for(let i = 0; i < 20; i++){
        const res = await api(`/api/recording/live-transcript?id=${encodeURIComponent(record.id)}&since=${view.cursor}`);
        res.lines.forEach(l => setLiveLine(view, liveKey(l), l));
        const done = res.cursor === view.cursor;
        view.cursor = res.cursor;
        if(done || !res.lines.length) break;
      }
    }catch{ /* captions are best effort */ }
    view.loading = null;
    drawLiveTranscript(view, label);
  })();
}

function liveLabel(tv){
  return tv.label === 'Live captions' ? 'Live captions · a draft until processing finishes'
    : `${tv.label} · from the live captions${tv.retry ? '; processing did not finish' : ''}`;
}

window.electronAPI?.onLiveCaption?.(c => {
  if(!liveView || !c || (c.recordingId !== liveView.id && c.chunkId !== liveView.id)) return;
  if(c.dropped) setLiveLine(liveView, liveKey(c), null);   // a mic echo of the other side
  else setLiveLine(liveView, liveKey(c), { recording_id: c.chunkId, track: c.track, seg: c.seg, speaker: c.speaker,
    start: c.start, end: c.end, text: c.text, final: c.final });
  const shown = selectedRecording();
  if(shown?.id === liveView.id && shown.transcript_view?.source === 'live') drawLiveTranscript(liveView, liveLabel(shown.transcript_view));
});

function renderCleanTranscript(record){
  // The final, processed transcript — one row per turn with speaker and time
  // range. Meeting Timeline stays the raw live-event log.
  const host = $('#notepadTranscript');
  if(!host) return;
  // Which transcript to show is the server's call (transcript_view): captions
  // while recording, the full transcript once ready, else the Live transcript
  // as "Draft transcript" (with Retry when processing failed). No toggle.
  const tv = record?.transcript_view;
  if(tv?.source === 'live') return renderLiveTranscript(record, liveLabel(tv), Boolean(tv.retry));
  if(transcriptEditingFor !== record?.id){ transcriptEditing = false; transcriptEditingFor = record?.id; }
  const segments = transcriptSegments(record);
  const editable = segments.length > 0 && segments[0].index !== null;
  const editBtn = $('#editTranscriptBtn'), saveBtn = $('#saveTranscriptBtn'), cancelBtn = $('#cancelTranscriptBtn');
  if(editBtn) editBtn.hidden = !editable || transcriptEditing;
  if(saveBtn) saveBtn.hidden = !transcriptEditing;
  if(cancelBtn) cancelBtn.hidden = !transcriptEditing;
  if($('#transcriptEditHint')) $('#transcriptEditHint').hidden = !transcriptEditing;

  if(!segments.length){
    host.innerHTML = `<p class="muted">${PENDING_STAGES.has(record?.analysis_stage)
      ? 'Clean transcript will be formatted here once the recording stops.'
      : 'No transcript available for this recording.'}</p>`;
    return;
  }

  if(!transcriptEditing){
    host.innerHTML = segments.filter(isShownTurn).map(s => s.engine === 'gap' ? `
      <div class="timeline-turn transcript-gap"><div class="timeline-turn-head">
        <span class="timeline-speaker"></span>
        <span class="timeline-time">${esc(s.start)}–${esc(s.end)}</span></div>
        <p class="timeline-text">${esc(gapText(s))}</p></div>` : `
      <div class="timeline-turn" data-start="${esc(s.start)}"${voiceStyle(s.speaker)}><div class="timeline-turn-head">
        <span class="timeline-speaker">${esc(s.speaker)}${s.source === 'manual' ? '<span class="speaker-source">edited</span>' : ''}${s.engine === 'local' ? '<span class="engine-note">transcribed on this Mac</span>' : ''}</span>
        <span class="timeline-time">${esc(s.start)}–${esc(s.end)}</span></div>
        <p class="timeline-text">${esc(s.text)}</p></div>`).join('');
  } else {
    const { self, others } = speakerChoices(record, segments);
    const option = (value, label, current) => `<option value="${esc(value)}" ${value === current ? 'selected' : ''}>${esc(label)}</option>`;
    host.innerHTML = segments.map(s => {
      const current = s.speakerId === 'You' ? 'self:' : `p:${s.speaker}`;
      const opts = option('self:', `${self} (me)`, current)
        + [...new Set([...others, ...(s.speakerId === 'You' ? [] : [s.speaker])])].map(n => option(`p:${n}`, n, current)).join('')
        + option('new:', 'Someone else…', '');
      return `<div class="timeline-turn editing" data-turn-index="${s.index}" data-original-speaker="${esc(current)}">
        <div class="timeline-turn-head">
          <span><select class="turn-speaker-select" aria-label="Speaker">${opts}</select>
          <label class="turn-rename-all"><input type="checkbox" class="turn-apply-all"> all “${esc(s.speaker)}” turns</label></span>
          <span class="timeline-time">${esc(s.start)}–${esc(s.end)}</span></div>
        <textarea class="turn-text-input" aria-label="Transcript text">${esc(s.text)}</textarea></div>`;
    }).join('');
    host.querySelectorAll('.turn-speaker-select').forEach(select => select.addEventListener('change', () => {
      if(select.value !== 'new:') return;
      const name = (prompt('Who is speaking?') || '').trim();
      if(!name){ select.value = select.closest('.timeline-turn').dataset.originalSpeaker; return; }
      const opt = document.createElement('option');
      opt.value = `p:${name}`; opt.textContent = name; opt.selected = true;
      select.insertBefore(opt, select.lastElementChild);
    }));
  }

  const copyBtn = $('#copyTranscriptBtn');
  if(copyBtn) copyBtn.onclick = () => {
    copyText(transcriptAsText(segments));
    toast('Transcript copied with speakers and timestamps.');
    if(record?.id) track('notes_exported', { recording_id: record.id, kind: 'copy' });
  };
  if(editBtn) editBtn.onclick = () => { transcriptEditing = true; renderCleanTranscript(record); };
  if(cancelBtn) cancelBtn.onclick = () => { transcriptEditing = false; renderCleanTranscript(record); };
  if(saveBtn) saveBtn.onclick = () => saveTranscriptEdits(record, segments);
}

async function saveTranscriptEdits(record, segments){
  const edits = [];
  $$('#notepadTranscript .timeline-turn.editing').forEach(row => {
    const index = Number(row.dataset.turnIndex);
    const seg = segments.find(s => s.index === index);
    const choice = row.querySelector('.turn-speaker-select').value;
    const text = row.querySelector('.turn-text-input').value.trim();
    if(choice !== row.dataset.originalSpeaker && choice !== 'new:'){
      const role = choice === 'self:' ? 'self' : 'participant';
      const speaker = choice.startsWith('p:') ? choice.slice(2) : '';
      edits.push(row.querySelector('.turn-apply-all').checked
        ? { rename_from: seg.speakerId || seg.speaker, speaker, role }
        : { index, speaker, role });
    }
    if(seg && text !== seg.text) edits.push({ index, text });
  });
  if(!edits.length){ transcriptEditing = false; renderCleanTranscript(record); return; }
  try{
    await api('/api/recording/transcript/edit', { method: 'POST', body: JSON.stringify({ id: record.id, edits }) });
    transcriptEditing = false;
    track('transcript_corrected', { recording_id: record.id, corrections: edits.length });
    toast(`Saved ${edits.length} correction${edits.length === 1 ? '' : 's'}. Re-summarize to refresh the notes.`);
    await loadSelectedRecording(record.id);
  }catch(err){ toast(err.message, true); }
}
