// One Snip during a Recording: the user picks a part of the screen, macOS reads its text on this Mac,
// and both go to the meeting (python/snips.py). Everything it touches is passed in, so the tests
// never capture a screen.
const path = require('path');

const RETRY_MS = 3000;

function createSnipper({ fs, execFile, inbox, ocr, post, taken, later = setTimeout, now = () => new Date() }) {
  // atSeconds: where the Recording was when the user reached for it, not when they finished choosing.
  // Resolves to 'saved' or 'cancelled' (Escape, or macOS refused the picture).
  return function takeSnip(recId, atSeconds) {
    if (!recId) return Promise.resolve('cancelled');
    const dir = path.join(inbox, `${recId}_screenshots`);
    const image = path.join(dir, `slide_${now().toISOString().replace(/[:.]/g, '-')}.png`);
    try { fs.mkdirSync(dir, { recursive: true }); } catch (err) { return Promise.reject(err); }

    const keep = (text) => {
      let files = [];
      try { files = fs.readdirSync(dir); } catch { /* counted as none */ }
      taken(recId, files, text);
      try {
        if (text) fs.writeFileSync(image.replace(/png$/, 'txt'), text, 'utf-8');
      } catch (err) { console.error('Snip text not written beside its picture:', err.code); }
      const body = { id: recId, type: 'screenshot', at_seconds: atSeconds, image_path: path.basename(image), text: text || null };
      const send = (left) => post(body).catch((err) => {
        if (left) later(() => send(left - 1), RETRY_MS);
        else console.error('Failed to add snip:', err.message);
      });
      send(3);
    };

    return new Promise((resolve) => {
      execFile('/usr/sbin/screencapture', ['-i', '-C', image], (err) => {
        if (err || !fs.existsSync(image)) {
          try { fs.rmdirSync(dir); } catch { /* holds other Snips */ }
          resolve('cancelled');
          return;
        }
        resolve('saved');
        if (!fs.existsSync(ocr)) keep('');
        else execFile(ocr, [image], { timeout: 30000 }, (failed, out) => keep(!failed && out ? out.trim() : ''));
      });
    });
  };
}

module.exports = { createSnipper };
