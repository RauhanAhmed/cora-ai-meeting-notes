// The transcript page while recording (src/ui/web/js/transcript.js): a caption
// costs the same after three hours as after three minutes.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

let writes = 0;
class El {
  constructor() { this.kids = []; this.parentNode = null; this.html = ''; this.hidden = false; }
  set innerHTML(v) { writes += 1; this.html = v; this.kids.forEach((k) => { k.parentNode = null; }); this.kids = []; }
  get innerHTML() { return this.html; }
  set textContent(v) { if (this.className === 'timeline-text') writes += 1; this.text = v; }
  get textContent() { return this.text; }
  append(...els) { els.forEach((e) => this.insertBefore(e, null)); }
  insertBefore(el, next) {
    el.remove();
    const at = next ? this.kids.indexOf(next) : this.kids.length;
    this.kids.splice(at, 0, el);
    el.parentNode = this;
  }
  remove() { if (this.parentNode) this.parentNode.kids.splice(this.parentNode.kids.indexOf(this), 1); this.parentNode = null; }
  get firstElementChild() { return this.kids[0] || null; }
  scrollIntoView() { this.scrolled = true; }
  get lastElementChild() { return this.kids[this.kids.length - 1] || null; }
  get previousElementSibling() { const k = this.parentNode.kids; return k[k.lastIndexOf(this) - 1] || null; }
  get nextElementSibling() { const k = this.parentNode.kids; return k[k.lastIndexOf(this) + 1] || null; }
}

function page() {
  const host = new El();
  let caption;
  const record = { id: 'call', transcript_view: { source: 'live', label: 'Live captions' } };
  const context = vm.createContext({
    Map, Set, Promise, console, encodeURIComponent,
    $: (s) => (s === '#notepadTranscript' ? host : null), $$: () => [],
    esc: String, fmtDuration: String, PENDING_STAGES: new Set(['recording']),
    selectedRecording: () => record, api: async () => ({ lines: [], cursor: 0 }),
    document: { createElement: () => new El(), addEventListener() {} },
    window: { electronAPI: { onLiveCaption: (fn) => { caption = fn; } } },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../../src/ui/web/js/transcript.js'), 'utf8'), context);
  vm.runInContext('renderCleanTranscript(selectedRecording())', context);
  const say = (seg, start, text, extra = {}) => caption({ recordingId: 'call', chunkId: 'call', track: 'sys', speaker: 'Asha', seg, start, end: start + 1, text, final: true, ...extra });
  const shown = () => host.kids[2].kids.map((r) => r.parts.text.textContent);
  return { host, say, shown, redraw: () => vm.runInContext('renderCleanTranscript(selectedRecording())', context) };
}

test('each caption draws one line, however long the call is', () => {
  const p = page();
  for (let i = 0; i < 5000; i++) p.say(i, i, `line ${i}`);
  writes = 0;
  p.say(5000, 5000, 'half', { final: false });
  p.say(5000, 5000, 'half a line');
  assert.equal(writes, 2);
  p.redraw();
  assert.equal(writes, 2, 'nothing new, nothing drawn');
  assert.equal(p.shown().length, 300, 'the latest lines only, or memory grows all call long');
  assert.equal(p.shown().at(-1), 'half a line');
  p.say(5001, 5001, '<b>as typed</b>', { speaker: 'New' });
  const last = p.host.kids[2].kids.at(-1);
  assert.deepEqual([last.parts.who.textContent, last.parts.text.textContent, last.liveKey], ['New', '<b>as typed</b>', 'call:sys:5001'], 'a reused row keeps nothing of the old line');
});

test('earlier lines come back on request, and late changes to them do not', () => {
  const p = page();
  for (let i = 0; i < 1000; i++) p.say(i, i, `line ${i}`);
  const [, earlier, list] = p.host.kids;
  assert.equal(earlier.hidden, false);
  assert.equal(p.shown()[0], 'line 700');
  p.say(10, 10, 'line 10, corrected');
  assert.equal(p.shown()[0], 'line 700');
  const top = list.kids[0].liveKey;
  earlier.onclick();
  assert.deepEqual([p.shown().length, p.shown()[0], p.shown().at(-1)], [600, 'line 400', 'line 999']);
  assert.equal(p.host.kids[2].kids.find((r) => r.scrolled).liveKey, top, 'you stay where you were reading');
  p.host.kids[1].onclick();
  p.host.kids[1].onclick();
  assert.deepEqual([p.shown().length, p.shown()[10], p.host.kids[1].hidden], [1000, 'line 10, corrected', true]);
});

test('a late line from before the page begins pushes nothing off it', () => {
  const p = page();
  for (let i = 0; i < 300; i++) p.say(i, i + 10, `line ${i}`);
  p.say(900, 2, 'late');
  assert.deepEqual([p.shown().length, p.shown()[0], p.host.kids[1].hidden], [300, 'line 0', false]);
  p.host.kids[1].onclick();
  assert.deepEqual([p.shown()[0], p.shown()[1]], ['late', 'line 0']);
});

test('lines stay in order of time, yours first, and an echo is taken back', () => {
  const p = page();
  p.say(0, 1, 'first');
  p.say(2, 9, 'last');
  p.say(1, 5, 'middle');
  p.say(0, 5, 'mine', { track: 'mic' });
  assert.deepEqual(p.shown(), ['first', 'mine', 'middle', 'last']);
  p.say(0, 5, '', { track: 'mic', dropped: true });
  p.say(0, 6, 'first, later');
  assert.deepEqual(p.shown(), ['middle', 'first, later', 'last']);
  p.host.innerHTML = '';
  p.redraw();
  assert.deepEqual(p.shown(), ['middle', 'first, later', 'last'], 'drawn whole again after something else was shown');
});
