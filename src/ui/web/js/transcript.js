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

const liveKey = l => `${l.recording_id || l.chunkId}:${l.track}:${l.seg}`;

function liveViewFor(id){
  if(!liveView || liveView.id !== id) liveView = { id, cursor: 0, lines: new Map(), loading: null };
  return liveView;
}

function drawLiveTranscript(view, label){
  const host = $('#notepadTranscript');
  if(!host || !liveView || liveView !== view) return;
  const lines = [...view.lines.values()].sort((a, b) => (a.start - b.start) || (a.track === 'mic' ? -1 : 1));
  const rows = lines.map(l => `
      <div class="timeline-turn live-turn${l.final ? '' : ' live-partial'}"${voiceStyle(l.track === 'mic' ? 'You' : (l.speaker || 'Them'))}><div class="timeline-turn-head">
        <span class="timeline-speaker">${esc(l.track === 'mic' ? 'You' : (l.speaker || 'Them'))}</span>
        <span class="timeline-time">${fmtDuration(l.start)}</span></div>
        <p class="timeline-text">${esc(l.text)}</p></div>`).join('');
  const retryBtn = view.retry ? ` <button type="button" class="button secondary small" data-retry-processing="${esc(view.id)}">Retry</button>` : '';
  host.innerHTML = `<p class="muted live-transcript-label">${esc(label)}${retryBtn}</p>${rows || '<p class="muted">Captions appear here as people speak.</p>'}`;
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
        res.lines.forEach(l => view.lines.set(liveKey(l), l));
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
  if(c.dropped) liveView.lines.delete(liveKey(c));   // a mic echo of the other side
  else liveView.lines.set(liveKey(c), { recording_id: c.chunkId, track: c.track, seg: c.seg, speaker: c.speaker,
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
