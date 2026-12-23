'use strict';
// The voice ribbon and speaker colors (v2/js/voices.js). Made-up data only.
const test = require('node:test');
const assert = require('node:assert/strict');
const { loadPage, text } = require('./v2-dom');

const seg = (who, start, end, extra = {}) => ({ speaker_id: who, speaker_name: who, start, end, text: 'words', ...extra });
const record = (segments, extra = {}) => ({ id: 'r1', title: 'Sync', analysis_stage: 'ready', self_name: 'Priya', duration_seconds: 100, transcript_segments: segments, ...extra });
async function open(rec) {
  const p = loadPage('v2/index.html', { settings: { tour_seen: true }, replies: { '/api/dashboard': { recordings: [] }, '/api/recording': rec } });
  await p.flush();
  await p.run('go("meeting", { id: "r1" })');
  await p.flush();
  return p;
}

test('each speaker gets a lane with their share, most talkative first, and the same color in the transcript', async () => {
  const p = await open(record([seg('You', '00:00', '00:20'), seg('Asha Rao', '00:20', '01:20'), seg('You', '01:20', '01:40')]));
  assert.deepEqual(p.$$('.lane-n').map(text), ['Asha Rao', 'Priya']);
  assert.deepEqual(p.$$('.lane-p').map(text), ['60%', '40%']);
  assert.equal(p.$$('.lane')[1].querySelectorAll('i').length, 2);
  assert.match(p.$('.lane-t').getAttribute('aria-label'), /Asha Rao: 60% of the talking, 1 turn$/);
  assert.match(p.$$('.lane')[1].getAttribute('style'), /--v0/, 'you are always the first color');
  await p.click('[data-tab="transcript"]');
  assert.equal(p.$$('.timeline-turn')[1].getAttribute('style'), p.$$('.lane')[0].getAttribute('style'));
  assert.deepEqual(p.$$('#props .tag').map(text).map((t) => t.replace(/^\S+ /, '')), ['Asha Rao', 'Priya']);
});

test('placeholder names are not listed as people', async () => {
  const p = await open(record([seg('Speaker 1', '00:00', '00:20'), seg('speaker_2', '00:20', '00:30'), seg('Speaker B', '00:30', '00:40')]));
  assert.equal(p.$$('#props .tag').length, 0);
  assert.equal(p.$$('.lane').length, 3);
});

test('no ribbon for one voice, gaps are not speech, and odd times or names cannot break the page', async () => {
  let p = await open(record([seg('You', '00:00', '00:20')]));
  assert.equal(p.$('.ribbon'), null);
  p = await open(record([seg('You', '', ''), seg('<img src=x>', '00:05', '00:03'), seg('', '00:10', '00:20', { engine: 'gap', reason: 'x' })], { duration_seconds: 0 }));
  assert.equal(p.$$('.lane').length, 2);
  assert.equal(p.$('.ribbon img'), null);
  p = await open(record([]));
  assert.equal(p.$('.ribbon'), null);
});

test('a time in the ribbon opens the transcript at that turn', async () => {
  const p = await open(record([seg('You', '00:00', '00:20'), seg('Asha Rao', '00:20', '01:20'), seg('You', '61:20', '61:40')], { duration_seconds: 3700 }));
  p.run('showMoment(45)');
  assert.equal(p.$('.found').dataset.start, '00:20');
  p.run('showMoment(3690)');
  assert.ok(p.$$('.timeline-turn')[2].classList.contains('found'), 'minutes above 60 are read as minutes');
});

test('every speaker can be shown, and a name goes to their first words', async () => {
  const p = await open(record(Array.from({ length: 9 }, (_, i) => seg(`Guest ${i}`, `00:${10 + i}`, `00:${11 + i}`))));
  const shown = () => p.$$('.ribbon .lane').filter((l) => !l.hidden).length;
  assert.equal(shown(), 6);
  await p.click('[data-more-voices]');
  assert.equal(shown(), 9);
  assert.equal(p.$('[data-more-voices]'), null);
  await p.click(p.$$('[data-voice-from]')[8]);
  assert.equal(p.$('.found').dataset.start, '00:18');
});
