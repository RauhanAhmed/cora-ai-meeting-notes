"""End-to-end orchestration of the local meeting pipeline."""
from __future__ import annotations

import json
import os
import re
import resource
import shutil
import time
from pathlib import Path
from typing import Any

import ai_trace
import db
import paths
from .audio import audio_stream_count
from .common import _parse_ts, _write_progress, format_ts
from .config import resolve_whisper_model
from . import local_engine
from .llm import UNTRUSTED, _last_llm_stats
from .notes import _markdown_bullets
from .speakers import both_heard, both_track_levels, louder_side, read_tiles, roster_name, side_of, timeline_name, track_sides, voice_changes, write_mic_track_identity, _guess_remote_speakers, _load_continuation_segments, guess_speaker_from_tracks, load_ax_participants, attribute_speaker, resolve_other_participant_name
from .transcriber import transcriber
from . import romanize
from .context import build_context
from .text_model import text_model
from .vocabulary import learn_from_transcript


def log_resource_usage(recording_id: str, stage_timings: dict[str, float], audio_duration: float, speech_duration: float, llm_stats: dict[str, Any] | None = None) -> dict[str, Any]:
    """Append a JSONL entry with wall-clock, CPU, and peak-memory usage for a
    local processing run. GPU/power draw aren't available from plain Python on
    macOS without root (that needs `powermetrics`, which requires sudo) — this
    logs what's measurable from inside the process itself."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    transcription_seconds = stage_timings.get("transcription")
    # RTF (real-time factor): processing time / audio duration. Below 1 means
    # transcription ran faster than real-time playback of the recording.
    transcription_rtf = (
        round(transcription_seconds / audio_duration, 3) if transcription_seconds and audio_duration else None
    )
    entry = {
        "recording_id": recording_id,
        "logged_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "audio_duration_seconds": round(audio_duration, 1),
        "speech_duration_seconds": round(speech_duration, 1),
        "silence_removed_seconds": round(max(0.0, audio_duration - speech_duration), 1),
        "stage_seconds": {k: round(v, 1) for k, v in stage_timings.items()},
        "transcription_rtf": transcription_rtf,
        "llm": llm_stats or None,
        "cpu_user_seconds": round(usage.ru_utime, 1),
        "cpu_sys_seconds": round(usage.ru_stime, 1),
        "peak_memory_mb": round(usage.ru_maxrss / (1024 * 1024), 1),  # macOS reports ru_maxrss in bytes
    }
    log_path = paths.LOGS_DIR / "local_pipeline_resource_usage.jsonl"
    log_path.parent.mkdir(exist_ok=True)
    with log_path.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    print(f"[Local Pipeline] Resource usage: {entry}", flush=True)
    return entry


def load_slides_ocr(folder: Path) -> list[dict[str, Any]]:
    """The Snips of one Recording with the text read from them (snips.py)."""
    import snips
    return snips.load(folder.name)


_VERSIONED_OUTPUTS = (
    "transcript_diarized.md",
    "enhanced_notes.md",
    "diarization.json",
    "gemini_diarization.json",
    "call_summary.json",
    "audio_transcribed.wav",
    "transcription_context.json",
)


def _archive_previous_outputs(folder: Path) -> None:
    """Copy any existing transcript/notes outputs into versions/<timestamp>/
    before a reprocess overwrites them, so a retranscribe or re-enhance
    is never a silent, unrecoverable loss of the prior pass."""
    existing = [folder / name for name in _VERSIONED_OUTPUTS if (folder / name).exists()]
    if not existing:
        return
    stamp = time.strftime("%Y%m%dT%H%M%S")
    version_dir = folder / "versions" / stamp
    version_dir.mkdir(parents=True, exist_ok=True)
    for path in existing:
        shutil.copy2(path, version_dir / path.name)
    print(f"[Local Pipeline] Archived previous outputs for {folder.name} to versions/{stamp}", flush=True)


def process_recording_local(folder: Path, options: dict | None = None, run_info: dict | None = None) -> dict[str, Any]:
    """Process one Recording, then (lock released, trace run closed) run the
    after_meeting Hook and clean up source audio — see post_processing.finish.
    The result's `recording_id` is the Recording that now holds it: a merged
    Continuation reports its parent. run_info: what Electron knows about this
    run ({queue_wait_s, call_live}), for processing_finished only."""
    import post_processing
    import processing
    profile = processing.resolve(options)
    with processing.scope(profile, wait=options is None):
        result = _process_recording_selected(folder, profile, run_info or {})
    source_audio = result.pop("source_audio")
    post_processing.finish(result["recording_id"], source_audio)
    return result


def _process_recording_selected(folder: Path, profile: dict[str, Any], run_info: dict | None = None) -> dict[str, Any]:
    """Complete end-to-end local processing: MLX Whisper + AX Speakers + OCR Slides + Qwen3-4B.
    Every run, ok or failed, ends with exactly one processing_finished Usage event."""
    import run_meter
    import usage_emitters
    run_info = run_info or {}
    started, run_id = time.time(), None
    meter = run_meter.start(queue_wait_s=run_info.get("queue_wait_s"), call_live=bool(run_info.get("call_live")))
    try:
        audio_file = next((p for p in folder.iterdir() if p.is_file() and p.name.startswith("audio.")), None)
        if not audio_file:
            from .errors import NoAudioError
            raise NoAudioError()
        _archive_previous_outputs(folder)
        _write_progress(folder, "starting", "Initializing selected processing pipeline...", percent=5)
        with ai_trace.run("local_meeting_pipeline", recording_id=folder.name, audio_file=audio_file.name) as run_id:
            result = _process_recording_local_inner(folder, audio_file, profile)
    except Exception as exc:
        code = _record_failure(folder, exc)
        _note_last_run(folder.name, profile, "failed", started)
        # The transcriber model comes from the run's traced transcription span, if it got that far.
        usage_emitters.processing_finished(folder.name, profile, run_id=run_id, started=started, error_code=code,
                                           perf=run_meter.finish(meter))
        raise
    usage = result.pop("usage", None) or {}
    usage_emitters.processing_finished(result["recording_id"], profile, run_id=run_id, started=started,
                                       perf=run_meter.finish(meter), **usage)
    (folder / ".pipeline_progress.json").unlink(missing_ok=True)
    db.set_processing_failure(result["recording_id"], None)
    _note_last_run(result["recording_id"], profile, "ok", started)
    return result


def _note_last_run(recording_id: str, profile: dict[str, Any], status: str, started: float) -> None:
    """metadata.last_run {mode, status, total_s}: lets the Recording offer
    Cloud once when a local run on a Mac short of memory failed or took
    longer than the call (api/views.cloud_offer). A no-op for a gone row."""
    try:
        metadata = db.get_recording_data(recording_id, "metadata")
        if metadata is None:
            return
        metadata["last_run"] = {"mode": profile.get("mode"), "status": status,
                                "total_s": round(time.time() - started, 1)}
        db.update_recording_data(recording_id, "metadata", metadata)
    except Exception as exc:  # bookkeeping only; never fail processing over it
        print(f"[Local Pipeline] last_run not stored: {exc}", flush=True)


def _record_failure(folder: Path, exc: BaseException) -> str:
    """The "Processing failed" Stage: store the classified code and its fixed,
    plain-language message (never exception text) on the Recording. Returns the code."""
    from api.processing_errors import classify
    _, payload = classify(exc)
    if folder.is_dir():
        _write_progress(folder, "error", payload["error"], percent=0)
    db.set_processing_failure(folder.name, {
        "code": payload["code"],
        "message": payload["error"],
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    })
    return payload["code"]


def _process_recording_local_inner(folder: Path, audio_file: Path, profile: dict[str, Any]) -> dict[str, Any]:
    metadata = db.get_recording_data(folder.name, "metadata") or {}
    title = metadata.get("recording_name") or folder.name

    stage_timings: dict[str, float] = {}

    # 1. Transcribe via local MLX Whisper, skipping detected dead air, using a
    #    prompt built from known people + terms matched to this meeting's title
    #    + terms learned from past transcripts (see build_vocabulary_prompt).
    # Discovers all audio parts: audio.mov, audio_part2.mov, audio_part3.mov...
    part_files = [audio_file]
    part_idx = 2
    while (folder / f"audio_part{part_idx}.mov").is_file():
        part_files.append(folder / f"audio_part{part_idx}.mov")
        part_idx += 1

    # Per-chunk Whisper prompts from everything known about this meeting
    # (attendees, title, notes, nearby screenshot text, past meetings,
    # vocabulary) — see pipeline/context.py. Saved to
    # transcription_context.json for debugging and training.
    context = build_context(folder, title)
    prompt = context.prompt()
    # Each audio part has its own tracks and tile timeline, on its own clock.
    part_levels = [both_track_levels(pfile) for pfile in part_files]
    part_sides = [track_sides(levels) for levels in part_levels]
    part_tiles = [read_tiles(folder, pfile, idx + 1, part_levels[idx]) for idx, pfile in enumerate(part_files)]
    raw_segments = []
    total_audio_duration = 0.0
    total_speech_duration = 0.0
    current_time_offset = 0.0
    t0 = time.time()
    asr = transcriber(profile)
    part_offsets = []

    try:
        for idx, pfile in enumerate(part_files):
            p_label = f" (Part {idx + 1}/{len(part_files)})" if len(part_files) > 1 else ""
            _write_progress(folder, "transcribing", f"Transcribing audio{p_label}...", percent=15 + int(idx * 25 / len(part_files)))
            def prompt_for(start: float, end: float, offset: float = current_time_offset) -> str:
                chunk_prompt = context.prompt(start + offset, end + offset)
                context.record(start + offset, end + offset, chunk_prompt)
                length = len(part_levels[idx][0]) / 10 if part_levels[idx] else 0  # levels are 0.1 s steps
                if length:  # asked before each clip: the only sign of life in a long local transcription
                    done = (idx + min(1.0, start / length)) / len(part_files)
                    _write_progress(folder, "transcribing", f"Transcribing audio{p_label}...", percent=15 + int(done * 30))
                return chunk_prompt

            p_segs, p_dur, p_speech = asr.transcribe(pfile, prompt=prompt, keep_audio_in=(folder if idx == 0 else None),
                                                     prompt_for=prompt_for, context=context, offset=current_time_offset,
                                                     cuts=voice_changes(part_tiles[idx][0], part_levels[idx]))
            part_offsets.append(current_time_offset)
            for s in p_segs:
                raw_segments.append({
                    **s,
                    "part": idx,
                    "start": float(s.get("start", 0.0)) + current_time_offset,
                    "end": float(s.get("end", 0.0)) + current_time_offset,
                })
            current_time_offset += p_dur
            total_audio_duration += p_dur
            total_speech_duration += p_speech
    finally:
        local_engine.release_speech()

    audio_duration = total_audio_duration
    speech_duration = total_speech_duration
    context.save(folder)
    stage_timings["transcription"] = time.time() - t0
    raw_segments.sort(key=lambda s: s["start"])
    from .windowed import engine_notice, engine_summary
    metadata["transcription_engines"] = engine_summary(raw_segments)
    # 2 for a Recording Cora captured (mic + call audio): then the mic track
    # says which speaker is you, and the Recording never asks (recording_stage).
    metadata["audio_tracks"] = audio_stream_count(audio_file)
    db.update_recording_data(folder.name, "metadata", metadata)
    if notice := engine_notice(metadata["transcription_engines"]):
        db.log_notification(f"Part of \"{title}\" was not transcribed in the cloud", notice, "warning", folder.name)
    _write_progress(folder, "aligning_speakers", "Aligning speakers and audio tracks...", percent=45)

    # 2. Align speakers from Accessibility timeline
    ax_participants = load_ax_participants(folder / "participants.json")
    other_participant_name = resolve_other_participant_name(ax_participants)
    assigned_speakers = set()
    aligned_segments = []

    for seg in raw_segments:
        start_sec = float(seg.get("start", 0.0))
        end_sec = float(seg.get("end", 0.0))
        text = seg.get("text", "").strip()
        marks = {k: seg[k] for k in ("engine", "reason") if seg.get("engine") in ("local", "gap") and k in seg}
        if marks.get("engine") == "gap":  # a Window nobody transcribed: kept so the transcript shows it
            aligned_segments.append({"speaker_id": "", "speaker_name": "", "start": format_ts(start_sec),
                                     "end": format_ts(end_sec), "text": "", "language": "en", "emotion": "neutral", **marks})
            continue
        if not text or text in {"!", ".", "?", "...", ",", "-", "!!", "!!!"} or re.fullmatch(r"[!?. ,\-_]+", text):
            continue

        # Two witnesses: the tracks (you / someone else) and the call app's
        # tiles (who). With neither, a single speaker rather than a guess: a
        # round-robin fallback used to split one voice into several people.
        part = seg.get("part", 0)
        part_start, part_end = start_sec - part_offsets[part], end_sec - part_offsets[part]
        tiles, everyone_seen = part_tiles[part]
        track_guess = (side_of(part_sides[part], part_start, part_end) if part_sides[part]
                       else guess_speaker_from_tracks(part_files[part], part_start, part_end) if metadata["audio_tracks"] != 1
                       else None)
        spk_name, spk_source = attribute_speaker(part_start, part_end, tiles, track_guess,
                                                 other_participant_name if everyone_seen else None,
                                                 both_heard(part_sides[part], part_start, part_end))
        if not spk_name and part_sides[part]:   # never your full name: your other lines say "You"
            spk_name = louder_side(part_levels[part], part_start, part_end)
            spk_name = other_participant_name or spk_name if spk_name == "Participant" and everyone_seen else spk_name
        # An import has one track: whose voice it is, only the user can say (recording_stage asks).
        spk_name = spk_name or (db.get_setting("pending_self_name") or "You" if metadata["audio_tracks"] != 1 else "Participant")
        if spk_source:
            spk_name = roster_name(spk_name, ax_participants)
        if spk_source:
            marks["speaker_source"] = spk_source

        assigned_speakers.add(spk_name)
        aligned_segments.append({
            "speaker_id": spk_name,
            "speaker_name": spk_name,
            "start": format_ts(start_sec),
            "end": format_ts(max(end_sec, int(start_sec) + 1)),   # whole seconds: a short line is not an empty one
            "text": text,
            "language": "hi" if romanize.DEVANAGARI.search(text) else "en",   # before it is written in Latin letters
            "emotion": "neutral",
            **marks,
        })

    # 2a. Name the remote turns the audio couldn't attribute (several other
    # people on the call): conversational rules first, then the Text model.
    # One Text model (a local model loads once) serves both text passes
    # below, then is released before the notes stage opens its own.
    with text_model(profile) as model:
        # 2a-i. Romanized Hinglish: convert any Devanagari the ASR produced
        # (see pipeline/romanize.py) before names and notes are derived.
        if any(romanize.DEVANAGARI.search(s["text"]) for s in aligned_segments):
            _write_progress(folder, "romanizing", "Converting to Romanized Hinglish...", percent=46)
            # On an Intel CPU the model takes longer over this than over the call; the rules are instant.
            by_rules = model.missing or model.local and local_engine.backend() == local_engine.CPU
            stats = romanize.romanize_segments(aligned_segments, generate=None if by_rules else lambda prompt: model.complete(
                prompt, system=UNTRUSTED, trace="romanize", template=romanize.INSTRUCTION, max_tokens=2000))
            print(f"[Local Pipeline] Romanization: {stats}", flush=True)
        # 2a-ii. Name remote turns the audio couldn't attribute.
        if not model.missing:
            _guess_remote_speakers(folder, aligned_segments, ax_participants, title, model)
    import transcript_edit
    kept, lost = transcript_edit.carry_over((db.get_recording_data(folder.name, "diarization") or {}).get("segments") or [], aligned_segments)
    if kept or lost:
        print(f"[Local Pipeline] Your corrections: {kept} kept, {lost} no longer fit the new transcript", flush=True)
    if lost:
        db.log_notification("Some of your transcript corrections could not be kept",
                            f"{lost} corrected line{'s' if lost > 1 else ''} came out differently this time. The earlier transcript is kept in the "
                            "meeting's versions folder.", "warning", folder.name)
    assigned_speakers = {s["speaker_name"] for s in aligned_segments if s["speaker_name"]}

    # 2b. If this recording is linked as a continuation of an earlier one,
    # shift this recording's own segments onto the end of that meeting's
    # timeline and prepend its segments — transcript-only, per the "keep
    # recordings separate, just merge transcripts" design: audio files,
    # metadata.duration_seconds, and everything else stay per-recording.
    parent_segments, time_offset = _load_continuation_segments(folder)
    if parent_segments:
        for seg in aligned_segments:
            seg["start"] = format_ts(_parse_ts(seg["start"]) + time_offset)
            seg["end"] = format_ts(_parse_ts(seg["end"]) + time_offset)
        aligned_segments = parent_segments + aligned_segments
        assigned_speakers = {s.get("speaker_name") for s in aligned_segments if s.get("speaker_name")}
        print(f"[Local Pipeline] Continuation of {folder.name!r}'s parent recording: merged {len(parent_segments)} prior segment(s), offset +{format_ts(time_offset)}", flush=True)

    # 3. Load slide OCR data
    slides_data = load_slides_ocr(folder)
    if parent_segments:   # the notes below are for the whole meeting, so they see the first parts' Snips too
        import snips
        for snip in slides_data:
            if snip["at"] is not None:
                snip["at"] += time_offset
                snip["timestamp"] = snips.clock(snip["at"])
        slides_data = snips.load(metadata["continues_recording_id"]) + slides_data

    # 4. Generate enhanced notes: many narrow local-LLM calls, not one big
    # structured-JSON ask — see generate_enhanced_notes() for why.
    full_transcript = "\n".join(f"[{s['start']} - {s['end']}] {s['speaker_name']}: {s['text']}" for s in aligned_segments)
    t0 = time.time()
    import processing
    from .processing_notes import generate_notes, render
    notes = generate_notes(full_transcript, slides_data, aligned_segments, options=profile, folder=folder,
                           user_notes=db.get_notes(folder.name) or '', context=processing.meeting_context(metadata, aligned_segments))
    stage_timings["summarization"] = time.time() - t0
    _write_progress(folder, "persisting", "Saving notes & updating Cora database...", percent=98)

    # Grow the vocabulary store from this transcript so future recordings
    # (especially ones with a similar title/topic) get a better prompt —
    # plus the Key Entities this pass already extracted specifically, which
    # are higher-signal than the generic capitalized-word heuristic alone.
    learn_from_transcript(full_transcript)
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    for term in notes["keywords"]:
        db.upsert_vocabulary_term(term, "enhanced_notes", now_iso)

    # 5. Build Cora-compatible diarization and summary objects
    speaker_profiles = [
        {"speaker_id": s, "name": s, "description": f"Participant ({s})"}
        for s in sorted(assigned_speakers)
    ]

    asr_model, privacy_note = _provenance(profile)
    diarization_processing = notes["processing"]
    diarization_payload = {
        "summary": notes["overview"],
        "model": asr_model,
        "analyzed_at": now_iso,
        "audio_file": audio_file.name,
        "privacy_note": privacy_note,
        "processing": diarization_processing,
        "speakers": speaker_profiles,
        "segments": aligned_segments,
        "slides_indexed": len(slides_data),
    }

    # call_summary.json stays around for anything else already reading it
    # (e.g. the keywords -> key-phrases flow) — populated from the same
    # Markdown bullets, just parsed into flat lists rather than the old
    # nested {action, owner, due_date} shape, since nothing downstream
    # depended on that structure surviving. enhanced_notes.md (below) is
    # the actual display source now, not this file.
    call_summary_payload = {
        "title": notes.get("title", ""),
        "overview": notes["overview"],
        "decisions": _markdown_bullets(notes["decisions_md"]),
        "action_items": _markdown_bullets(notes["action_items_md"]),
        "unresolved_questions": _markdown_bullets(notes["open_questions_md"]),
        "keywords": notes["keywords"],
        "model": notes["processing"]["model"],
        "processing": notes["processing"],
        "generated_at": now_iso,
        "schema_version": "2.0",
        "source_recording": audio_file.name,
    }

    if notes.get("title") and not metadata.get("recording_name"):
        metadata["recording_name"] = notes["title"]
        metadata["recording_name_source"] = "ai"
        (folder / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        db.update_recording_data(folder.name, "metadata", metadata)

    enhanced_notes_md = render(notes)

    # Save to disk
    (folder / "diarization.json").write_text(json.dumps(diarization_payload, indent=2, ensure_ascii=False) + "\n")
    (folder / "gemini_diarization.json").write_text(json.dumps(diarization_payload, indent=2, ensure_ascii=False) + "\n")
    (folder / "call_summary.json").write_text(json.dumps(call_summary_payload, indent=2, ensure_ascii=False) + "\n")
    (folder / "enhanced_notes.md").write_text(enhanced_notes_md + "\n")

    # Render transcript markdown
    t_lines = ["# Meeting Transcript (Local MLX + Accessibility Diarization)", "", notes["overview"], ""]
    if not aligned_segments:
        t_lines.append("_No speech was detected in this recording._")
    else:
        for s in aligned_segments:
            t_lines.append(f"**{s['start']}–{s['end']} · {s['speaker_name']}**")
            t_lines.append("")
            t_lines.append(s["text"])
            t_lines.append("")
    (folder / "transcript_diarized.md").write_text("\n".join(t_lines), encoding="utf-8")

    # Update Cora database
    db.init_db()
    db.update_recording_data(folder.name, "diarization", diarization_payload)
    db.update_recording_data(folder.name, "call_summary", call_summary_payload)
    dual_track = (metadata.get("audio_tracks") or 0) >= 2
    if dual_track:
        write_mic_track_identity(folder.name, diarization_payload)

    resource_entry = log_resource_usage(folder.name, stage_timings, audio_duration, speech_duration,
                                        llm_stats=_last_llm_stats or None)

    try:
        import tracing
        tracing.trace_pipeline_run(
            recording_id=folder.name,
            pipeline_type="local_meeting_pipeline",
            model=(lambda m: Path(m).name if os.path.isabs(m) else m)(resolve_whisper_model()),
            input_summary={
                "audio_file": audio_file.name,
                "audio_duration_seconds": round(audio_duration, 1),
                "speech_duration_seconds": round(speech_duration, 1),
                "participants": list(assigned_speakers),
                "slides_count": len(slides_data),
            },
            output_summary={
                "overview": notes["overview"],
                "decisions": call_summary_payload["decisions"],
                "action_items": call_summary_payload["action_items"],
                "segments_count": len(aligned_segments),
            },
            latency_seconds=stage_timings.get("transcription", 0) + stage_timings.get("summarization", 0),
            metadata={"llm_stats": _last_llm_stats or None, "source_meeting": title},
        )
    except Exception as exc:
        print(f"[Local Pipeline] Langfuse tracing failed for {folder.name}: {exc}", flush=True)

    # The source audio stays until post_processing.finish has run the
    # after_meeting Hook, so plugins may still read it.
    source_audio = [audio_file]

    # If this recording is a continuation of an earlier meeting, merge the combined
    # artifacts directly into the parent meeting folder and database record, then clean up
    # the redundant child entry so the dashboard stays clean with one unified meeting.
    parent_id = (metadata or {}).get("continues_recording_id")
    if parent_id and (folder.parent / parent_id).is_dir():
        parent_folder = folder.parent / parent_id
        _archive_previous_outputs(parent_folder)
        (parent_folder / "diarization.json").write_text(json.dumps(diarization_payload, indent=2, ensure_ascii=False) + "\n")
        (parent_folder / "gemini_diarization.json").write_text(json.dumps(diarization_payload, indent=2, ensure_ascii=False) + "\n")
        (parent_folder / "call_summary.json").write_text(json.dumps(call_summary_payload, indent=2, ensure_ascii=False) + "\n")
        (parent_folder / "enhanced_notes.md").write_text(enhanced_notes_md + "\n")
        (parent_folder / "transcript_diarized.md").write_text("\n".join(t_lines), encoding="utf-8")

        part_idx = len(list(parent_folder.glob("audio_part*.mov"))) + 2
        merged_audio = parent_folder / f"audio_part{part_idx}.mov"
        shutil.copy2(audio_file, merged_audio)
        source_audio = [merged_audio]
        # Reprocessing the parent needs this part's tiles and people too.
        if (folder / timeline_name()).is_file():
            shutil.copy2(folder / timeline_name(), parent_folder / timeline_name(part_idx))
        people = list(dict.fromkeys(load_ax_participants(parent_folder / "participants.json") + ax_participants))
        if people:
            (parent_folder / "participants.json").write_text(json.dumps(people, ensure_ascii=False))

        child_screenshots = folder / "screenshots"
        parent_screenshots = parent_folder / "screenshots"
        if child_screenshots.is_dir():
            parent_screenshots.mkdir(exist_ok=True)
            for s in child_screenshots.glob("*"):
                shutil.copy2(s, parent_screenshots / s.name)

        parent_meta = db.get_recording_data(parent_folder.name, "metadata") or {}
        parent_dur = float(parent_meta.get("duration_seconds", 0.0)) + float(audio_duration)
        parent_meta["duration_seconds"] = round(parent_dur, 1)
        # The merge happening right now is what continuation_status was
        # tracking ("recording"/"processing" this additional audio) — clear
        # it so the dashboard stops showing that banner now that it's done.
        parent_meta.pop("continuation_status", None)
        parent_meta.pop("continuation_started_at", None)
        parent_meta.pop("continuation_child_id", None)
        for child_id in (folder.name, (metadata or {}).get("live_recording_id")):   # an earlier try that failed
            parent_meta.get("continuation_failures", {}).pop(child_id, None)
        # Where this part's original files are, so deleting the meeting finds them.
        for key, value in (("merged_live_ids", (metadata or {}).get("live_recording_id")),
                           ("merged_sources", (metadata or {}).get("source_file"))):
            if value:
                parent_meta[key] = [*parent_meta.get(key, []), value]
        (parent_folder / "metadata.json").write_text(json.dumps(parent_meta, indent=2) + "\n")

        db.update_recording_data(parent_folder.name, "diarization", diarization_payload)
        db.update_recording_data(parent_folder.name, "call_summary", call_summary_payload)
        db.update_recording_data(parent_folder.name, "metadata", parent_meta)
        if dual_track:
            write_mic_track_identity(parent_folder.name, diarization_payload)

        # Retag live transcript and timeline entries to the parent meeting
        live_rec_id = metadata.get("live_recording_id", "")
        with db.get_db() as conn:
            conn.execute(
                "UPDATE live_transcript_entries SET start_seconds = start_seconds + ?, recording_id = ? WHERE recording_id IN (?, ?)",
                (float(time_offset), parent_folder.name, folder.name, live_rec_id)
            )
            conn.commit()

        import live_transcript
        live_transcript.merge_into(folder, parent_folder, float(time_offset))

        ai_trace.reassign_recording(folder.name, parent_folder.name)
        if live_rec_id:
            ai_trace.reassign_recording(live_rec_id, parent_folder.name)
        db.delete_recording(folder.name)
        shutil.rmtree(folder, ignore_errors=True)
        import capture
        capture.drop(folder.name)  # a capture asked for the child can never be built now
        print(f"[Local Pipeline] Continuation merged directly into parent {parent_folder.name} and child removed.", flush=True)

    print(f"[Local Pipeline] All artifacts saved for {folder.name}", flush=True)
    return {
        "recording_id": folder.name if folder.is_dir() else parent_id,
        "source_audio": source_audio,
        "diarization": diarization_payload,
        "call_summary": call_summary_payload,
        "speaker_profiles": speaker_profiles,
        # For the processing_finished Usage event; popped by the caller.
        "usage": {"resource": resource_entry,
                  "window_fallbacks": len(metadata["transcription_engines"]["windows"]),
                  "transcriber_model": asr.model,
                  "validation": asr.validation,
                  "template": (notes.get("processing") or {}).get("template")},
    }


def _provenance(profile: dict[str, Any]) -> tuple[str, str]:
    """What actually transcribed this recording, and an honest statement of
    what left the device — never a blanket "100% local" when it wasn't."""
    import tracing
    from .processing_notes import privacy_note
    asr = transcriber(profile)
    model = f"local-mlx:{asr.model}" if asr.engine == "local" else f"cloud-asr:{asr.engine}:{asr.model}"
    note = privacy_note(asr.engine != "local", profile)
    if tracing.tracing_opted_in():
        note += " Summary metadata was also sent to your Langfuse project (tracing opt-in)."
    return model, note


def main() -> None:
    import sys
    paths.ensure_data_dir()  # owner-only umask for everything this run writes
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.runner <recording_folder_or_id>")
        sys.exit(1)

    target_id = sys.argv[1].rstrip("/")
    target_folder = Path(target_id) if Path(target_id).is_dir() else (paths.RECORDINGS_DIR / target_id)
    res = process_recording_local(target_folder)
    print("\n--- Summary ---")
    print(json.dumps(res["call_summary"], indent=2))


if __name__ == "__main__":
    main()
