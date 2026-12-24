// Shared by both shells (index.html and v2/index.html): escaping,
// formatting and the local API client. No DOM assumptions beyond fetch and
// the clipboard. Classic script sharing global scope (load it first).

// In the app the window has no title bar of its own (main.js createWindow).
if(typeof window !== 'undefined' && window.electronAPI) document.documentElement?.classList?.add('desk');

// Fields a person typed into and that are still on the page. main.js asks before it
// lets a long-hidden window go (the notepad saves itself, and a search is no loss).
const typedInto = new Set();
if(typeof window !== 'undefined') window.addEventListener?.('input', event => { if(event.target?.type !== 'search' && event.target?.id !== 'notepadText') typedInto.add(event.target); });
const hasUnsavedTyping = () => [...typedInto].some(field => field.isConnected && field.offsetParent !== null && (field.value ?? field.textContent));

// Enter that only picks a word in an input method (Hindi, Japanese, Chinese…). Safari's engine reports it as 229.
const composing = event => event.isComposing || event.keyCode === 229;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtDate = value => value ? new Date(value).toLocaleString([], {dateStyle:'medium', timeStyle:'short'}) : 'Unknown date';
const fmtDuration = seconds => { const s = Math.round(seconds || 0), two = n => String(n).padStart(2, '0'); return s < 3600 ? `${Math.floor(s / 60)}:${two(s % 60)}` : `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`; };
const fmtBytes = value => { let n = Number(value || 0), u = 0; const units=['B','KB','MB','GB','TB']; while(n >= 1000 && u < units.length-1){n/=1000;u++} return `${n.toFixed(u > 1 ? 1 : 0)} ${units[u]}`; };

// The public GitHub repo: feature requests, bug reports, stars. Opened in the
// browser with target=_blank; the URLs never carry anything about the user.
const CORA_REPO_URL = 'https://github.com/mkdsrt10/cora-ai-meeting-notes';
const GITHUB_LINKS = {
  feature: `${CORA_REPO_URL}/issues/new?template=feature_request.yml`,
  bug: `${CORA_REPO_URL}/issues/new?template=bug_report.yml`,
  ideas: `${CORA_REPO_URL}/issues?q=is%3Aissue+is%3Aopen+label%3Aenhancement+sort%3Areactions-%2B1-desc`,
  star: CORA_REPO_URL,
};

async function api(path, options={}) {
  const response = await fetch(path, {headers:{'Content-Type':'application/json'}, ...options})
    .catch(() => { throw new Error('Cora’s background service is not answering. Wait a moment and try again; if it goes on, quit Cora and open it again.'); });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body;
}
async function copyText(value){
  if(navigator.clipboard?.writeText) return navigator.clipboard.writeText(value);
  const node=document.createElement('textarea'); node.value=value; document.body.appendChild(node); node.select(); document.execCommand('copy'); node.remove();
}
