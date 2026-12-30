"""The Animate step's two lists and its "Add your own move" form (viewer/studio/moves.js), run
under Node against the shipped file, with the server's own answers as input; and the page wiring,
read from the files that ship."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
STUDIO = REPO / "viewer" / "studio"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is required to execute browser ES modules")

sys.path[:0] = [str(REPO), str(REPO / "viewer")]

from image_to_3dlab import moves

READY = [{"id": "walk", "label": "Walk", "in_place": True, "take": 0},
         {"id": "walk_b", "label": "Walk B", "in_place": True, "take": 1},
         {"id": "punch", "label": "Hook", "speed": 1.3, "take": 0}]
RIGGED = {"kind": "character", "rigged": "animate/k/k_rigged.glb", "clips": []}


def _run(body: str, module: str = "moves.js"):
    url = (STUDIO / module).as_uri()
    program = (f"import * as m from {json.dumps(url)};\nconst O = {json.dumps(moves.options_payload())};\n"
               f"const READY = {json.dumps(READY)};\nconst RIGGED = {json.dumps(RIGGED)};\n{body}")
    result = subprocess.run([NODE, "--input-type=module", "--eval", program],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


def clip() -> bytes:
    rng = np.random.default_rng(0)
    quats = rng.normal(size=(30, 77, 4))
    quats /= np.linalg.norm(quats, axis=-1, keepdims=True)
    held = io.BytesIO()
    np.savez(held, quats=quats.astype(np.float16), joints0=np.zeros((77, 3), np.float32),
             hips=np.zeros((30, 3), np.float32), fps=np.float32(30))
    return held.getvalue()


@pytest.fixture
def yours(tmp_path):
    """Your moves exactly as the server lists them: two real imports, read back by the real lister."""
    moves.import_move(tmp_path, "spin.npz", clip(), name="Victory spin", licence="mine", in_place=True)
    moves.import_move(tmp_path, "found.npz", clip(), name="Found <b>clip</b>")
    return sorted(moves.list_moves(tmp_path), key=lambda move: move["label"], reverse=True)


CHIPS = r'<button class="chip" data-preset="([^"]+)" data-in-place="([01])" data-speed="([0-9.]+)" aria-pressed="(true|false)"'


@needs_node
def test_the_animate_step_shows_ready_made_moves_and_hides_your_moves_while_you_have_none():
    html = _run("""console.log(JSON.stringify(m.stepBody('animated', RIGGED, { presets: READY, yourMoves: [], moveImport: O })))""",
                "steps.js")
    assert re.findall(r'<h4 class="move-title">([^<]+)</h4>', html) == ["Ready-made moves"]
    assert "Your moves" not in html
    assert re.findall(CHIPS, html) == [("walk", "1", "1", "true"), ("punch", "0", "1.3", "false")]   # no second take
    assert 'data-run="animated" data-foot>Animate</button>' in html and "Add your own move" in html


@needs_node
def test_your_moves_get_their_own_list_under_the_ready_made_ones(yours):
    html = _run(f"""console.log(JSON.stringify(m.stepBody('animated', RIGGED,
        {{ presets: READY, yourMoves: {json.dumps(yours)}, moveImport: O }})))""", "steps.js")
    assert re.findall(r'<h4 class="move-title">([^<]+)</h4>', html) == ["Ready-made moves", "Your moves"]
    assert re.findall(r'role="group" aria-label="([^"]+)"', html) == ["Ready-made moves", "Your moves"]
    spin, found = yours
    assert re.findall(CHIPS, html) == [("walk", "1", "1", "true"), ("punch", "0", "1.3", "false"),
                                       (spin["id"], "1", "1", "false"), (found["id"], "0", "1", "false")]
    assert ">Victory spin</button>" in html
    assert "Found &lt;b&gt;clip&lt;/b&gt;" in html and "<b>clip" not in html          # a name is text, never markup
    assert 'data-tip="Licence: Your own work."' in html
    assert 'data-tip="Licence not checked. A character given this move is marked not checked too."' in html
    assert html.count('data-run="animated"') == 1 and html.count('data-k="speed"') == 1   # one set of controls


@needs_node
def test_a_move_the_character_already_has_is_ticked_in_either_list(yours):
    spin = yours[0]
    asset = {**RIGGED, "clips": [{"name": "walk"}, {"name": spin["id"]}]}
    html = _run(f"""console.log(JSON.stringify(m.stepBody('animated', {json.dumps(asset)},
        {{ presets: READY, yourMoves: {json.dumps(yours)}, moveImport: O }})))""", "steps.js")
    assert ">Walk ✓</button>" in html and ">Victory spin ✓</button>" in html and ">Hook</button>" in html
    assert 'data-tip="Licence: Your own work. Already made: making it again replaces it"' in html
    assert 'data-run="animated" data-foot>Add this move</button>' in html


@needs_node
def test_with_only_your_moves_the_first_of_them_starts_picked_and_with_none_the_step_says_so(yours):
    out = _run(f"""const Y = {json.dumps(yours)};
      const only = m.stepBody('animated', RIGGED, {{ presets: [], yourMoves: Y, moveImport: O }});
      console.log(JSON.stringify({{ only, none: m.stepBody('animated', RIGGED, {{ presets: [] }}),
        old: m.stepBody('animated', RIGGED, {{ presets: READY }}) }}))""", "steps.js")
    assert re.findall(r'<h4 class="move-title">([^<]+)</h4>', out["only"]) == ["Your moves"]
    assert [chip[3] for chip in re.findall(CHIPS, out["only"])] == ["true", "false"]
    assert 'data-k="inplace" checked' in out["only"]                       # the picked move's own default
    assert out["none"] == '<p class="hint">No preset moves are installed.</p>'
    # a page that was not told about your moves still draws the ready-made list, with no form
    assert "Ready-made moves" in out["old"] and "Add your own move" not in out["old"]


@needs_node
def test_the_form_says_what_to_bring_and_asks_for_the_licence_in_the_server_s_words():
    html = _run("console.log(JSON.stringify(m.moveImportHtml(O)))")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()
    assert text == ("Add your own move Move file A move clip from NVIDIA Kimodo (a .npz file), up to 60 seconds and 64 MB. "
                    "Name Licence Not checked Mine CC0 CC-BY (credit needed) "
                    "You are not sure. A character given this move is marked not checked too. "
                    "Where it's from The page you got it from, so its licence can be checked later. "
                    "Repeats a cycle, such as a walk or an idle. It is trimmed to one clean loop. "
                    "In place stays on the spot instead of moving forward. Add move")
    assert re.findall(r'<option value="([^"]+)" (selected)?', html) == [
        ("not-checked", "selected"), ("mine", ""), ("cc0", ""), ("cc-by", "")]
    assert 'accept=".npz"' in html and html.startswith('<details class="adv"') and " open" not in html.split(">")[0]
    assert "data-k=" not in html                                   # not a step setting: it has its own agent tool
    assert _run("console.log(JSON.stringify([m.moveImportHtml(null), m.moveImportHtml({ licences: [] })]))") == ["", ""]


@needs_node
def test_the_form_checks_the_file_and_sends_only_what_was_filled_in():
    out = _run("""const file = (name, size) => ({ name, size });
      console.log(JSON.stringify({
        none: m.moveFileProblem(null, O), wrong: m.moveFileProblem(file('walk.bvh', 10), O),
        big: m.moveFileProblem(file('walk.npz', 65 * 1024 * 1024), O), fine: m.moveFileProblem(file('Walk.NPZ', 10), O),
        bare: m.moveImportFields({ file: 'F' }),
        full: m.moveImportFields({ file: 'F', name: '  Spin ', licence: 'cc0', link: ' https://example.org/1 ', loop: true, inPlace: true }),
        hint: m.moveLicence(O, 'cc0'), start: m.moveLicence(O).id }))""")
    assert out["none"] == "Pick a move file first." and out["wrong"] == "Bring a move file (its name ends in .npz)."
    assert out["big"] == "That file is larger than 64 MB." and out["fine"] is None
    assert out["bare"] == [["file", "F"], ["loop", "false"], ["in_place", "false"]]
    assert out["full"] == [["file", "F"], ["name", "Spin"], ["licence", "cc0"], ["link", "https://example.org/1"],
                           ["loop", "true"], ["in_place", "true"]]
    assert out["hint"]["needsLink"] is True and "Say where it's from" in out["hint"]["hint"]
    assert out["start"] == "not-checked"


def test_the_form_s_fields_are_the_ones_the_server_reads():
    """Every field the page sends is one `autorig_api.import_upload` reads, by the same name."""
    import inspect

    import autorig_api
    reads = set(re.findall(r'text\("(\w+)"\)', inspect.getsource(autorig_api.import_upload))) | {"file"}
    source = (STUDIO / "moves.js").read_text(encoding="utf-8")
    sends = set(re.findall(r"\['(\w+)',", source[source.index("export function moveImportFields"):]))
    assert sends == {"file", "name", "licence", "link", "loop", "in_place"} and sends <= reads


@needs_node
def test_a_clip_s_name_reads_plainly_for_both_kinds_of_move():
    out = _run("""console.log(JSON.stringify(['run_b', 'strafe_left', 'victory-spin__20261211-101500',
      'walk__20261211-101500-2', 'idle', ''].map(m.clipName)))""")
    assert out == ["run b", "strafe left", "victory spin", "walk", "idle", ""]


@needs_node
def test_footsteps_name_your_move_without_its_stamp():
    out = _run("""console.log(JSON.stringify([m.foundTitle({ move: 'victory-spin__20261211-101500' }),
      m.foundTitle({ move: 'run_b' }), m.foundTitle({ label: 'Walk' }), m.foundTitle(null)]))""", "footsteps.js")
    assert out == ["Found in the victory spin", "Found in the run b", "Found in the walk", "Found in the move"]


def test_the_page_is_wired_to_the_lists_the_form_and_the_endpoint():
    steps = (STUDIO / "steps.js").read_text(encoding="utf-8")
    app = (STUDIO / "app.js").read_text(encoding="utf-8")
    css = (STUDIO / "studio.css").read_text(encoding="utf-8")
    assert "from './moves.js'" in steps and "postStart('/api/animate/moves/import'" in steps
    assert "ctx.onMoveAdded" in steps
    # the page reads both lists and the form's rules from the one answer the server gives
    assert "animate.your_moves" in app and "animate.move_import" in app
    assert "get yourMoves()" in app and "get moveImport()" in app and "onMoveAdded:" in app
    # clip names go through the one function, so a move of yours never shows its stamp
    assert "replace(/_/g, ' ')" not in app and app.count("clipName(") >= 4
    for rule in (".move-title", ".move-list", ".move-form"):
        assert rule in css, rule


def test_the_server_names_the_lists_as_the_page_does():
    import autorig_api
    source = (STUDIO / "moves.js").read_text(encoding="utf-8")
    assert f"move.list === '{moves.LIST_NAME}'" in source
    assert "'Ready-made moves'" in source and "'Your moves'" in source
    assert (autorig_api.READY_MADE, moves.LIST_NAME) == ("ready-made", "yours")
