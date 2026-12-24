// Recordings that were stopped, or cut off, but never processed: Cora quit (or the Mac went down) while
// one was being recorded, paused or waiting. Their sound is in the inbox under the live id, and nothing
// else would pick them up: they would say "Processing…" for good.
const PENDING = new Set(['recording', 'paused', 'processing']);

/** Live ids to hand to the Processing queue, oldest first, so a paused Recording's parts follow their first. */
function leftRecordings(recordings, hasAudio) {
  return recordings
    .filter((r) => PENDING.has(r.analysis_stage) && /^meeting_/.test(r.id) && hasAudio(r.id))
    .map((r) => r.id)
    .sort();
}

module.exports = { leftRecordings };
