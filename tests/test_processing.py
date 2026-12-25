"""Processing modes must compose safely and cover the whole source."""
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

import db
import processing
from pipeline import processing_notes


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    original = db.get_setting
    monkeypatch.setattr(db, 'get_setting', lambda key, default=None: default if key == 'processing_preferences' else original(key, default))


def test_mode_defaults_and_overrides_do_not_mutate_preferences(monkeypatch):
    monkeypatch.setattr("credentials.get_public_status", lambda: {"presets": {"gemini": {"configured": True}}})  # not this machine's keys
    monkeypatch.setattr(processing, 'preferences', lambda: processing.validate({'mode': 'cloud'}))
    assert processing.resolve()['transcription'] == 'gemini'
    selected = processing.resolve({'mode': 'local_thorough', 'template': 'technical_review'})
    assert selected['provider'] == 'local_mlx'
    assert selected['transcription'] == 'local'
    assert processing.preferences()['mode'] == 'cloud'
    mixed = processing.resolve({'mode': 'local_thorough', 'transcription': 'gemini', 'provider': 'openai'})
    assert mixed['provider'] == 'openai' and mixed['transcription'] == 'gemini'


@pytest.mark.parametrize('value', [{'mode':'wrong'}, {'provider':'wrong'}, {'template':'../../file'}, {'transcription':'wrong'}, []])
def test_reject_bad_options(value):
    with pytest.raises(ValueError):
        processing.validate(value)


def test_lockdown_overrides_automatic_cloud_but_rejects_manual_cloud(monkeypatch):
    monkeypatch.setattr(processing, 'preferences', lambda: processing.validate({'mode':'cloud'}))
    monkeypatch.setenv('VOICECOACH_ENTERPRISE_LOCKDOWN', '1')
    assert processing.resolve()['provider'] == 'local_mlx'
    assert processing.resolve()['transcription'] == 'local'
    with pytest.raises(Exception, match='lockdown'):
        processing.resolve({'mode':'cloud'})


def test_lockdown_keeps_an_on_device_openai_compatible_provider(monkeypatch):
    import credentials
    monkeypatch.setattr(credentials, 'provider_settings', lambda name: {'base_url': 'http://localhost:11434/v1'} if name == 'custom' else {})
    monkeypatch.setattr(processing, 'preferences', lambda: processing.validate({'provider': 'custom', 'model': 'llama3'}))
    monkeypatch.setenv('VOICECOACH_ENTERPRISE_LOCKDOWN', '1')
    assert (processing.resolve()['provider'], processing.resolve()['model']) == ('custom', 'llama3')
    assert processing.resolve({'provider': 'ollama'})['provider'] == 'ollama'
    with pytest.raises(Exception, match='lockdown'):
        processing.resolve({'provider': 'openrouter'})


def test_scope_allows_one_run_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.paths, 'DATA_DIR', tmp_path)
    with processing.scope(processing.validate({'mode':'cloud'})):
        with ThreadPoolExecutor() as pool:
            def second():
                with processing.scope(processing.validate({})):
                    pass
            with pytest.raises(ValueError, match='Another processing'):
                pool.submit(second).result()
    with processing.scope(processing.validate({})):
        pass


def test_template_ai_and_explicit_selection():
    calls = []
    def generate(prompt, **kwargs):
        calls.append(prompt)
        return 'standup'
    assert processing.choose_template('auto', generate, 'updates', 'daily') == ('standup','ai')
    assert processing.choose_template('one_on_one', generate, 'updates', '') == ('one_on_one','manual')
    assert len(calls) == 1
    assert processing.choose_template('auto', lambda *a, **k: 'unknown', '', '') == ('general','ai_fallback')


def response():
    return dict(title='Release planning', overview='Ship on Friday.', **{k:'- None noted.' for k in processing_notes.FIELDS if k != 'overview'})


def test_cloud_template_and_hierarchy_cover_late_transcript(fake_text):
    fake_text.reply = lambda prompt, trace, **k: 'technical_review' if trace == 'template.select' else json.dumps(response())
    fake_text.fit = lambda text: len(text) <= 48000
    text = ('early discussion\n' * 6000) + 'FINAL DECISION: cancel release'
    result = processing_notes.generate_notes(text, [], [], options=processing.validate({'mode':'cloud'}))
    assert result['processing']['template'] == 'technical_review'
    assert result['processing']['model'] == 'saved-gemini'
    chunks = [c for c in fake_text.calls if c['trace'].startswith('notes.chunk')]
    assert len(chunks) > 1 and any('FINAL DECISION: cancel release' in c['prompt'] for c in chunks)
    assert any(c['trace'].startswith('notes.merge') for c in fake_text.calls)
    assert 'Technical review' in processing_notes.render(result)


def test_malformed_output_is_retried_once(fake_text):
    fake_text.reply = '{}'
    with pytest.raises(ValueError, match='incomplete notes'):
        processing_notes.generate_notes('Hello', [], [], options=processing.validate({'mode':'cloud','template':'general'}))
    assert len(fake_text.calls) == 2


def test_non_json_output_is_retried_then_fails(fake_text):
    fake_text.reply = ['Sorry, I cannot help', json.dumps(response())]
    result = processing_notes.generate_notes('Hello', [], [], options=processing.validate({'mode':'cloud','template':'general'}))
    assert result['title'] == 'Release planning' and len(fake_text.calls) == 2


def test_local_thorough_uses_one_local_model_for_the_run_and_releases_it(fake_text):
    fake_text.reply = lambda prompt, **k: json.dumps(response()) if 'specific fact' in prompt else ''
    profile = processing.validate({'mode':'local_thorough','template':'technical_review'})
    result = processing_notes.generate_notes('specific fact', [], [], options=profile)
    assert result['processing']['mode'] == 'local_thorough'
    assert result['processing']['model'] == 'saved-local_mlx'
    assert [c['trace'] for c in fake_text.calls] == ['notes.chunk.0']
    assert fake_text.closed


def test_light_uses_narrow_extractor_with_template_guidance_and_user_notes(fake_text):
    fake_text.reply = lambda prompt, trace, **k: '- item' if trace != 'enhanced_notes.title' else 'Daily standup'
    result = processing_notes.generate_notes('hello', [], [], user_notes='My notes', options=processing.validate({'template':'standup'}))
    traces = [c['trace'] for c in fake_text.calls]
    assert 'enhanced_notes.overview' in traces and 'enhanced_notes.key_entities' in traces
    assert all('blockers' in c['prompt'] and 'My notes' in c['prompt'] for c in fake_text.calls)
    assert result['title'] == 'Daily standup'
    assert result['processing']['template_selection'] == 'manual'
    assert fake_text.closed


def test_split_keeps_every_character_and_handles_single_long_turn():
    text = 'अंतिम निर्णय\n' * 1000
    chunks = processing_notes.split_text(text, lambda text: len(text) <= 100)
    assert ''.join(chunks) == text
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_regeneration_uses_segments_not_previous_ai_summary(tmp_path, monkeypatch):
    from api.routes import recordings
    import local_meeting_pipeline
    folder = tmp_path / 'meeting'
    folder.mkdir()
    (folder / 'transcript_diarized.md').write_text('OLD AI HALLUCINATION')
    old = dict(segments=[dict(start='00:00',end='00:03',speaker_name='A',text='Real words')], model='local-mlx:test')
    monkeypatch.setattr(recordings, 'safe_folder', lambda _: folder)
    monkeypatch.setattr(db, 'get_recording_data', lambda _, key: old if key == 'diarization' else {})
    monkeypatch.setattr(db, 'get_notes', lambda _: '')
    monkeypatch.setattr(db, 'update_recording_data', lambda *a: None)
    monkeypatch.setattr(local_meeting_pipeline, '_archive_previous_outputs', lambda _: None)
    def generate(text, *args, **kwargs):
        assert 'Real words' in text and 'HALLUCINATION' not in text
        return dict(response(), keywords=[], processing=dict(processing.validate({}), template='standup'))
    monkeypatch.setattr(processing_notes, 'generate_notes', generate)
    req = SimpleNamespace(send_json=lambda payload: payload)
    result = recordings._re_summarize(req, '', {'id':'meeting'}, processing.validate({}))
    assert result['call_summary']['processing']['template'] == 'standup'
    assert (folder / 'transcript_diarized.md').read_text() == 'OLD AI HALLUCINATION'
    assert 'locally' in json.loads((folder / 'diarization.json').read_text())['privacy_note']


def test_coerce_bullet_arrays_and_escaped_newlines():
    result = response()
    result['key_entities_md'] = ['Alice','DevOps']
    result['action_items_md'] = '- First\\n- Second'
    parsed = processing_notes.parse(json.dumps(result))
    assert parsed['keywords'] == ['Alice','DevOps']
    assert parsed['action_items_md'] == '- First\n- Second'


def test_meeting_context_excludes_internal_paths():
    context = json.loads(processing.meeting_context({'recording_name':'Daily','source_file':'/private/audio','pipeline_key':'internal'}, [{'speaker_name':'Alice'}]))
    assert context == {'recording_name':'Daily','participants':['Alice']}


def test_summary_variant_uses_the_profiles_text_model(fake_text):
    from pipeline import notes
    fake_text.reply = '<think>plan</think>- [ ] Send deck (Priya)'
    result = notes.generate_summary_variant('Priya: I will send the deck', 'deck!', [], 'action_items_only',
                                            processing.validate({'mode': 'cloud', 'provider': 'anthropic'}))
    assert result['text'] == '- [ ] Send deck (Priya)' and result['model'] == 'saved-anthropic'
    call = fake_text.calls[0]
    assert 'checklist' in call['system'] and 'deck!' in call['prompt'] and call['trace'] == 'summary_variant.action_items_only'
    assert fake_text.closed


@pytest.mark.parametrize("last, ready, expected", [
    ("local_mlx", [], ("gemini", "local")),
    ("groq", ["groq"], ("groq", "local")),
    ("anthropic", ["anthropic"], ("anthropic", "local")),
    ("local_mlx", ["openrouter"], ("openrouter", "local")),
    ("groq", ["groq", "gemini"], ("groq", "gemini")),
    ("openai", ["gemini"], ("gemini", "gemini")),  # its key was removed since
    ("ai_studio", ["gemini", "openai"], ("gemini", "gemini")),
])
def test_cloud_uses_the_provider_the_user_connected(monkeypatch, last, ready, expected):
    import credentials
    presets = {name: {"configured": name in ready} for name in ("openai", "groq", "openrouter", "anthropic", "gemini")}
    monkeypatch.setattr(credentials, "get_public_status", lambda: {"notes_llm_provider": last, "presets": presets})
    out = processing.validate({"mode": "cloud"})
    assert (out["provider"], out["transcription"]) == expected
    if last == "groq":  # offered in view, never assumed
        assert processing.cloud_defaults()["transcription"] == ("gemini" if "gemini" in ready else "groq")
    # What the user picked wins, and a local mode never reaches for a connected provider.
    assert processing.validate({"mode": "cloud", "provider": "anthropic", "transcription": "local"})["provider"] == "anthropic"
    local = processing.validate({"mode": "local_light"})
    assert (local["provider"], local["transcription"]) == ("local_mlx", "local")
