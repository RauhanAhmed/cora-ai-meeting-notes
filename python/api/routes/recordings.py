"""Recordings: dashboard, detail, notes, titles, folders, (re)processing, transcript edits."""
from __future__ import annotations
import datetime as dt
import json
import re
import time
import traceback
from pathlib import Path

from api.router import route
from diarization import atomic_json
from diarization import diarize as gemini_diarize
from diarization import speaker_profiles
import datetime as dt
import db
import json
import re
import time
from api.core import archetypes, RECORDINGS, current_self_name, safe_folder
from api.views import is_placeholder, participant_capture_payload, dashboard_payload, key_phrases_payload, live_transcript_payload, snips_payload, participants_payload, pending_recording_item, recording_item


@route("GET", '/api/recording/summary-formats')
def get_api_recording_summary_formats(req, path: str, query: dict) -> None:
    import local_meeting_pipeline
    return req.send_json({
        "formats": [{"id": key, "label": val["label"]} for key, val in local_meeting_pipeline.SUMMARY_FORMATS.items()],
    })


@route("GET", '/api/folders')
def get_api_folders(req, path: str, query: dict) -> None:
    return req.send_json({"folders": db.get_folders()})


@route("GET", '/api/dashboard')
def get_api_dashboard(req, path: str, query: dict) -> None:
    return req.send_json(dashboard_payload())


@route("GET", '/api/recordings/unfinished')
def get_api_recordings_unfinished(req, path: str, query: dict) -> None:
    return req.send_json({"ids": db.unfinished_runs(), "pending": db.pending_recordings()})


@route("GET", '/api/recording')
def get_api_recording(req, path: str, query: dict) -> None:
    rec_id = query.get("id", [""])[0]
    rec_data = db.get_recording(rec_id)
    if not rec_data:
        # rec_id may be a live recording id (main.js's
        # meeting_<timestamp>) whose pending row was already
        # retired once archiving replaced it with a real
        # date-prefixed, hash-suffixed folder id — without this,
        # a client still polling the old id 404s forever with no
        # indication anything changed (see live_recording_id in
        # voice_memo_pipeline.py's archive step).
        fallback = db.get_recording_by_live_id(rec_id)
        if fallback:
            rec_id = fallback["id"]
            rec_data = fallback
    if rec_data and is_placeholder(rec_data):
        item = pending_recording_item(rec_data)
        item["notes"] = db.get_notes(rec_id)
        item["available_summary_formats"] = []
        item["live_transcript"] = live_transcript_payload(rec_id)
        item["snips"] = snips_payload(rec_id)
        item["participants"] = participants_payload(rec_id, None)
        item["participant_capture"] = participant_capture_payload(rec_id, None)
        item["key_phrases"] = key_phrases_payload(rec_id)
        item.update(_live_fields(rec_id, item["status"], has_full=False))
        return req.send_json(item)
    folder = safe_folder(rec_id)
    detailed_item = recording_item(folder, detailed=True)
    detailed_item["live_transcript"] = live_transcript_payload(rec_id)
    detailed_item["snips"] = snips_payload(rec_id)
    detailed_item["participants"] = participants_payload(rec_id, folder)
    detailed_item["participant_capture"] = participant_capture_payload(rec_id, folder)
    detailed_item["key_phrases"] = key_phrases_payload(rec_id)
    has_full = bool(detailed_item.get("transcript_segments") or (detailed_item.get("transcript") or "").strip())
    detailed_item.update(_live_fields(rec_id, detailed_item.get("analysis_stage"), has_full=has_full,
                                      has_notes=bool((detailed_item.get("enhanced_notes") or "").strip())))
    return req.send_json(detailed_item)


def _live_fields(rec_id: str, status, *, has_full: bool, has_notes: bool = False) -> dict:
    """transcript_view: which transcript to show (live_transcript.transcript_view);
    draft_notes: notes made from the Live transcript at stop, only until the
    full notes exist."""
    import live_transcript
    import processing
    has_live = live_transcript.path_for(rec_id) is not None
    live_on = status in ("recording", "paused") and processing.preferences().get("live", "off") != "off"
    view = live_transcript.transcript_view(status, has_full=has_full, has_live=has_live, live_on=live_on)
    draft = None if has_notes else live_transcript.draft_notes(rec_id)
    return {"transcript_view": view, "draft_notes": {"markdown": draft, "label": "Draft"} if draft else None}


@route("GET", '/api/recording/export')
def get_api_recording_export(req, path: str, query: dict) -> None:
    """Export: the Recording as one Markdown document, {filename, markdown,
    notepad}. The renderer hands it to Electron main, which shows the save
    dialog. transcript=1 adds the transcript; refused under enterprise
    lockdown, where only the Notes may leave Cora as a file."""
    import policy
    import recording_export
    rec_id = query.get("id", [""])[0]
    include_transcript = query.get("transcript", ["0"])[0] == "1"
    if include_transcript and policy.lockdown_enabled():
        return req.send_json({"error": "Exporting the transcript is disabled by enterprise lockdown."}, 403)
    try:
        safe_folder(rec_id)
        return req.send_json(recording_export.build(rec_id, include_transcript=include_transcript))
    except FileNotFoundError:
        return req.send_json({"error": "Recording not found."}, 404)
    except ValueError as err:
        return req.send_json({"error": str(err)}, 409 if db.get_recording(rec_id) else 404)


@route("GET", '/api/recording/version')
def get_api_recording_version(req, path: str, query: dict) -> None:
    rec_id = query.get("id", [""])[0]
    stamp = query.get("stamp", [""])[0]
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}", stamp):
        raise ValueError("Invalid version stamp")
    version_dir = (safe_folder(rec_id) / "versions" / stamp).resolve()
    version_dir.relative_to(RECORDINGS.resolve())
    if not version_dir.is_dir():
        raise FileNotFoundError(stamp)
    transcript_path = version_dir / "transcript_diarized.md"
    notes_path = version_dir / "enhanced_notes.md"
    return req.send_json({
        "stamp": stamp,
        "transcript": transcript_path.read_text(errors="replace") if transcript_path.exists() else "",
        "enhanced_notes": notes_path.read_text(errors="replace") if notes_path.exists() else "",
    })


@route("GET", '/api/recording/progress')
def get_api_recording_progress(req, path: str, query: dict) -> None:
    rec_id = query.get("id", [""])[0]
    if not db.get_recording(rec_id):
        fallback = db.get_recording_by_live_id(rec_id)
        if fallback:
            rec_id = fallback["id"]
    progress_path = (RECORDINGS / rec_id / ".pipeline_progress.json").resolve()
    if not progress_path.is_relative_to(RECORDINGS.resolve()) or not progress_path.is_file():
        return req.send_json({"id": rec_id, "active": False})
    try:
        progress = json.loads(progress_path.read_text())
    except Exception:
        return req.send_json({"id": rec_id, "active": False})
    ts = progress.get("timestamp")
    if ts and (time.time() - float(ts)) > 900:
        return req.send_json({"id": rec_id, "active": False, "stale": True})
    return req.send_json({"id": rec_id, "active": True, **progress})


@route("POST", '/api/recording/archetype')
def post_api_recording_archetype(req, path: str, body: dict) -> None:
    rec_id = str(body.get("id", ""))
    archetype_id = body.get("archetype_id")
    archetype_key = str(body.get("mode") or (archetype_id if archetype_id is not None else "")).strip()

    arch_data = None
    if archetype_key.lower() not in ["auto", "none", ""]:
        try:
            aid = int(archetype_key)
            arch_data = archetypes().get(aid)
        except (ValueError, TypeError):
            for a in archetypes().values():
                if a["archetype_name"].lower() == archetype_key.lower():
                    arch_data = a
                    break

    # Check if it's an active pending recording
    pending_rec = db.get_pending_recording(rec_id)
    if pending_rec:
        curr_meta = pending_rec.get("metadata") or {}
        if arch_data:
            curr_meta["archetype"] = arch_data
        else:
            curr_meta.pop("archetype", None)
        db.update_recording_data(rec_id, "metadata", curr_meta)
        return req.send_json({"ok": True, "archetype": arch_data})

    folder = safe_folder(rec_id)
    curr_meta = db.get_recording_data(folder.name, "metadata") or {}
    if arch_data:
        curr_meta["archetype"] = arch_data
        atomic_json(folder / "archetype_classification.json", arch_data)
    else:
        curr_meta.pop("archetype", None)
        (folder / "archetype_classification.json").unlink(missing_ok=True)
    db.update_recording_data(folder.name, "metadata", curr_meta)
    return req.send_json({"ok": True, "archetype": arch_data})


@route("POST", '/api/folders')
def post_api_folders(req, path: str, body: dict) -> None:
    name = str(body.get("name", "")).strip()
    if not name:
        raise ValueError("Folder name is empty")
    folder_id = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or dt.datetime.now().strftime("f%Y%m%d%H%M%S%f")
    if any(f["id"] == folder_id and f["name"] != name for f in db.get_folders()):   # "Ops" and "Ops!" are two folders
        folder_id += dt.datetime.now().strftime("_%H%M%S%f")
    db.create_folder(folder_id, name, dt.datetime.now().astimezone().isoformat())
    return req.send_json({"ok": True, "folder": {"id": folder_id, "name": name}}, 201)


@route("POST", '/api/folders/delete')
def post_api_folders_delete(req, path: str, body: dict) -> None:
    folder_id = str(body.get("id", "")).strip()
    if not folder_id:
        raise ValueError("Folder id is empty")
    db.delete_folder(folder_id)
    return req.send_json({"ok": True})


@route("POST", '/api/recording/title')
def post_api_recording_title(req, path: str, body: dict) -> None:
    rec_id = str(body.get("id", "")).strip()
    new_title = str(body.get("title", "")).strip()[:200]
    if not rec_id:
        raise ValueError("Recording ID is required")
    if not new_title:
        raise ValueError("Title cannot be empty")
    db.update_recording_title(rec_id, new_title)
    try:
        folder = safe_folder(rec_id)
        metadata_path = folder / "metadata.json"
        if metadata_path.is_file():
            meta = json.loads(metadata_path.read_text())
            meta["recording_name"] = new_title
            meta["recording_name_source"] = "user"
            atomic_json(metadata_path, meta)
    except Exception:
        pass
    return req.send_json({"ok": True, "title": new_title})


CAPTURE_NOTICES = ("ax_untrusted",)


def _recording_or_live(rec_id: str) -> dict:
    """The Recording row for an id, or for the live id it was recorded under."""
    rec = db.get_recording(rec_id) or db.get_recording_by_live_id(rec_id)
    if not rec:
        raise FileNotFoundError(rec_id)
    return rec


def _set_metadata(rec_id: str, **fields) -> None:
    rec = _recording_or_live(rec_id)
    metadata = rec.get("metadata") or {}
    metadata.update(fields)
    db.update_recording_data(rec["id"], "metadata", metadata)


@route("POST", '/api/call-state')
def post_api_call_state(req, path: str, body: dict) -> None:
    """Electron main: a Call became live or ended (run_meter: processing_finished.call_live)."""
    import run_meter
    run_meter.set_call_live(bool(body.get("live")))
    return req.send_json({"ok": True})


@route("POST", '/api/recording/capture-notice')
def post_api_recording_capture_notice(req, path: str, body: dict) -> None:
    """Electron, at stop: a Call recorded with no Participants while
    Accessibility was not granted. Shown on the Recording (views.capture_notice);
    archiving carries it from the live row to the archived one."""
    notice = body.get("notice")
    if notice not in CAPTURE_NOTICES:
        raise ValueError(f"notice must be one of {CAPTURE_NOTICES}")
    _set_metadata(str(body.get("id") or ""), capture_notice=notice)
    return req.send_json({"ok": True})


@route("POST", '/api/recording/cloud-offer/dismiss')
def post_api_recording_cloud_offer_dismiss(req, path: str, body: dict) -> None:
    """"Not now" on the offer to process a Recording in the cloud: not offered again."""
    _set_metadata(str(body.get("id") or ""), cloud_offer_dismissed=True)
    return req.send_json({"ok": True})


@route("POST", '/api/recording/confirm-speaker')
def post_api_recording_confirm_speaker(req, path: str, body: dict) -> None:
    """"Which speaker is you?" on a single-track import: the picked speaker
    becomes the Recording's identity (diarization.confirm_speaker)."""
    import diarization
    folder = safe_folder(str(body.get("id") or ""))
    speaker_id = body.get("speaker_id")
    if not isinstance(speaker_id, str) or not speaker_id:
        raise ValueError("speaker_id is required")
    return req.send_json({"ok": True, "identity": diarization.confirm_speaker(folder, speaker_id)})


@route("POST", '/api/recording/folder')
def post_api_recording_folder(req, path: str, body: dict) -> None:
    rec_id = str(body.get("id", ""))
    rec_data = db.get_recording(rec_id)
    if not rec_data:
        raise FileNotFoundError(rec_id)
    folder_id = body.get("folder_id") or None
    meta = rec_data.get("metadata") or {}
    if folder_id:
        meta["folder_id"] = folder_id
    else:
        meta.pop("folder_id", None)
    db.update_recording_data(rec_id, "metadata", meta)
    return req.send_json({"ok": True})


@route("POST", '/api/process-recording', '/api/gemini-diarize', '/api/local-process')
def post_api_process_recording(req, path: str, body: dict) -> None:
    # /api/process-recording is the current name — local-first
    # by default, same as this whole endpoint always was.
    # /api/gemini-diarize is kept only as a back-compat alias
    # (it's what this endpoint used to be called, even though
    # it runs local processing by default, not Gemini — the
    # confusing name is exactly why /api/process-recording
    # exists now).
    # Every failure is answered as {"error", "code", "retryable"} so the
    # Processing queue can tell permanent from transient (api.processing_errors).
    import audio_pruning
    try:
        return _process_recording(req, path, body)
    except Exception as exc:
        from api.processing_errors import classify
        status, payload = classify(exc)
        at = traceback.extract_tb(exc.__traceback__)[-1]  # where, never the message: it can quote a meeting
        print(f"[process-recording] failed: {type(exc).__name__} at {Path(at.filename).name}:{at.lineno} -> {payload['code']}", flush=True)
        _show_failure(str(body.get("id", "")), payload)
        return req.send_json(payload, status)
    finally:
        audio_pruning.trigger()  # every Processing queue job ends here, ok or not


def _show_failure(rec_id: str, payload: dict) -> None:
    """The pipeline stores its own failures; one from before it started would
    otherwise leave the Recording looking merely unprocessed."""
    try:
        record = db.get_recording(rec_id) or db.get_recording_by_live_id(rec_id)
        if record and payload["code"] != "busy" and not record.get("diarization") and record.get("status") != "failed":
            db.set_processing_failure(record["id"], {"code": payload["code"], "message": payload["error"],
                                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    except Exception as exc:  # noqa: BLE001 - the answer to the queue matters more
        print(f"[process-recording] failure not stored: {type(exc).__name__}", flush=True)


def _process_recording(req, path: str, body: dict) -> None:
    from pipeline.errors import NoAudioError
    rec_id = str(body.get("id", ""))
    # The Electron Processing queue sends the live id it recorded under
    # (meeting_<timestamp>); archiving gave the Recording its folder id.
    if not db.get_recording(rec_id):
        archived = db.get_recording_by_live_id(rec_id)
        if archived:
            rec_id = archived["id"]
    try:
        folder = safe_folder(rec_id)
    except (ValueError, FileNotFoundError):
        raise NoAudioError() from None
    import active_runs
    with active_runs.running(folder.name):  # shown as Processing at once; a second click is refused
        # Taken up at the next start if Cora quits meanwhile. Not a run with choices of its own: it
        # would be repeated with the usual ones, which may send to a provider this one did not.
        if path == "/api/process-recording" and not body.get("engine") and "processing" not in body:
            db.mark_run(folder.name, started=True)
        try:
            return _run_processing(req, path, body, folder)
        finally:
            db.clear_run(folder.name)


def _run_processing(req, path: str, body: dict, folder: Path) -> None:
    engine = str(body.get("engine", "")).lower()
    # The legacy whole-file Gemini diarization runs only on an explicit,
    # per-request ask. The Settings "Transcription engine" choice is handled
    # inside the pipeline (pipeline/transcriber.py), so "On this Mac" never
    # uploads anything and "Google Gemini" uses the chunked cloud engine.
    # (Previously this compared the setting to "local_mlx" while Settings
    # saves "local"/"gemini", so choosing the private option sent the whole
    # recording to Gemini.)
    wants_cloud = path != "/api/local-process" and engine in {"cloud", "gemini", "vertex"}
    is_local = not wants_cloud
    if is_local:
        import local_meeting_pipeline
        # From the Electron Processing queue: seconds the job waited and
        # whether a Call was live when it started (processing_finished only).
        run_info = {k: body[k] for k in ("queue_wait_s", "call_live") if isinstance(body.get(k), (int, float, bool))}
        extra = {"run_info": run_info} if run_info else {}
        if 'processing' in body:
            res = local_meeting_pipeline.process_recording_local(folder, options=body['processing'], **extra)
        else:
            res = local_meeting_pipeline.process_recording_local(folder, **extra)
        # A merged Continuation is deleted; recording_id names the Recording
        # (its parent) that now holds the result.
        return req.send_json({
            "ok": True,
            "recording_id": res.get("recording_id") or folder.name,
            "diarization": res["diarization"],
            "speaker_profiles": res["speaker_profiles"],
            "call_summary": res["call_summary"],
            "engine": "local_mlx_hinglish"
        })
    else:
        import processing
        with processing.scope(processing.resolve()):   # one at a time, like every other run
            result = gemini_diarize(folder)
        return req.send_json({"ok": True, "recording_id": folder.name, "diarization": result,
                              "speaker_profiles": speaker_profiles(result)})

@route("POST", '/api/recording/key-phrase')
def post_api_recording_key_phrase(req, path: str, body: dict) -> None:
    rec_id = str(body.get("id", ""))
    term = str(body.get("term", "")).strip()
    action = str(body.get("action", ""))
    if not db.get_recording(rec_id):
        raise FileNotFoundError(rec_id)
    if not term:
        raise ValueError("term is required")
    metadata = db.get_recording_data(rec_id, "metadata") or {}
    manual = metadata.get("key_phrases_manual") or []
    removed = metadata.get("key_phrases_removed") or []
    term_key = term.lower()
    if action == "add":
        if term_key not in {t.lower() for t in manual}:
            manual.append(term)
        removed = [t for t in removed if t.lower() != term_key]
    elif action == "remove":
        manual = [t for t in manual if t.lower() != term_key]
        if term_key not in {t.lower() for t in removed}:
            removed.append(term)
    else:
        raise ValueError(f"Unknown action: {action}")
    metadata["key_phrases_manual"] = manual
    metadata["key_phrases_removed"] = removed
    db.update_recording_data(rec_id, "metadata", metadata)
    return req.send_json({"ok": True})


@route("POST", '/api/recording/notes/append')
def post_api_recording_notes_append(req, path: str, body: dict) -> None:
    rec_id = str(body.get("id", "")).strip()
    note_line = str(body.get("text", "")).strip()
    if not rec_id:
        raise ValueError("Recording ID is required")
    if not note_line:
        raise ValueError("Text is required")
    existing = db.get_notes(rec_id) or ""
    formatted_line = f"- {note_line}" if not note_line.startswith("-") else note_line
    new_text = (existing + "\n" + formatted_line).strip() if existing else formatted_line
    db.update_notes(rec_id, new_text)
    return req.send_json({"ok": True, "notes": new_text})


@route("POST", '/api/recording/notes')
def post_api_recording_notes(req, path: str, body: dict) -> None:
    rec_id = str(body.get("id", ""))
    if not db.get_recording(rec_id):
        raise FileNotFoundError(rec_id)
    text = str(body.get("text", ""))
    db.update_notes(rec_id, text)
    if text.strip():
        import local_meeting_pipeline
        local_meeting_pipeline.learn_from_transcript(text, source="notes")
    return req.send_json({"ok": True})


@route("POST", '/api/recording/delete')
def post_api_recording_delete(req, path: str, body: dict) -> None:
    import deletion
    deletion.delete_meeting(str(body.get("id", "")))
    return req.send_json({"ok": True})


@route("POST", '/api/recording/snip/delete')
def post_api_recording_snip_delete(req, path: str, body: dict) -> None:
    import snips
    rec_id = str(body.get("id", ""))
    if not db.get_recording(rec_id):
        raise FileNotFoundError(rec_id)
    snips.delete(rec_id, str(body.get("image", "")))
    return req.send_json({"ok": True})


@route("POST", '/api/recording/summary')
def post_api_recording_summary(req, path: str, body: dict) -> None:
    import local_meeting_pipeline
    folder = safe_folder(body.get("id", ""))
    format_name = str(body.get("format", ""))
    transcript_text = (folder / "transcript_diarized.md").read_text(errors="replace") if (folder / "transcript_diarized.md").exists() else ""
    notes_text = db.get_notes(folder.name)
    slides_data = local_meeting_pipeline.load_slides_ocr(folder)
    import ai_trace
    import processing
    with ai_trace.run('summary_variant', recording_id=folder.name, format=format_name):
        result = local_meeting_pipeline.generate_summary_variant(transcript_text, notes_text, slides_data, format_name,
                                                                 processing.resolve())
    db.update_summary(folder.name, format_name, result)
    return req.send_json({"ok": True, "summary": result})


@route("POST", '/api/recording/re-summarize')
def post_api_recording_re_summarize(req, path: str, body: dict) -> None:
    import processing
    overrides = body.get('processing')
    if overrides is None and body.get('provider'):
        overrides = dict(provider=body['provider'], model=body.get('model', ''))
    folder = safe_folder(body.get('id', ''))
    import ai_trace
    options = processing.resolve(overrides)
    with processing.scope(options):
        with ai_trace.run('notes_regeneration', recording_id=folder.name):
            return _re_summarize(req, path, body, options)


def _re_summarize(req, path: str, body: dict, options: dict) -> None:
    folder = safe_folder(body.get("id", ""))
    from pipeline.processing_notes import generate_notes, render, privacy_note
    import processing
    import local_meeting_pipeline
    user_notes = db.get_notes(folder.name) or ""
    slides_data = local_meeting_pipeline.load_slides_ocr(folder)
    diar_data = db.get_recording_data(folder.name, "diarization") or {}
    aligned_segments = diar_data.get("segments", [])
    if not aligned_segments:
        raise ValueError("Canonical transcript segments are unavailable; retranscribe this recording first")
    transcript_text = "\n".join(f"[{s.get('start', '')} - {s.get('end', '')}] {s.get('speaker_name', 'Speaker')}: {s.get('text', '')}" for s in aligned_segments)
    metadata = db.get_recording_data(folder.name, "metadata") or {}
    notes = generate_notes(transcript_text, slides_data, aligned_segments, folder=folder,
                           user_notes=user_notes, context=processing.meeting_context(metadata, aligned_segments), options=options)
    used_model = notes['processing']['model']

    now_iso = dt.datetime.now().astimezone().isoformat()
    call_summary_payload = {
        "title": notes.get("title", ""),
        "overview": notes["overview"],
        "decisions": local_meeting_pipeline._markdown_bullets(notes["decisions_md"]),
        "action_items": local_meeting_pipeline._markdown_bullets(notes["action_items_md"]),
        "unresolved_questions": local_meeting_pipeline._markdown_bullets(notes["open_questions_md"]),
        "keywords": notes["keywords"],
        "model": used_model,
        "processing": notes["processing"],
        "generated_at": now_iso,
        "schema_version": "2.0",
        "source_recording": "audio.mov",
    }

    enhanced_notes_md = render(notes)

    local_meeting_pipeline._archive_previous_outputs(folder)
    (folder / "enhanced_notes.md").write_text(enhanced_notes_md + "\n", encoding="utf-8")
    (folder / "call_summary.json").write_text(json.dumps(call_summary_payload, indent=2, ensure_ascii=False) + "\n")
    if diar_data:
        diar_data["summary"] = notes["overview"]
        diar_data['processing'] = notes['processing']
        diar_data['privacy_note'] = privacy_note(None, options)
        (folder / "diarization.json").write_text(json.dumps(diar_data, indent=2, ensure_ascii=False) + "\n")
        (folder / "gemini_diarization.json").write_text(json.dumps(diar_data, indent=2, ensure_ascii=False) + "\n")
        db.update_recording_data(folder.name, "diarization", diar_data)

    db.update_recording_data(folder.name, "call_summary", call_summary_payload)
    import action_items
    import outbox
    action_items.sync(folder.name)
    try:
        outbox.refresh(folder.name)
    except Exception as exc:  # noqa: BLE001 - Proposals never fail a re-summarize
        print(f"[Re-summarize] Proposals failed ({type(exc).__name__})", flush=True)

    return req.send_json({
        "ok": True,
        "enhanced_notes": enhanced_notes_md,
        "call_summary": call_summary_payload,
        "model": used_model,
    })


@route("POST", '/api/recording/transcript/edit')
def post_api_recording_transcript_edit(req, path: str, body: dict) -> None:
    import transcript_edit
    rec_id = str(body.get("id", ""))
    folder = safe_folder(rec_id)
    edits = body.get("edits")
    if not isinstance(edits, list) or not edits or len(edits) > 2000:
        raise ValueError("edits must be a non-empty list")
    return req.send_json(transcript_edit.apply_edits(folder.name, folder, edits, self_name=current_self_name()))


@route('GET', '/api/recording/processing')
def get_api_recording_processing(req, path: str, query: dict) -> None:
    from processing_history import history
    folder = safe_folder(query.get('id', [''])[0])
    metadata = db.get_recording_data(folder.name, 'metadata') or {}
    return req.send_json(history(folder.name, aliases=[metadata.get('live_recording_id')]))
