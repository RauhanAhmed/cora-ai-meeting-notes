# Changelog

## Unreleased

- **Snips are part of the notes.** Parts of the screen you capture during a call now show in the meeting's Notes with their time, go into exports and MCP, and their text is given to the summary at the moment you took it. Before, the summary never saw them. A snip taken just before Stop, or while paused, is kept. You can delete one. Pictures never leave your Mac.
- **Continue recording** is a button on every finished meeting: what you record next is added to its transcript and notes. If the added part cannot be processed, the meeting says so and offers another try.
- **Delete a meeting** from its menu: files go to the Trash, the recorder's original audio with them, and Cora removes everything it stored about it. The text is overwritten in the database files too, not only unlisted.
- Click a time in the transcript to hear it.
- Hindi lines are labelled Hindi for Claude and other MCP clients; every line used to say English.
- **The meeting list loads in half the time**, and Cora's window opens sooner. The list is asked for every few seconds while a call is processed, so this saves battery too.
- A part you were adding to a meeting when Cora quit is picked up at the next start.
- **A damaged database no longer stops Cora.** It keeps a copy a day on this Mac and puts it back; the damaged file is set aside, never deleted.
- When a hosted speech service is down, Cora moves the rest of the call to this Mac at once instead of asking again for every part.
- A recording nobody could transcribe says so; before, a notes model was asked to summarise nothing. A full disk gets a clear message.
- **While no AI provider is connected, Cora chooses this Mac for both transcripts and notes,** in setup, in Settings and when you process a meeting again.
- Deleting a folder really unfiles its meetings, and Home no longer stays filtered to it. Retry is not offered for a recording with no sound.
- **The call's sound comes back by itself.** When macOS ends it mid-call (sleep, a screen unplugged), Cora starts it again and says so; before, the rest of the call held only your side.
- **No microphone, or no permission for one side, no longer means no recording.** Cora records the side it can hear, says what is missing and how to allow it, and lets a microphone plugged in later join.
- Speaker names stay in step after the Mac slept during a call.
- **From one call straight into another in a different app:** the first recording ends and the second call is offered, also when you dismissed the first.
- A recording that cannot start says why, and never waits for a busy service.
- **Speaker names:** a quiet you on loudspeakers is you, short replies get their own line, someone who shares your first name is not you, a first name on a tile becomes the full name from the roster, and names you hid or renamed stay so when a meeting is processed again. An imported file no longer says every line is you.
- **Your transcript corrections are kept when a meeting is processed again,** and you are told about any that no longer fit.
- **Meeting text, audio and keys never follow a redirect** from an AI provider's address to another one, so lockdown holds.
- Notes the AI provider cut short are asked for again with more room, and say so if they are still short.
- Setup opens System Settings when the microphone was denied, and says "Not granted yet" instead of a code word. Deleting an action item asks first. A long title is shortened, not replaced. Hindi titles no longer make an export name too long for macOS.
- **Long calls are ready sooner.** Matching lines to people looked your name up again for every line and every speaker mark: over a minute of work for a 35-minute call, now under a second.
- **Fewer lines with the wrong name.** A short word the speech model times late goes to whoever was just heard, never to a second copy of you under your full name. Your own voice coming back through someone's loudspeaker stays yours. A call's first line starts when it was said, not at 00:00.
- **Better notes with no AI provider.** Quick notes now open with what was decided, what was turned down, who does what by when, and what is still open. They catch Hindi and Hindi-English promises ("likh dungi", "भेजूंगा"), days said in Hindi, and speech written down without full stops. Still picked from what was said, with no download and nothing leaving the Mac.
- **Who said what, from the call app's own tiles.** Cora now reads the speaking mark on each participant's tile in Slack huddles, Google Meet, Microsoft Teams and Zoom, in the desktop apps and in the browser (Safari included). Teams meeting windows used to be skipped.
- Slack and other Electron or Chromium apps now expose their tiles from the first call: Cora asked for them so often that they never switched on.
- If Cora ever crashes, recording stops and its background service ends with it. Before, the recorder could go on with no app on screen, and the leftover service kept Cora from starting again.
- **Names keep up on a busy Mac.** During a call Cora reads only the app the call is in, reads just the part of the window that shows the people when reading all of it is slow, and gives the call app time in between.
- **Long calls stay light.** A caption now draws one line instead of every line since the call began, and the meeting page rebuilds only what changed.
- **What others said stays in step with you.** When a busy Mac dropped a moment of the call's sound, or macOS sent none, everything after it moved earlier: by the end of a 35-minute call, almost 8 minutes. Lines then went to whoever was speaking at the wrong time. Missing sound is now kept as silence, and sound the Mac cannot save yet waits its turn.
- **Light when your Mac needs it.** While macOS slows the processor, the Mac is hot, or the battery is low (20%, or 10% while charging), captions made on this Mac stop, free their memory and say why; they return after a minute of calm. The recording goes on, and transcription and notes on this Mac use two cores.
- Recording starts before captions load, says so if a slow Mac cannot start it within 8 seconds, and gets a minute instead of 15 seconds to finish its file.
- On Macs that captions are too heavy for, they are greyed out, with the reason.
- **The live transcript shows the latest lines, earlier ones on request.** Memory no longer climbs by hundreds of MB over a call of several hours.
- **Reading names from a browser call costs far less.** The script that reads the call page is prepared once, not for every look.
- **Updates must come from the same signer.** Cora refuses an update that is not signed with the certificate it was itself signed with.
- **Local processing contacts no one.** The list of people in Notion now refreshes with your Tasks, not after each meeting.
- The Slack huddle check asks a quarter of the questions it did, and runs less often while recording.
- A recording whose audio cannot be read now says so. Before, it stayed on "Processing…" for good and kept Cora reloading the meeting list every 3 seconds.
- English spoken with an Indian accent is no longer sometimes written in Hindi letters.
- People talking over each other are tracked separately, and a turn ends when its mark goes away; before, silence kept crediting the last speaker.
- Speaker turns are lined up with the audio file's own start instead of the watcher's.
- Call apps light a tile a moment after the voice. Cora measures that delay from each recording's own audio and corrects it.
- The mic and call tracks now decide whether it was you, and the tiles decide which other person it was. When the call plays through your speakers into the mic, those turns are no longer written as yours if someone else's tile was lit.
- Two people marked for about the same time stay "Participant" rather than a guess.
- With the call on loudspeakers, the mic hears the other side too; Cora now recognises that echo instead of writing their words as yours.
- On-device transcription cuts the audio where the speaker changes, so one line no longer holds two people's words. Interjections under a second stay in the line around them.
- **Intel Macs.** Cora runs on Intel as well as Apple Silicon, from the same install command, with its own download and its own updates. Speech and notes both run on the Mac. See docs/INTEL.md for what differs.
- **Smaller, multilingual speech models** on both chips: Nemotron 3.5 (new default, 0.5 GB, about 30 languages including Hindi), Cohere Transcribe 2 Nano, Qwen3-ASR 0.6B and Whisper large-v3 turbo. A model you already use is kept.
- **Permissions are asked for, not looked for.** Cora asks for Microphone, Screen Recording and Accessibility one after the other and carries on as soon as each is granted.
- Running Cora no longer changes files inside the app, which could make macOS forget its permissions.
- **Notes with the AI provider you connect**: Gemini, Groq, OpenAI, Anthropic, OpenRouter or your own endpoint. Cloud used to assume Gemini. Cora asks once when you connect one, and says what will be sent; setup offers them all.
- **Echo fixed at its source**: the call's track starts up to a second after the mic's, and Cora ignored that when comparing and mixing them, so the end of what others said could count as you. Both tracks now share one clock, for old recordings too.
- **Pick the speech engine** in setup, Settings or the recording bar's ⋯ menu: a model on this Mac, Gemini, Groq or OpenAI. Speech and notes can use different providers.
- **Works with no key and one small model.** The speech model is the only thing Cora downloads by itself. Without an AI provider or a notes model, quick notes pick action items, decisions, questions and topics from the transcript in moments. A notes model already on your Mac is still used.
- **Much lighter on your Mac.** Live captions use half the memory and skip the loudspeakers' echo; transcription runs at low priority with fewer threads and gives all its memory back; Cora's window and recording bar take no memory while they are not in use; nothing animates out of sight. During a call, macOS no longer draws screen frames for the recorder, the recording bar no longer blurs what is behind it, and the meeting list is not reloaded every three seconds.
- **Fixed: a recording processed while another call was live always failed** and stayed on "Needs diarization". It now processes, a failure of any kind shows with Retry, a meeting that was never processed has a Process button, and the reason is in Cora's log.
- The classic look is restyled: clearer type, spacing, cards and controls, labelled filters and a proper heading order.
- **A new look**: ink on white (and a true dark), one icon set, meetings grouped by day, grouped Settings and plainer words. Red now only means recording. Setup, the recording bar and the call prompt match.
- **Who spoke when**: a meeting opens with each speaker's turns across the call, in the color their name has in the transcript. Click it to jump there.
- **Faster and lighter**: notes arrive sooner after a call (audio cleanup is about 4x faster on Intel; small AI steps no longer overthink), and the speech model's memory, about 1 GB, is given back after each transcript.
- **Live captions with names** under the recording bar, one click away: a streaming model on this Mac, about 30 languages including Hindi, on Intel and Apple Silicon (16 GB of memory or more). Turned on during a call, they start within seconds, without a pause.
- Installing with the one-line command or `make setup` also downloads the speech model (0.5 GB), so transcription and live captions are ready before the first call. `--no-model` skips it.
- Local models can be downloaded in the Intel app: the download library was missing from it.
- The recording bar can be shrunk or hidden; the menu bar icon brings it back.
- Export has its own button at the top of a meeting.
- MCP: the Claude Code setup command works for an app in a folder with spaces, and a tool that cannot answer says why.
- `npm test` works on Node 22 and newer.

## 1.0.1 — 2026-11-26

- **The new look is now the default.** Cora opens in it after updating (and after setup on a new install). Anyone who chose the classic look keeps it; to go back: Settings › Appearance › Back to the classic look.
- **Updates find you.** A macOS notification once per new version (click it to update), an "Update to Cora …" item in the menu-bar menu, and a fresh check when the Mac wakes or Cora's window opens if the last one is over 6 hours old. Before, the only sign was a banner inside the window, which in menu-bar mode is usually hidden.
- **What's new** combines every version since the one you last saw, so skipping 1.0.0 still shows its highlights.
- Setup guide: install only with the install command or the release `.dmg`, not a copy you (or an AI assistant) built.

## 1.0.0 — 2026-11-26

Everything since 0.4.5, for the whole team. The 0.4.6 betas below were owner-only test builds.

- **New look** (optional): sidebar, Home, ⌘K to search and run anything, each meeting as one page with Notes, Transcript and Action items, Suggested, People, Memory and every Settings panel. Settings › Try the new look; the classic look is one click away.
- **Live captions in Hinglish on this Mac** (Whisper Turbo Hinglish, 16 GB+ Apple Silicon): Settings › Processing & models. About a second behind; nothing leaves your Mac. With speakers instead of headphones, the other side's words are no longer written as yours, and made-up filler captions are gone.
- **Notion**: a suggested Task (or a link to an existing one) for each action item, with the assignee filled in, sent only when you Confirm. Works with a personal access token; link a person to their Notion account by hand on their Person page; bring back a dismissed suggestion. Setup guide: docs/NOTION_SETUP.md.
- **Slack**: send selected action items to Slack as one confirmed message.
- **Zoom in the browser** is detected again, with participant names.
- **What's new** after each update, and an occasional one-question satisfaction survey (at most monthly, never while recording, "Don't ask again" works).
- **Request a feature / Star us on GitHub** in the sidebar and Settings › Help & feedback.
- New app and menu-bar icon.
- Usage events (counts only): live captions and echo, plugin buttons, what's new and survey answers, which look and live mode.

## 0.4.6-beta.9 — 2026-11-26 (pre-beta, owner testing only)

- Link a person to their Notion (or Slack) account by hand: People › the person › Accounts › Pick their account… › Link. For when the name in Notion differs from the one in your meetings, or two people share a first name. Their action items then get them as Assignee.

## 0.4.6-beta.8 — 2026-11-26 (pre-beta, owner testing only)

- Notion Assignee works with a personal access token. Such a token cannot list the workspace's people (Notion answers 403), so Cora now learns your teammates from the people already assigned on your Tasks (names only) and keeps them across refreshes; you come from the token's owner. Click Settings › Notion › Refresh Tasks once, then Suggest again (Notion) on a meeting.
- The Notion setup guide covers personal access tokens.

## 0.4.6-beta.7 — 2026-11-26 (pre-beta, owner testing only)

- Notion Assignee is filled in: Cora now fetches your workspace's people when it makes suggestions (it only did so from a Person page, so the list was empty and every Task showed "Unassigned"). Your own items default to you; someone else's to their confirmed Notion account, or to the one Notion user whose full name matches; everyone in the workspace can be picked. A personal Notion token is recognized as you.
- "Or link instead to" lists every open Task: the best matches first (★), then the rest, newest first.
- A dismissed suggestion can be brought back: its action item shows "Add to Notion", and Suggested › Dismissed lists the last 30 days with Bring back.
- Suggested no longer scrolls sideways when a suggestion has a long title.
- Settings › Connections links to a step-by-step Notion setup guide (docs/NOTION_SETUP.md).
- Suggestions made before this version keep their old choices: use the meeting's ⋯ › Suggest again (Notion).

## 0.4.6-beta.6 — 2026-11-25 (pre-beta, owner testing only)

- Request a feature and Star us on GitHub, in the new look's sidebar above Settings; a new Settings › Help & feedback panel (request a feature, vote on ideas, report a bug, star); both also in ⌘K, and request / bug / star links in the classic Settings. They open the public GitHub repo in your browser; nothing about you or your meetings is put in the link. Issues are public, so every entry point says not to paste meeting content or customer names.
- GitHub: the feature request form asks for the problem, area and how much it would help, and points to existing ideas to 👍 first; the bug report form works again (it did not parse).

## 0.4.6-beta.5 — 2026-11-24 (pre-beta, owner testing only)

- Live captions no longer write the other side's words as yours when you use speakers instead of headphones. The live mic now goes through an echo canceller that uses the call audio as its reference and finds the speaker-to-mic delay by itself; the recorded file keeps the raw mic. On the Nov 23 call (USB mic, desk speakers) the echo lines in the live mic captions fell from 36 to 3 in 25 minutes, and your own voice was untouched. About 0.4% of one CPU core.
- As a backup, a mic caption that repeats what the other side said at the same moment is held 3 s and then removed from the floating captions and the live transcript.
- Fewer made-up captions ("So, I think I think I"): no in-progress caption until 2 s of speech, and pieces Whisper itself scores as junk are dropped.
- Usage events: echo counts on live_transcript; plugin_action for plugin buttons in the new look (ids and ok/error only); notes_viewed and action_items_counted from the new meeting page; which look and live caption mode on app_started; the ⌘K menu and switching looks or live mode are counted.

## 0.4.6-beta.4 — 2026-11-23 (pre-beta, owner testing only)

- Zoom in a browser is detected again and its participant names are captured. Zoom's web client (app.zoom.us/wc) now runs inside an iframe, so Cora saw neither the Leave button nor the name tiles: no "Zoom call detected" prompt and no People. The live check and the name reader now look inside the client's iframe and read each tile's name (speaker bar, gallery and share views). Checked on a live call: detected as live, every participant named.
- The empty Participants tab no longer talks only about Google Meet.

## 0.4.6-beta.3 — 2026-11-23 (pre-beta, owner testing only)

- Hinglish live captions catch quiet speech: the speech detector's floor is lower (about −50 dBFS). On the first real call with beta.2 it ended segments early and skipped quiet stretches, catching 52% of your words; the same audio now gives 83% (character error rate 0.39 → 0.15).
- Hinglish live captions use your vocabulary (curated terms and known people), like the full transcription does.
- Speech at the very start of a call is no longer lost while the Hinglish model loads: it waits and is captioned a few seconds late.

## 0.4.6-beta.2 — 2026-11-23 (pre-beta, owner testing only)

- Live captions: new choice "On this Mac · Hinglish (Whisper Turbo)" in Settings › Processing & models. It runs the Whisper Turbo Hinglish model on this Mac during the call (nothing leaves the Mac; the model is never downloaded mid-call), offered on Apple Silicon with 16 GB or more once the model is downloaded under Models. On today's Hinglish calls it caught 68–73% of the words in the full transcript against 17–24% for Apple's on-device engine, with captions about 0.75 s behind; it uses about 4 GB of memory and 15–20% CPU while recording. If the model goes missing, captions pause; another engine is never swapped in.
- `tools/eval_live_transcript.py engine` takes `--live-engine` (any engine speaking the LIVE_* lines) and `--ref` (one reference for both tracks), and reports character error rate next to word overlap.

## 0.4.6-beta.1 — 2026-11-23 (pre-beta, owner testing only)

Not offered through the update banner: installed by hand on the owner's Mac to test before 0.4.6 goes to everyone.

- New look (UI shell v2): sidebar, Home, ⌘K command menu, the meeting page as a document with Notes, Transcript and Action items, a selection bar and a confirm panel; Suggested, People, Memory and every Settings panel; light and dark themes with readable contrast. The classic UI is still one switch away.
- Your own notes live inside Notes ("+ Add your own notes"); Key phrases moved to the ⋯ menu ("Improve transcript spelling…").
- Recording bar restyled to match: icon buttons, You/Them level meters, stop last.
- New app icon (a note with a waveform) and a one-colour menu bar icon that follows light and dark menu bars.
- Connections (personal, local): Notion and Slack plugins. Notion: paste your Tasks database link (no listing of every database), map its properties, link meeting Action items to Tasks or create Tasks, each only after you confirm; done syncs both ways. Works with Notion's multi-source databases (API 2025-09-03). Slack: send selected Action items as one confirmed message.
- Action items are core records; To-dos is a view of them, and a meeting never shows another meeting's Action items.
- A meeting's People include everyone on the captured participant list, not only labelled speakers.
- Live captions during a call (on this Mac, or Google Chirp on your Vertex project), a draft transcript and draft notes while recording, and `cora_get_live_transcript` over MCP. On-device captions are English-first; mixed Hindi–English is weak.
- Context sources for notes (People, Prior meetings, Work context), behind a setting.

## 0.4.5 — 2026-11-17

- Settings > Beta says when this copy of Cora cannot share with the Cora team, under the "Share usage" switch: built without the team's receiver (update or reinstall from the team setup page), or enterprise lockdown. With sharing working it shows when Cora last sent, how many Usage events are waiting, or the last send error. `GET /api/beta/status` adds `sharing_off_reason` (`lockdown`, `switched_off`, `no_receiver`). Until now a `--team` copy built without the receiver showed the switch on while nothing ever left the Mac ([#25](https://github.com/mkdsrt10/cora-ai-meeting-notes/issues/25)).
- Release builds: `scripts/build-app.sh --team` stops before building when the beta receiver URL or token is missing, reads them from `~/.cora-signing/beta-receiver.env` when they are not in the shell, and checks the stamped `build-info.json` afterwards. `--team --no-telemetry` makes a local copy that never sends (never publish one). A public build never carries the receiver: the build fails if one is stamped. Anyone on a build without the receiver gets a working one through the update banner.
- Recordings no longer ask "Identify me": Cora records your microphone on its own track, so it already knows which speaker is you. Processing now writes that down (`identity` from the mic track), and Recordings made earlier get it once on the first start of 0.4.5. Only an imported single-track recording still asks, now as "Which speaker is you?" with a speaker picker on the Recording.
- A call recorded with no participant names while Accessibility is off now says so on the Recording ("Cora couldn't see who was in this call") with a button to System Settings > Accessibility, instead of failing silently.
- Settings > Beta: a general message can be sent without a thumbs up or down (sent with no rating). The thumbs-down-with-reason on a Recording is unchanged.
- Processing mode is recommended for your Mac: Local · Thorough at 24 GB of memory or more, Local · Light at 16 to 23 GB, Cloud under 16 GB or on an Intel Mac. Onboarding's last step ("Processing & privacy") shows three cards with the recommended one preselected and marked "Best for this Mac"; a mode the Mac cannot run is greyed with the reason, the local model lists appear only after a local card, and the Gemini key step only after Cloud. Under 16 GB a yellow banner in onboarding and Settings > Processing says Cloud is recommended, and choosing a mode that may be slow asks once to confirm. Team builds follow the recommendation instead of always defaulting to Cloud.
- Cloud processing on a Mac with less than 16 GB no longer loads the local Whisper model for a stretch Gemini's transcript failed on (it froze an 8 GB Mac): the stretch is left as a marked gap and the Recording offers "Process in the cloud". A Gemini turn ending a few seconds past its window (up to 5 s, or 3% of a long window) is clamped instead of rejected. Under 16 GB, processing waits while a call is live and starts when it ends.
- A Recording processed on this Mac in a mode that may be slow here, and that failed or took longer than the call, offers once to be processed in the cloud. Nothing is ever sent to the cloud without that click.
- Performance and diagnostics telemetry, so processing and the app can be tuned from real Macs (metadata only, listed in `docs/TRACING.md`; plain-words summary in `docs/BETA_POLICY.md`):
  - `processing_finished` adds CPU seconds (`cpu_user_s`, `cpu_sys_s`, including ffmpeg), seconds per pipeline stage (`stage_<stage>_s`), `queue_wait_s`, `model_load_s`, and the Mac's state during the run sampled every 2 s (`sys_free_mb_start`/`_min`/`_at_peak`, `swap_mb_start`/`_max`, `pressure_max`, `thermal_max`, `on_battery`, `call_live`), plus Gemini transcription tokens (`asr_tokens_in`/`_out`) and the notes `template`.
  - `recording_stopped` adds Cora's own CPU and memory while recording, sampled every 10 s (`app_cpu_avg`, `app_cpu_max`, `app_rss_max_mb`, `helpers_cpu_avg`, `helpers_rss_max_mb`, `python_rss_max_mb`).
  - `app_started` and `recording_started` add the permission snapshot (`perm_mic`, `perm_screen`, `perm_accessibility`, `perm_automation`).
  - New events: `model_downloaded` (kind, public model id, size, seconds, outcome), `crash_report` (process, exception type, signal, termination reason and up to five function names from Cora's own code, read from macOS crash reports on this Mac; no paths or memory), `search_used` and `speaker_linked`. Electron's crash uploader stays off: minidumps hold process memory.
- Usage events: `app_started` carries `recommended_mode`; `processing_finished` counts which cloud transcript check rejected an attempt (`check_coverage`, `check_outside_window`, ...) and how many turns were clamped (`check_clamped`); a general `feedback` message may have `rating: null`. Counts only; listed in `docs/TRACING.md`.

## 0.4.4 — 2026-11-13

- New note: a button at the top of the sidebar (and ⌘N) starts a Recording from the Cora window and opens it with the cursor in the Notepad. While a Recording is live or paused it reads "Go to live note". Until now you could only start from the menu bar icon or the call prompt.
- Cora stays in the menu bar: closing the window, ⌘Q and Dock > Quit keep Cora running in the menu bar (no Dock icon) so it still notices calls; only "Quit Cora" in the menu bar icon quits. Cora opens at login straight into the menu bar (turn it off in Settings). The first time the window closes, a notice says where Cora went. The menu item "Open Dashboard" is now "Open Cora", and clicking Cora in the Dock or Spotlight shows the window again.
- Beta builds: your name for the Cora team (Settings > Beta) starts out as the name you typed during onboarding, copied once (also on first start of 0.4.4 if you onboarded earlier and left it empty). Change or clear it there; a cleared name stays cleared. Public builds never fill it in. See `docs/BETA_POLICY.md`.
- A short tour of the main features (New note, call prompts and the menu bar, your notes, Settings > Beta) as a screenshot carousel: shown once after onboarding, and once on the first start of 0.4.4 for everyone who onboarded earlier. Replay it from Settings > Preferences > Take the tour.
- Usage events: `recording_started` carries `started_from` (`new_note`, `tray`, `call_prompt`, `continue`, `other`); new `onboarding_completed`, `tour_closed` (slide, outcome), and per day `ui_activity` (active minutes, doing and browsing counts) and `ui_action_count` (per action id). Counts and action ids only, never text. Listed in `docs/TRACING.md`.

## 0.4.3 — 2026-11-12

- Call prompts now wait until you are in the call: a Meet green room, an idle Zoom or Slack desktop app never prompts from the 20-second poll, and clicking Join prompts within a few seconds. The prompt is a small always-on-top panel (Start recording, Dismiss) that stays until you act or the call ends; the macOS banner is only the fallback.
- A missing permission (Accessibility, or "Allow JavaScript from Apple Events" in a browser) is now a hint in the permissions area, shown once per Install, instead of a notification once per app start.
- Usage events: `call_detected` now carries `trigger` (`mic`, `poll` or `followup`, replacing `signal`) and `seconds_to_prompt`; new `call_prompt_action` (`start`, `dismiss`, `expired`) and `detect_fallback` (`ax_untrusted`, `js_events_off`). Metadata only; listed in `docs/TRACING.md`.
- Participants: a name on the call is linked to someone in People only when it is the same name (or a lone first name that only one Person has). A shared surname no longer links "Shashank Yadav" to "Neeraj Yadav", and a colleague who shares your surname is no longer dropped from the roster as you.
- Export: an Export button in the recording title bar saves the meeting as a Markdown file, either the Notes or the Notes plus the transcript, with your Notepad text as a "My notes" section. Under enterprise lockdown only the Notes can be exported. Each export attempt sends one Usage event, `notes_exported` (kind `export`, content, whether the Notepad was included, saved/cancelled/failed); never a title, path or text.
- Recording detail: a Copy ID button in the title bar copies the Recording's ID (handy when reporting a problem).
- The app's daily log is buffered and pruned again when the day rolls over.

0.4.2 was never published; its changes ship in 0.4.3.

## 0.4.2 — 2026-11-11

- Call detection for Google Meet: rooms at today's `meet.google.com/meet/xxx-xxxx-xxx` address are detected again (the old rule wanted the room code right after the host, so Meet never prompted since October). Cora asks the tab whether you have joined, so the "Google Meet call detected. Start recording?" prompt comes after you click Join, not in the green room. The landing page, `/new` and `/landing` never count.
- Slack huddles in a browser (Chrome, Brave, Edge, Safari) are detected, expanded or collapsed to the bottom mini-bar. A Slack tab with no huddle never prompts.
- Zoom's web client (`zoom.us/wc/...`) is detected like a Zoom join link.
- The prompt still never records by itself: nothing starts until you click Start Recording. The mic turning on and the 20-second poll use the same check, and each check writes one `[call-detect]` line to the log.
- Leaving a Call stops only a Recording that Cora's prompt started: when the Call's tab or window goes away, a Recording you started from the tray or floater keeps going (the microphone being released still stops any Recording, as before).
- When a browser does not allow "Allow JavaScript from Apple Events", Cora shows one notification per app start naming the setting (it is listed under Settings > Notifications & logs). Without it, Meet is still detected from the tab address alone (so it may prompt before you join) and browser huddles are not detected.
- New Usage event `call_detected` (app, `mic` or `poll`, and whether the page or app confirmed the Call); no URL, title or names. Listed in `docs/TRACING.md`.
- Developers: the "is a Call live in this tab?" check is one snippet, `capture/live-call-snippet.js`, shared by the detector and the speaker watcher (`scripts/gen-live-call-snippet.js` writes the Swift copy; a test fails if they drift).

## 0.4.1 — 2026-11-11

- Fix: every recording on a Mac running an older macOS than the build machine failed at once with "capture helper exited with code null". The Swift helpers (dual-capture, mic-watch, speaker-watch, mac-ocr) were compiled without a deployment target, so they were linked against the build Mac's macOS and aborted at load elsewhere (dyld "Symbol not found", "built for macOS 27.0 which is newer than running OS"). They are now built for macOS 14.0, the app's minimum, and the build script refuses a helper built for anything else.
- Onboarding: the last step could not be scrolled back to its top on a small screen (the centered card overflowed above the window), and it showed the local Whisper and notes-model lists plus a redundant Save button to everyone. The card now scrolls from its top, the model lists appear only when a local processing mode is chosen, and Finish setup saves the processing choices.

## 0.4.0 — 2026-11-11

Internal beta telemetry, feedback and in-app updates. What is shared, in plain words: `docs/BETA_POLICY.md`.

- Usage events: small, metadata-only records (counts, durations, versions, models, error codes; never titles, names, transcripts or note text) from Electron main, the Recording session, the renderer and the processing pipeline, checked against a fixed catalog (`python/usage_events.py`, listed in `docs/TRACING.md`) and stored in a local `usage_events` table. A background sender delivers them to the Cora team's receiver at start, every 10 minutes while any are unsent, right after Feedback and on quit; a failed send keeps them, dropping only those over 7 days old or beyond 5 MB (the same limits apply while sharing is off). New Settings > Beta panel: the share toggle, an optional name for the Cora team, and "Show what Cora shares", which exports every stored event to `usage-events-export.jsonl` and shows it in Finder.
- Share toggle default by build variant: on in team builds, off in public ones; enterprise lockdown forces it off (nothing is sent, nothing is captured, no update check). A build without a receiver URL and token never sends anything.
- Feedback: a widget at the top of a Recording's notes rates the Recording, its Notes or Overall with a thumbs up or down, reasons (a thumbs down needs one) and an optional comment of up to 500 characters; Settings > Beta has a general message box for anything not tied to a Recording.
- Captured Recordings: every rated Recording, and one in four Recordings under an hour (seeded by the Recording id, rate and length cap from the remote config), is uploaded in full to the receiver for accuracy review: audio tracks, transcript, speaker timeline, Participants, generated notes, metadata and run metadata without prompts or model output. Pending captures upload one at a time after each event batch, retried every flush until sent; one the receiver refuses (4xx) or not sent within 7 days is dropped.
- Audio pruning: audio older than 30 days, then the oldest audio beyond 500 MB in total, is deleted from the Mac (both adjustable in Settings > Beta); transcripts, notes and screenshots stay. Recordings being recorded, processed, failed or waiting to be captured are skipped. The notes view says "Audio removed after N days" (or "to stay under the N MB cap") and disables Retranscribe; one notification per pass, and a local log at `logs/audio_pruning.jsonl`.
- In-app updates: the app checks the latest GitHub release at start and every 6 hours and shows a banner with Update and Later (24 h). Update downloads the dmg, verifies its published sha256, stages the new bundle beside the old one, and swaps it in and restarts once nothing is recording or processing; any failure leaves the installed app untouched. Update is disabled while a meeting is recording or processing, and Later disappears when the remote config's `min_app_version` is above the running version. `docs/TEAM_SETUP.md` describes it; the install command remains the fallback.
- Receiver and report tools: `receiver/receiver.py` (stdlib only; events into day files, Captured Recordings into per-install folders, the remote config served from a hand-edited file; setup with launchd and Tailscale Funnel in `receiver/README.md`) and `tools/usage_report.py <receiver-root> [--since DAYS]`, a per-version Markdown report.
- Fix: packaged runs recorded no app version or commit in traces (a packaged app has no `package.json` or `.git` at its root). The build script now writes `build-info.json` (version, commit, variant, receiver) into the app resources and Electron passes it to the Python server at spawn.

## 0.3.3 — 2026-11-10

- Slack huddles in a browser: a huddle collapsed to Slack's bottom mini-bar (or popped out to its own window) has no participant tiles in the tab. The other party of a DM huddle is now read from the mini-bar's "Huddle with <Name>" title, and that title is used as the meeting title; a channel huddle still names nobody there.

## 0.3.2 — 2026-11-10

- Slack huddles in a browser: participants are read from the huddle's own tiles and "Name's profile" labels (the previous selectors matched nothing in today's Slack), the huddle title comes from the huddle window, and a DM tab without a huddle is no longer treated as a live call.
- A meeting title is announced once per recording; two live tabs no longer make the title alternate every scan.
- Participants tab: "Add <name> to People…" in a row's link dropdown creates the Person and links the participant in one step.

## 0.3.1 — 2026-11-10

- Fix: participant names in browser meetings (Meet, Zoom web, Slack huddles) were empty since 0.2.3. The page-snapshot script is flattened onto one line before it reaches the browser, and `//` comments added in 0.2.3 commented out the rest of it. Comments are now block comments and a test parses the flattened script.
- The speaker watcher's full output is back in `logs/speaker-watch-*.log` (only level meters are left out), and an AppleScript failure is logged with its message, not just its number.
- A browser Slack huddle popup (window titled "Huddle…") now counts as a Slack window for the Accessibility fallback.

## 0.3.0 — 2026-11-10

- Microphone selector: Settings > Recording and the onboarding permissions step let you pick the microphone Cora records with. "System default" now follows the macOS default input (it previously followed AVFoundation's own idea of a default, which could be the webcam mic). The floating bar and recording panel name the microphone in use; a mic that is missing or disconnects mid-call falls back to the system default without stopping the recording, with a notification.
- Cloud transcription resilience: speech detection is relative to each recording's noise floor instead of fixed thresholds; a Window the cloud engine keeps rejecting or refuses is transcribed on this Mac (or kept as a marked gap on builds without a local model) instead of failing the meeting; affected lines are marked in the transcript and summarised in one notification.
- A Recording whose processing failed now shows "Processing failed" with the reason and a Retry button, instead of "Needs diarization".
- Architecture (v0.3): one Text model and one Transcriber behind every model call, a Plugin seam (Coaching and Todo as plugins), a Recording session and Processing queue in Electron, "Where models run" settings with OpenAI-compatible presets, typed processing errors.
- Research: `docs/RESEARCH.md` gains a week-long local vs Gemini comparison with judge-graded accuracy, and `tools/compare_engine_reruns.py`.

## 0.2.3 — 2026-10-31

- Team builds (`scripts/build-app.sh --team`): new installs default to Gemini for transcription and notes, skip local model downloads, and ask for the Gemini key after onboarding. `docs/TEAM_SETUP.md` walks a new member through it.
- Bundled ffmpeg/ffprobe (built from the official 7.1.1 source by `scripts/build-ffmpeg.sh`): no Homebrew needed.
- Releases are signed with one persistent self-signed identity (`scripts/signing-setup.sh`), so macOS permission grants survive updates.
- Participant names in browser meetings: one tab-less window or tab refusing JavaScript no longer aborts the whole scan; Zoom web client supported; clear fixes shown for "Allow JavaScript from Apple Events" and Automation errors.
- Fix: packaged app now ships `config.example.json`, so fresh installs get default settings.
- Installer URL now points at the `production` branch.
- Notifications & logs panel, pause/resume and "Continue this meeting" now show live progress on the original meeting (and let you listen before it merges), floating widget lost its Screen button.
- Optional hosted transcription: Settings > On-Device Models > Transcription engine can use Google Gemini instead of the local model (off by default, disabled under enterprise lockdown). It transcribes in ~4-minute windows (15-17 requests per meeting-hour instead of ~200 short clips), validates every window, snaps timestamps to the local speech detector, retries then splits a bad window, and fails loudly rather than silently switching engines. See docs/transcription.md.
- Fix: choosing "On this Mac" no longer uploads the recording; transcripts now record which engine really ran.
- One-line installer (`scripts/install.sh`) so the unsigned app opens without the macOS warning; INSTALL docs explain why the app isn't notarized.
- `tools/asr_bench.py` + `docs/ASR_BENCHMARK.md`: score candidate speech models on your own meeting.

## 0.2.2 — 2026-10-05

- Added higher-end model options for people with more RAM to spare: `mlx-community/whisper-large-v3-mlx`
  (full, non-fine-tuned 32-layer Whisper for general-purpose accuracy) and `mlx-community/Qwen3-8B-4bit` /
  `mlx-community/Qwen3-14B-4bit` (better reasoning and notes quality than the 4B default, for 32GB+/64GB+
  Macs).

## 0.2.1 — 2026-10-05

- Added `mayank-dubey-ai/tara-mlx` — a public MLX conversion of Trelis Tara (Apache 2.0, full
  32-layer decoder) — as a one-click downloadable Whisper model, offered as the recommended
  high-accuracy option alongside the existing turbo fine-tune.
- The model-download prompt now also fires immediately after first-run onboarding finishes,
  instead of only on the next app launch — so a freshly chosen model that isn't downloaded yet
  gets a visible download-with-progress prompt right away, rather than silently downloading on
  the first recording with no UI feedback.

## 0.2.0 — 2026-09-29

- Model setup from the UI: a startup check prompts to download or pick a model when the configured
  one isn't ready, with live download progress; the same flow is wired into Settings.
- Added `mayank-dubey-ai/whisper-large-v3-turbo-hinglish-mlx` as a one-click public Hinglish
  fine-tune, no personal checkpoint or local conversion required.
- Fixed a bug where the transcription model choice was cached at process startup, so switching
  models (or fixing a broken local checkpoint) silently had no effect until a full app restart.
- Fixed local Whisper model selection only checking that a directory existed, not that it actually
  had weight files — a checkpoint that lost its weights (e.g. to disk pressure) would keep being
  picked over a working fallback, failing every transcription with an opaque `load_npz` error.
- `docs/RESEARCH.md`: why local meeting intelligence breaks, and what fixes it.

## 0.1.0 — 2026-09-26 — first public release

- Local-first meeting capture, transcription (MLX Whisper), speaker attribution and notes on Apple Silicon.
- Security: token-protected loopback API, sandboxed renderers with strict CSP, enterprise lockdown,
  owner-only data files, secrets kept off the command line.
- Local AI tracing of every model call for benchmarking and retraining (`tools/traces.py`).
- Transcript editor (speakers and text) with corrections recorded as training data; LLM naming of
  remote participants; pause-bounded chunked transcription; two-track audio archive.
- Reproducible setup (`make setup`), CI, tests.
- Context-aware Whisper prompts per chunk (attendees, screenshots, notes, past meetings, vocabulary).
- Romanized Hinglish transcripts (Devanagari converted by a validated local-LLM pass; original kept).
- Self-contained macOS app (.dmg) with a bundled Python runtime (`make app`).
