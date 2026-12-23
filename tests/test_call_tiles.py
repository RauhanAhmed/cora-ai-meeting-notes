"""Who is speaking, read from a call app's participant tiles. The rules live in
capture/SpeakerWatcher.swift and run here on small fictional trees through
`speaker-watch --parse-tree`; skipped when the helper has not been built."""
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WATCHER = ROOT / "capture" / "speaker-watch"
SOURCE = ROOT / "capture" / "SpeakerWatcher.swift"

built = pytest.mark.skipif(not WATCHER.exists() or WATCHER.stat().st_mtime < SOURCE.stat().st_mtime,
                           reason="speaker-watch not built from this source (make build-native)")
pytestmark = built


def node(role="AXGroup", label="", value="", classes=(), dom_id="", *children):
    return {"role": role, "label": label, "value": value, "classes": list(classes), "domId": dom_id,
            "children": list(children)}


def read(tmp_path, *children, labels="all"):
    path = tmp_path / "tree.json"
    path.write_text(json.dumps(node("AXWindow", "", "", (), "", *children)))
    out = subprocess.run([str(WATCHER), "--parse-tree", str(path), labels], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def slack_tile(name, speaking=False, own=False):
    overlay = ["p-huddle_peer_tile__overlay"] + (["p-huddle_peer_tile__overlay--active_speaker"] if speaking else [])
    return node("AXCell", "", "", ["p-huddle_peer_tile"], f"huddle-grid-gridcell-{'self' if own else 'c1'}_U1",
                node("AXButton", f"View {name}'s profile"), node(classes=overlay))


def test_slack_huddle_marks_everyone_speaking_and_knows_the_user(tmp_path):
    got = read(tmp_path, slack_tile("Asha Verma", speaking=True, own=True), slack_tile("Ravi Kumar", speaking=True),
               slack_tile("Meera Iyer"), labels="none")
    assert got["people"] == ["Asha Verma", "Meera Iyer", "Ravi Kumar"]
    assert got["speaking"] == ["Asha Verma", "Ravi Kumar"]
    assert got["self"] == ["Asha Verma"]


def test_slack_channel_authors_and_messages_are_not_on_the_call(tmp_path):
    got = read(tmp_path, node("AXButton", "View Dev Rao's profile"), node("AXStaticText", "", "Dev Rao is speaking"),
               slack_tile("Ravi Kumar"), labels="none")
    assert got["people"] == ["Ravi Kumar"] and got["speaking"] == []


def test_slack_names_without_the_view_prefix(tmp_path):
    tile = node("AXCell", "", "", ["p-huddle_peer_tile"], "", node("AXButton", "Asha Verma’s profile"))
    assert read(tmp_path, tile, labels="none")["people"] == ["Asha Verma"]


def test_meet_status_text_is_not_a_person(tmp_path):
    tile = node("AXGroup", "", "", ["oZRSLe"], "", node("AXStaticText", "", "Presenting"), node("AXStaticText", "", "Ravi Kumar"))
    assert read(tmp_path, tile)["people"] == ["Ravi Kumar"]


def test_google_meet(tmp_path):
    def tile(name, mark=()):
        return node("AXGroup", "", "", ["oZRSLe"], "", node("AXGroup", "", "", mark), node("AXStaticText", "", name))
    got = read(tmp_path, tile("Asha Verma (You)"), tile("Ravi Kumar", ["kssMZb"]))
    assert (got["people"], got["self"], got["speaking"]) == (["Asha Verma", "Ravi Kumar"], ["Asha Verma"], ["Ravi Kumar"])


def test_teams_tiles_and_compact_window(tmp_path):
    speaking = node("AXMenuItem", "Ravi Kumar, Unverified, unmuted, Context menu is available", "", (), "",
                    node(classes=["vdi-frame-occlusion"]))
    quiet = node("AXMenuItem", "Meera Iyer, muted, Context menu is available")
    got = read(tmp_path, speaking, quiet, labels="speaking")
    assert got["people"] == ["Meera Iyer", "Ravi Kumar"] and got["speaking"] == ["Ravi Kumar"]
    assert read(tmp_path, node("AXDocumentNote", "Ravi Kumar is speaking"), labels="speaking")["speaking"] == ["Ravi Kumar"]
    me = read(tmp_path, node("AXDocumentNote", "You are speaking is speaking"), labels="speaking")
    assert me["selfSpeaking"] and me["people"] == []
    assert read(tmp_path, node("AXDocumentNote", "Nobody is speaking"), labels="speaking")["speaking"] == []


def test_zoom_desktop_and_web(tmp_path):
    got = read(tmp_path, node("AXTabGroup", "Ravi Kumar, Computer audio unmuted, Video off, active speaker"),
               node("AXTabGroup", "Meera Iyer, Computer audio muted, Video off"))
    assert got["people"] == ["Meera Iyer", "Ravi Kumar"] and got["speaking"] == ["Ravi Kumar"]

    def frame(name, suffix=""):
        return node(classes=["gallery-video-container__video-frame" + suffix], *(), role="AXGroup") | {"children": [
            node("AXGroup", "", "", ["video-avatar__avatar-footer"], "", node("AXStaticText", "", name))]}
    got = read(tmp_path, frame("Asha Verma (Me)"), frame("Ravi Kumar (Host)", "--active"))
    assert (got["people"], got["self"], got["speaking"]) == (["Asha Verma", "Ravi Kumar"], ["Asha Verma"], ["Ravi Kumar"])


def test_watcher_self_test():
    subprocess.run([str(WATCHER), "--self-test"], check=True, capture_output=True, timeout=20)
