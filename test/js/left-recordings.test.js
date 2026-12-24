const test = require('node:test');
const assert = require('node:assert/strict');
const { leftRecordings } = require('../../src/main/left-recordings');

test('recordings cut off by a quit are taken up again, oldest first; others are left alone', () => {
  const r = (id, analysis_stage) => ({ id, analysis_stage });
  const rows = [r('meeting_3', 'processing'), r('meeting_1', 'paused'), r('meeting_2', 'recording'), r('meeting_4', 'failed'),
    r('meeting_5', 'processing'), r('2026-12-24_a_meeting_6', 'processing'), r('meeting_7', 'ready')];
  assert.deepEqual(leftRecordings(rows, (id) => id !== 'meeting_5'), ['meeting_1', 'meeting_2', 'meeting_3']);
});
