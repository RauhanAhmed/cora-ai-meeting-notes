const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createSnipper } = require('../../src/recording/snips');

function rig(t, { picture = true, text = 'Budget 40k', failPosts = 0, ocr = true } = {}) {
  const inbox = fs.mkdtempSync(path.join(os.tmpdir(), 'cora-snips-'));
  t.after(() => fs.rmSync(inbox, { recursive: true, force: true }));
  const reader = path.join(inbox, 'reader');
  if (ocr) fs.writeFileSync(reader, '');
  const seen = { posts: [], taken: [] };
  const execFile = (cmd, args, ...rest) => {
    const done = rest.at(-1);
    if (cmd === reader) return done(null, `${text}\n`);
    if (picture) fs.writeFileSync(args.at(-1), 'png');
    return done(null, '');
  };
  const post = async (body) => { seen.posts.push(body); if (seen.posts.length <= failPosts) throw new Error('busy'); };
  const take = createSnipper({ fs, execFile, inbox, ocr: reader, post, taken: (...a) => seen.taken.push(a), later: (fn) => setImmediate(fn) });
  return { take, seen, inbox };
}
const settle = () => new Promise((r) => setTimeout(r, 20));

test('a snip goes to the meeting with its moment, picture and text', async (t) => {
  const { take, seen, inbox } = rig(t);
  assert.equal(await take('meeting_1', 75.5), 'saved');
  await settle();
  const [post] = seen.posts;
  assert.deepEqual({ ...post, image_path: '' }, { id: 'meeting_1', type: 'screenshot', at_seconds: 75.5, image_path: '', text: 'Budget 40k' });
  const files = fs.readdirSync(path.join(inbox, 'meeting_1_screenshots')).sort();
  assert.deepEqual(files, [post.image_path, post.image_path.replace('.png', '.txt')]);
});

test('Escape leaves nothing behind, and nothing is claimed', async (t) => {
  const { take, seen, inbox } = rig(t, { picture: false });
  assert.equal(await take('meeting_1', 1), 'cancelled');
  assert.equal(await take(null, 1), 'cancelled');
  assert.deepEqual(seen, { posts: [], taken: [] });
  assert.equal(fs.existsSync(path.join(inbox, 'meeting_1_screenshots')), false);
});

test('a snip without a text reader is still kept, and a busy service is asked again', async (t) => {
  const { take, seen } = rig(t, { ocr: false, failPosts: 2 });
  assert.equal(await take('meeting_1', 1), 'saved');
  await settle();
  assert.equal(seen.posts.length, 3);
  assert.equal(seen.posts[2].text, null);
});
