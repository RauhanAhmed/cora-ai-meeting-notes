// The call apps by the bundle id that macOS reports as using the microphone (mic-watch, MIC_APPS).
// Browsers are not here: which of their pages is the call takes a look at the tabs.
// waitMs: how long it must go on, where the app also takes voice messages.
// checked: Cora can also look into the app, to tell a muted call from one that is over.
const CALL_APPS = [
  { id: /^com\.tinyspeck\.slackmacgap(\.|$)/i, label: 'Slack Huddle', checked: true },
  { id: /^us\.zoom\./i, label: 'Zoom', checked: true },
  { id: /^com\.microsoft\.teams2?(\.|$)/i, label: 'Microsoft Teams' },
  { id: /^(com\.webex\.|com\.cisco\.webex|Cisco-Systems\.Spark)/i, label: 'Webex' },
  { id: /^net\.whatsapp\./i, label: 'WhatsApp', waitMs: 15000 },
  { id: /^(com\.apple\.FaceTime|com\.apple\.avconferenced)$/i, label: 'FaceTime' },
  { id: /^com\.hnc\.Discord/i, label: 'Discord' },
];

/** ['com.tinyspeck.slackmacgap.helper'] -> the Call, or null. */
function callUsingMic(ids) {
  const app = CALL_APPS.find((a) => ids.some((id) => a.id.test(id)));
  return app ? { label: app.label, source: 'mic', confirmed: true, checked: Boolean(app.checked), waitMs: app.waitMs || 0 } : null;
}

/** Is the call app of this label among the ids? */
const isAmong = (label, ids) => CALL_APPS.some((a) => a.label === label && ids.some((id) => a.id.test(id)));

module.exports = { callUsingMic, isAmong };
