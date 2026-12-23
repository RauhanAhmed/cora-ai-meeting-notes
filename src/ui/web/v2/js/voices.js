// Who spoke, at a glance: one color per speaker in a meeting, used by the
// transcript names and the voice ribbon (each speaker's turns over the call).
// Clicking the ribbon opens the transcript at that moment; a name, at their first words.
// Classic script sharing global scope with the other v2 files.

const VOICES = 8;          // --v0 … --v7 in shell.css; you are always --v0
const RIBBON_ROWS = 6;
let voiceOf = new Map();   // speaker name -> index, for the open meeting

const clockSeconds = value => String(value || '').split(':').reduce((sum, part) => sum * 60 + (Number(part) || 0), 0);

function assignVoices(record){
  voiceOf = new Map([[record?.self_name || 'You', 0], ['You', 0]]);
  let next = 1;
  for(const s of transcriptSegments(record)) if(s.speaker && !voiceOf.has(s.speaker)){ voiceOf.set(s.speaker, next); next = next % (VOICES - 1) + 1; }
}
function voiceColor(name){
  if(voiceOf.has(name)) return `var(--v${voiceOf.get(name)})`;
  let h = 0; for(const c of String(name || '')) h = (h * 31 + c.charCodeAt(0)) % 9973;
  return `var(--v${h % (VOICES - 1) + 1})`;
}

// Turns -> [{ name, seconds, turns, spans: [[from, to]] }], most talkative first.
function voiceLanes(record){
  const lanes = new Map();
  for(const s of transcriptSegments(record)){
    if(!isShownTurn(s) || s.engine === 'gap' || !s.speaker) continue;
    const from = clockSeconds(s.start), to = Math.max(from + 1, clockSeconds(s.end));
    if(!lanes.has(s.speaker)) lanes.set(s.speaker, { name: s.speaker, seconds: 0, turns: 0, spans: [] });
    const lane = lanes.get(s.speaker), last = lane.spans[lane.spans.length - 1];
    lane.seconds += to - from; lane.turns += 1;
    if(last && from - last[1] <= 1) last[1] = Math.max(last[1], to); else lane.spans.push([from, to]);
  }
  return [...lanes.values()].sort((a, b) => b.seconds - a.seconds);
}

function voiceRibbon(record){
  const lanes = voiceLanes(record);
  if(lanes.length < 2) return '';
  const end = Math.max(record.duration_seconds || 0, ...lanes.flatMap(l => l.spans.map(s => s[1])));
  const total = lanes.reduce((sum, l) => sum + l.seconds, 0) || 1;
  const pct = n => `${(100 * n).toFixed(2)}%`;
  const rest = lanes.length - RIBBON_ROWS;
  return `<section class="ribbon" aria-label="Who spoke when">${lanes.map((l, i) => {
    const share = Math.round(100 * l.seconds / total);
    return `<div class="lane" style="--v:${voiceColor(l.name)}"${i >= RIBBON_ROWS ? ' hidden' : ''}><button type="button" class="lane-n" data-voice-from="${l.spans[0][0]}" title="${esc(l.name)}: go to their first words">${esc(l.name)}</button>
      <div class="lane-t" data-ribbon="${end}" role="img" aria-label="${esc(l.name)}: ${share}% of the talking, ${plural(l.turns, 'turn')}">${l.spans.map(([a, b]) => `<i style="left:${pct(a / end)};width:${pct((b - a) / end)}"></i>`).join('')}</div>
      <span class="lane-p" aria-hidden="true">${share}%</span></div>`;
  }).join('')}${rest > 0 ? `<button type="button" class="lane-more linkish" data-more-voices>Show ${plural(rest, 'more speaker')}</button>` : ''}</section>`;
}

// Open the transcript at the turn being spoken at `seconds`.
function showMoment(seconds){
  mt.tab = 'transcript';
  drawTabs(); drawTab();
  const turns = $$('#notepadTranscript [data-start]');
  const at = turns.filter(t => clockSeconds(t.dataset.start) <= seconds).pop() || turns[0];
  if(!at) return;
  at.scrollIntoView?.({ block: 'center' });
  at.classList.add('found');
  setTimeout(() => at.classList.remove('found'), 1600);
}
addEventListener('click', event => {
  const name = event.target.closest('[data-voice-from]');
  if(name){ showMoment(Number(name.dataset.voiceFrom)); return; }
  const more = event.target.closest('[data-more-voices]');
  if(more){ $$('.ribbon .lane').forEach(l => { l.hidden = false; }); more.remove(); return; }
  const lane = event.target.closest('[data-ribbon]');
  if(!lane || !lane.getBoundingClientRect) return;
  const box = lane.getBoundingClientRect();
  showMoment(Number(lane.dataset.ribbon) * Math.min(1, Math.max(0, (event.clientX - box.left) / (box.width || 1))));
});
