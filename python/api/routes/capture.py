"""Live Recording rows written by the Electron Recording session
(src/recording/session.js): pending row, status, continuation status and the
live feed. Capture itself is driven only from Electron."""
from __future__ import annotations
import datetime as dt

from api.router import route
import db
from api.core import archetypes, safe_id
from api.views import PENDING_TITLES


@route("POST", '/api/recording/start')
def post_api_recording_start(req, path: str, body: dict) -> None:
    recording_id = safe_id(str(body.get("id", "")))
    started_at = str(body.get("started_at") or dt.datetime.now().astimezone().isoformat())
    archetype_id = body.get("archetype_id")
    archetype = None
    if archetype_id is not None:
        try:
            aid = int(archetype_id)
            archetype = archetypes().get(aid)
        except (ValueError, TypeError):
            pass
    meeting_tool = str(body.get("meeting_tool") or "").strip() or None
    continues_recording_id = str(body.get("continues_recording_id") or "").strip() or None
    db.create_pending_recording(recording_id, source_stem=recording_id, recorded_at=started_at, status="recording", archetype=archetype, meeting_tool=meeting_tool, continues_recording_id=continues_recording_id)
    return req.send_json({"ok": True, "id": recording_id}, 201)


@route("POST", '/api/recording/status')
def post_api_recording_status(req, path: str, body: dict) -> None:
    recording_id = safe_id(str(body.get("id", "")))
    status = str(body.get("status", ""))
    if status not in PENDING_TITLES:
        raise ValueError(f"Invalid status: {status}")
    db.set_pending_recording_status(recording_id, status)
    return req.send_json({"ok": True})


@route("POST", '/api/recording/continuation-status')
def post_api_recording_continuation_status(req, path: str, body: dict) -> None:
    recording_id = safe_id(str(body.get("id", "")))
    status = body.get("status")
    if status is not None and status not in ("recording", "processing"):
        raise ValueError(f"Invalid continuation status: {status}")
    child_id = str(body.get("child_id") or "").strip() or None
    db.set_continuation_status(recording_id, status, child_id=child_id)
    return req.send_json({"ok": True})


@route("POST", '/api/recording/live-entry')
def post_api_recording_live_entry(req, path: str, body: dict) -> None:
    # Called by the Electron main process right after a manual
    # "Snap Meeting Slide" screenshot is captured + OCR'd, so it
    # lands inline in the live chat-style feed at the moment it
    # was actually taken — not bolted on after the fact.
    at = body.get("at_seconds")
    rec_id, kind = str(body.get("id", "")), str(body.get("type", "screenshot"))
    if kind == "screenshot":
        import snips
        snips.add(rec_id, at=float(at) if isinstance(at, (int, float)) else None,
                  text=str(body.get("text") or "") or None, image=str(body.get("image_path") or "") or None)
        return req.send_json({"ok": True})
    if not db.get_recording(rec_id):   # who started speaking, from the tiles
        raise FileNotFoundError(rec_id)
    db.add_live_transcript_entry(rec_id, entry_type=kind, speaker_id=body.get("speaker_id"),
                                 start_seconds=at, end_seconds=at, text=body.get("text"))
    return req.send_json({"ok": True})


@route("GET", '/api/live/settings')
def get_api_live_settings(req, path: str, query: dict) -> None:
    """The Live transcript engine a Recording starting now would use (read by
    Electron at each start and for the Call prompt badge):
    {mode: off | on_device | on_device_hinglish | cloud_vertex, refused: null | code,
    model? (on_device_hinglish)}. A refused engine is never swapped for another
    one: captions pause with the code."""
    import processing
    mode = processing.preferences().get("live", "off")
    refused = None
    if mode == "cloud_vertex":
        import live_cloud
        refused = live_cloud.refusal()
    if mode == "on_device_hinglish":
        refused = processing.live_hinglish_refusal()
        return req.send_json({"mode": mode, "refused": refused, "model": processing.LIVE_HINGLISH_MODEL})
    if mode == "on_device_multilingual":
        from pipeline import local_engine
        return req.send_json({"mode": mode, "refused": processing.live_multilingual_refusal(), "model": local_engine.SPEECH_DEFAULT})
    return req.send_json({"mode": mode, "refused": refused})


@route("GET", '/api/recording-bar')
def get_api_recording_bar(req, path: str, query: dict) -> None:
    """The recording bar's menu: speech engines and live captions to pick from."""
    import processing
    from pipeline import local_engine
    return req.send_json({"speech": processing.speech_choices(), "live": processing.live_choices()["offered"],
                          "live_mode": processing.preferences().get("live", "off"),
                          "live_model": local_engine.SPEECH_DEFAULT, "live_refused": processing.live_multilingual_refusal()})


@route("POST", '/api/recording-bar')
def post_api_recording_bar(req, path: str, body: dict) -> None:
    """Save one pick: {speech: id} for the transcript after stop, or {live: mode} for captions."""
    import db
    import policy
    import processing
    if "speech" in body:
        return req.send_json({"ok": True, "preferences": processing.choose_speech(str(body["speech"]))})
    selected = processing.validate(dict(processing.preferences(), live=str(body.get("live") or "off")))
    try:
        processing.check_live(selected["live"])
    except policy.LockdownError as exc:
        return req.send_json({"error": str(exc)}, 403)
    db.set_setting("processing_preferences", selected)
    return req.send_json({"ok": True, "preferences": selected})


@route("GET", '/api/recording/live-transcript')
def get_api_recording_live_transcript(req, path: str, query: dict) -> None:
    """Live transcript lines after `since` (a byte cursor from the previous
    read; 0 = from the start) and the new cursor. Local only: the file never
    leaves this Mac through this route."""
    import live_transcript
    rec_id = safe_id(str(query.get("id", [""])[0]))
    try:
        since = int(query.get("since", ["0"])[0] or 0)
    except ValueError:
        raise ValueError("Invalid cursor") from None
    lines, cursor = live_transcript.read(live_transcript.path_for(rec_id), since)
    return req.send_json({"id": rec_id, "lines": lines, "cursor": cursor})


@route("POST", '/api/recording/draft-notes')
def post_api_recording_draft_notes(req, path: str, body: dict) -> None:
    """Draft notes from the Live transcript, called by the Recording session
    at stop before the Recording is handed to processing. {ok, reason?}."""
    import live_draft_notes
    rec_id = safe_id(str(body.get("id", "")))
    return req.send_json(live_draft_notes.generate(rec_id))
