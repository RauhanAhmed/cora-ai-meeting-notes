"""Quick notes: a Mac with no notes model and no key still gets notes, and nothing is downloaded for them."""
import pytest

from pipeline import config, local_engine, processing_notes, text_model
from pipeline.quick_notes import NONE, quick_notes

LOCAL = {"provider": "local_mlx", "model": "", "template": "auto", "mode": "local_light"}


def turns(*lines):
    return [{"speaker_name": who, "start": at, "end": at, "text": text} for at, who, text in lines]


CALL = turns(
    ("00:02", "You", "Good morning. Can you hear me? Let us review the garden plan for the spring festival."),
    ("00:20", "Asha Verma", "Yes. The garden plan needs seven lanterns, and the lanterns come from Blue Harbor."),
    ("01:10", "You", "I'll order the lanterns from Blue Harbor by Friday."),
    ("02:05", "Asha Verma", "Great. We decided to keep the festival outdoors."),
    ("03:30", "You", "What is the budget for the tulips?"),
    ("03:40", "Asha Verma", "I am not sure, let me check the budget."),
    ("05:15", "Asha Verma", "Can you please send the tulips invoice tomorrow?"),
    ("07:30", "You", "Tulips invoice, noted. How many people are coming?"),
    ("07:40", "Asha Verma", "Forty people are coming."),
    ("09:50", "Asha Verma", "Main budget ki sheet kal bhej dungi."),
)


def test_quick_notes_pick_tasks_decisions_questions_and_topics():
    notes = quick_notes(CALL)
    tasks = notes["action_items_md"].splitlines()
    assert tasks[0] == "- I'll order the lanterns from Blue Harbor by Friday. (Owner: You, Due: Friday)"
    assert "(Owner: unassigned, Due: tomorrow)" in tasks[1]
    assert "bhej dungi" in tasks[2] and "Owner: Asha Verma" in tasks[2]
    assert len(tasks) == 3, "small talk is not a task"
    assert "keep the festival outdoors" in notes["decisions_md"]
    assert "budget for the tulips" in notes["open_questions_md"] and "How many people" not in notes["open_questions_md"]
    assert "lanterns" in notes["overview"] and "10 minutes" in notes["overview"]
    assert notes["title"] == "Call with Asha Verma"
    assert notes["timeline_md"].startswith("- **00:02** — ")
    assert notes["keywords"] == ["Blue Harbor"]


def test_quick_notes_read_hindi_and_survive_an_empty_or_gappy_transcript():
    notes = quick_notes(turns(("00:01", "Asha", "मैं कल बजट की शीट भेज दूंगी।"), ("00:09", "You", "ठीक है, हमने बजट तय कर लिया।")))
    assert "Owner: Asha" in notes["action_items_md"]
    assert "तय कर लिया" in notes["decisions_md"]
    assert quick_notes(turns(("00:01", "", "")))["action_items_md"] == NONE
    assert "No speech" in quick_notes([])["overview"]


@pytest.mark.parametrize("backend", [local_engine.CPU, local_engine.MLX])
def test_no_notes_model_means_quick_notes_and_never_a_download(monkeypatch, tmp_path, backend):
    import huggingface_hub
    monkeypatch.setattr(local_engine, "backend", lambda: backend)
    monkeypatch.setattr(config, "model_ready", lambda model: False)
    monkeypatch.setattr(config.db, "get_setting", lambda key, default=None: default)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda **kw: pytest.fail("downloaded a notes model"))
    assert config.resolve_llm_model() == config.QUICK_NOTES
    notes = processing_notes.generate_notes("x", [], CALL, options=LOCAL)
    assert notes["processing"]["model"] == "quick" and notes["processing"]["template"] == "general"
    assert "## Action Items" in processing_notes.render(notes)
    with text_model.text_model({"provider": "local_mlx", "model": local_engine.LLM_DEFAULT[backend]}) as model:
        assert model.missing
        with pytest.raises(text_model.NotesModelMissing):
            model.complete("x")


def test_a_notes_model_downloaded_earlier_is_still_used_unless_quick_notes_are_chosen(monkeypatch):
    saved = {}
    monkeypatch.setattr(config, "model_ready", lambda model: True)
    monkeypatch.setattr(config.db, "get_setting", lambda key, default=None: saved.get(key, default))
    assert config.resolve_llm_model() == config.LOCAL_LLM_MODEL_DEFAULT
    saved["liquid_model"] = config.QUICK_NOTES
    assert config.resolve_llm_model() == config.QUICK_NOTES


def lines(*said):
    return quick_notes(turns(*[(f"00:{i:02d}", who, text) for i, (who, text) in enumerate(said, 1)]))


@pytest.mark.parametrize("said, owner", [
    ("Rohan, can you send the invoice by Friday?", "Rohan"),
    ("Rahul will handle the vendor call tomorrow.", "Rahul"),
    ("Main kal sheet bhejungi pakka.", "Asha"),
])
def test_owners(said, owner):
    assert f"(Owner: {owner}" in lines(("Asha", said))["action_items_md"]


@pytest.mark.parametrize("said", ["I will not send the invoice until the client signs.", "Can you believe how long the rain lasted?",
                                  "The decision is still open and we have not decided yet.", "It will rain a lot this weekend."])
def test_what_is_not_a_task_or_a_decision(said):
    notes = lines(("Asha", said))
    assert (notes["action_items_md"], notes["decisions_md"]) == (NONE, NONE)


def test_odd_times_long_calls_and_the_users_own_notes():
    odd = [{"speaker_name": "Asha", "start": "00:01:02,500", "end": "soon", "text": "I will send the plan."}]
    assert "Owner: Asha" in quick_notes(odd)["action_items_md"]
    assert "(Asha, 2:36:00)" in quick_notes(turns(("156:00", "Asha", "We agreed to move the festival.")))["decisions_md"]
    many = quick_notes(turns(*[("00:01", "Asha", f"I will send the plan number {i}.") for i in range(40)]))
    assert many["action_items_md"].endswith("- 25 more in the transcript.")
    assert "- Your note: call the florist" in quick_notes(CALL, "- call the florist\n")["decisions_md"]
    assert lines(("Asha", "Blue Harbor will deliver on Friday."), ("Asha", "I like Blue Harbor, see you Friday or Friday night."))["keywords"] == ["Blue Harbor"]


def test_notes_made_by_quick_notes_do_not_block_a_model_downloaded_later(fake_text):
    with text_model.text_model({"provider": "local_mlx", "model": "quick"}) as model:
        assert not model.missing and model.model == "saved-local_mlx"


def test_an_owner_is_someone_on_the_call_and_a_condition_is_no_decision():
    notes = quick_notes([
        {"speaker_name": "Asha Verma", "start": 0, "end": 4, "text": "The Client will send the signed copy on Monday."},
        {"speaker_name": "Asha Verma", "start": 5, "end": 9, "text": "Ravi will send the garden plan tomorrow."},
        {"speaker_name": "Ravi Nair", "start": 10, "end": 14, "text": "We will finish the lantern order today."},
        {"speaker_name": "Ravi Nair", "start": 15, "end": 19, "text": "If they agree, we'll go with the blue lanterns."},
        {"speaker_name": "Ravi Nair", "start": 20, "end": 24, "text": "I will call the florist."},
    ])
    tasks = notes["action_items_md"].splitlines()
    assert ["unassigned" in t for t in tasks[:3]] == [True, False, True]
    assert "Owner: Ravi Nair" in tasks[1] and "Owner: Ravi Nair" in tasks[-1]
    assert "None noted" in notes["decisions_md"]


def test_a_line_both_tracks_caught_is_noted_once_and_the_same_promise_later_again():
    notes = quick_notes(turns(
        ("00:05", "You", "Thanks, I will order the lanterns tomorrow."),
        ("00:06", "Participant", "Thanks I will order the lanterns tomorrow."),
        ("09:00", "Asha Verma", "Thanks, I will order the lanterns tomorrow."),
    ))
    assert notes["action_items_md"].count("lanterns") == 2
    assert "Owner: You" in notes["action_items_md"] and "Owner: Asha Verma" in notes["action_items_md"]
