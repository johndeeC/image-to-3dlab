""""Describe a move" in the Animate step (viewer/studio/moves.js and steps.js), run under Node
against the shipped files, with the server's own answers as input; and the page wiring, read
from the files that ship."""

from __future__ import annotations

import html as html_text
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

import moves_api

from image_to_3dlab import moves

READY = [{"id": "walk", "label": "Walk", "in_place": True, "take": 0}]
RIGGED = {"kind": "character", "rigged": "animate/k/k_rigged.glb", "clips": []}


def maker(monkeypatch, installed: bool = True) -> dict:
    """What the server tells the page, from the real function."""
    monkeypatch.setattr(moves_api, "missing",
                        lambda engine=moves_api.KIMODO, hub=None: [] if installed else ["the move model (1.13 GB)"])
    return moves_api.defaults_payload()


def _run(body: str, told: dict, module: str = "moves.js"):
    url = (STUDIO / module).as_uri()
    program = (f"import * as m from {json.dumps(url)};\nconst M = {json.dumps(told)};\n"
               f"const READY = {json.dumps(READY)};\nconst RIGGED = {json.dumps(RIGGED)};\n{body}")
    result = subprocess.run([NODE, "--input-type=module", "--eval", program],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


def words_of(html: str) -> str:
    """The words a person reads, without the markup."""
    return html_text.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


@needs_node
def test_the_form_reads_in_the_studios_words(monkeypatch):
    html = _run("console.log(JSON.stringify(m.moveMakerHtml(M)))", maker(monkeypatch))
    assert words_of(html) == (
        "Describe a move Who does what, in plain words. It makes people moving: a wave, a jump, a sword swing. "
        "Length 4 s "
        "Repeats Loops round and round, like a walk. Leave off for a one-off like a jump. "
        "In place Stays on the spot instead of moving forward. "
        "Tries 1 2 3 4 Each try is saved as its own move in Your moves. "
        "Make move Cancel")
    assert 'aria-label="Describe a move"' in html and 'placeholder="a person waves hello with the right hand"' in html
    assert 'maxlength="300"' in html
    assert re.search(r'<input type="range" data-mm="seconds" min="1" max="10" step="0.5" value="4">', html)
    assert re.findall(r'<option value="(\d)" (selected)?', html) == [("1", "selected"), ("2", ""), ("3", ""), ("4", "")]
    assert html.startswith('<details class="adv"') and " open" not in html.split(">")[0]      # closed until asked for
    assert 'data-mm="cancel" hidden' in html
    assert "data-k=" not in html                                   # not a step setting: it has its own agent tool
    # nothing a person should not have to read
    for word in ("Kimodo", "Llama", "diffusion", "prompt", "seed", "steps", "MPS", "tensor"):
        assert word not in words_of(html), word


@needs_node
def test_not_installed_it_says_so_with_the_sizes_and_only_points_at_setup(monkeypatch):
    html = _run("console.log(JSON.stringify(m.moveMakerHtml(M)))", maker(monkeypatch, installed=False))
    assert words_of(html) == (
        "Describe a move The move maker is not installed. Setup has it: 17.5 GB in all, and its text reader "
        "(Meta Llama 3, 16.1 GB) needs Meta's go-ahead on your Hugging Face account first. Open Setup")
    assert '<a class="ghost" href="./setup.html">Open Setup</a>' in html
    # no way to make, and no way to download, from here
    assert "<button" not in html and "<textarea" not in html and "download" not in html.lower()


@needs_node
def test_a_page_not_told_about_the_move_maker_draws_no_form(monkeypatch):
    out = _run("""console.log(JSON.stringify([m.moveMakerHtml(null), m.moveMakerHtml({}), m.moveMakerHtml(undefined)]))""",
               maker(monkeypatch))
    assert out == ["", "", ""]


@needs_node
def test_the_form_sits_in_the_animate_step_between_the_lists_and_your_own_clip(monkeypatch):
    told = maker(monkeypatch)
    out = _run(f"""const O = {json.dumps(moves.options_payload())};
      const full = m.stepBody('animated', RIGGED, {{ presets: READY, yourMoves: [], moveImport: O, moveMaker: M }});
      const old = m.stepBody('animated', RIGGED, {{ presets: READY, yourMoves: [], moveImport: O }});
      console.log(JSON.stringify({{ full, old }}))""", told, "steps.js")
    full = out["full"]
    order = [full.index("Ready-made moves"), full.index("<summary>Advanced</summary>"),
             full.index("<summary>Describe a move</summary>"), full.index("<summary>Add your own move</summary>"),
             full.index('data-run="animated"')]
    assert order == sorted(order)
    assert "Describe a move" not in out["old"] and "Add your own move" in out["old"]


@needs_node
def test_the_form_checks_the_words_and_sends_the_servers_own_names(monkeypatch):
    told = maker(monkeypatch)
    out = _run("""console.log(JSON.stringify({
        none: m.moveMakerProblem({ words: '   ' }, M), long: m.moveMakerProblem({ words: 'x'.repeat(301) }, M),
        fine: m.moveMakerProblem({ words: 'a person waves' }, M),
        sent: m.moveMakerRequest({ words: '  a person   waves\\n hello ', seconds: '3.5', repeats: true, inPlace: false, tries: '2' }),
        bare: m.moveMakerRequest({ words: 'a person jumps', seconds: 4, tries: 1 }),
        lengths: [1, 2.5, '10'].map(m.moveSeconds) }))""", told)
    assert out["none"] == "Describe the move first." and out["fine"] is None
    assert out["long"] == "That description is longer than 300 characters."
    assert out["sent"] == {"description": "a person waves hello", "seconds": 3.5, "tries": 2, "repeats": True,
                           "in_place": False}
    assert out["bare"] == {"description": "a person jumps", "seconds": 4, "tries": 1, "repeats": False,
                           "in_place": False}
    assert out["lengths"] == ["1 s", "2.5 s", "10 s"]
    # what the page sends is a request the server takes, as it is
    for sent in (out["sent"], out["bare"]):
        request = moves_api.clean_request(sent)
        assert request["prompt"] == sent["description"] and request["seconds"] == sent["seconds"]
        assert request["repeats"] is sent["repeats"] and request["tries"] == sent["tries"]


def test_every_name_the_page_sends_is_one_the_server_reads():
    import inspect

    source = (STUDIO / "moves.js").read_text(encoding="utf-8")
    body = source[source.index("export function moveMakerRequest"):]
    body = body[body.index("return {"):body.index("};")]
    sends = set(re.findall(r"\b(\w+): ", body))
    reads = set(re.findall(r'raw(?:\.get\(|, )"(\w+)"', inspect.getsource(moves_api.clean_request)))
    assert sends == {"description", "seconds", "tries", "repeats", "in_place"} and sends <= reads


@needs_node
def test_progress_and_the_end_read_from_the_jobs_own_events(monkeypatch):
    told = maker(monkeypatch)
    events = [moves_api.progress_of({"event": "loading"}, 2),
              moves_api.progress_of({"event": "step", "number": 2, "step": 50, "total": 100}, 2)]
    done = {"status": "done", "moves": [{"id": "wave__20261211-131430", "label": "Wave"}, {"id": "wave-2__20261211-131435"}]}
    out = _run(f"""const E = {json.dumps(events)};
      console.log(JSON.stringify({{
        lines: E.map((event) => m.moveMakerProgress({{ event, percent: event.overall_pct }})),
        end: m.moveMakerProgress({{ event: {{ message: 'Made 2 moves. They are in Your moves.' }}, percent: 100 }}),
        blank: m.moveMakerProgress({{}}), made: m.madeMove({json.dumps(done)}),
        nothing: [m.madeMove({{ status: 'error', moves: [] }}), m.madeMove(null)] }}))""", told)
    assert out["lines"] == ["Loading the move maker · 2%", "Making try 2 of 2 · 77%"]
    assert out["end"] == "Made 2 moves. They are in Your moves." and out["blank"] == "Working…"
    assert out["made"]["id"] == "wave__20261211-131430" and out["nothing"] == [None, None]


@needs_node
def test_a_made_move_shows_in_your_moves_and_says_its_licence_on_hover(tmp_path, monkeypatch):
    """From the real library to the real chip: a move saved the way the runner saves it."""
    turns = np.tile(np.eye(3, dtype=np.float32), (30, moves.JOINTS, 1, 1))
    request = moves_api.clean_request({"description": "a person waves hello", "seconds": 1, "seed": 3})
    moves.write_move(tmp_path, moves.pack_clip(turns, np.zeros((30, moves.JOINTS, 3), np.float32)),
                     label=request["label"], description=request["prompt"], seed=3,
                     licences=[moves_api.move_licence()], source=moves_api.SOURCE, tool=moves_api.STUDIO_TOOL,
                     engine=moves_api.engine_block(), extra=moves_api.record_extra(moves_api.KIMODO, request, 1, "mps"))
    yours = moves.list_moves(tmp_path)
    html = _run(f"""const lists = m.moveLists(READY, {json.dumps(yours)});
      console.log(JSON.stringify(m.moveListsHtml(lists)))""", maker(monkeypatch))
    assert re.findall(r'<h4 class="move-title">([^<]+)</h4>', html) == ["Ready-made moves", "Your moves"]
    chip = re.search(r'<button class="chip" data-preset="waves-hello__[^"]+"[^>]*>([^<]+)</button>', html)
    assert chip and chip[1] == "Waves hello"
    # the studio's own hover text (`data-tip`, drawn by studio.css), not the browser's `title`
    assert ('data-tip="Licence: NVIDIA Open Model License (move model) + Meta Llama 3 Community License '
            '(text reader)."') in chip[0]
    assert "not checked" not in chip[0].lower()
    css = (STUDIO / "studio.css").read_text(encoding="utf-8")
    assert "[data-tip]:hover::after" in css and "content: attr(data-tip)" in css


# The page's own wiring (steps.js `wireStep`), run under Node with stand-ins for the few page
# parts it touches: the form's controls, and `fetch`. What the server answers is scripted.
WIRING = """
const el = (more = {}) => ({ value: '', checked: false, hidden: false, textContent: '', disabled: false, ...more });
const parts = { words: el(), seconds: el({ value: '4' }), 'seconds-out': el(), repeats: el(), inplace: el(),
  tries: el({ value: '1' }), say: el(), make: el(), cancel: el({ hidden: true }) };
const form = { querySelector: (s) => parts[/data-mm="([^"]+)"/.exec(s)?.[1]] ?? null };
const card = { querySelector: (s) => (s === '[data-mm="form"]' ? form : null), querySelectorAll: () => [], dataset: {} };
const calls = [], seen = { busy: [], added: [], says: [] };
let polls = 0;
const answer = (status, body) => ({ ok: status < 400, status, statusText: 'refused', json: async () => body });
globalThis.fetch = async (url, options = {}) => {
  calls.push([options.method || 'GET', url, options.body ? JSON.parse(options.body) : null]);
  if (url === '/api/moves') return answer(...START);
  if (url.endsWith('/status')) { polls += 1; seen.says.push(parts.say.textContent); return answer(200, STATUSES[Math.min(polls, STATUSES.length) - 1]); }
  return answer(202, {});
};
const ctx = { moveMaker: M, onBusy: (on) => seen.busy.push(on), onMoveAdded: async (made) => { seen.added.push(made); } };
m.wireStep(card, 'animated', RIGGED, ctx);
"""


def wired(monkeypatch, start, statuses, steps: str):
    return _run(f"const START = {json.dumps(start)}, STATUSES = {json.dumps(statuses)};\n{WIRING}\n{steps}\n"
                "console.log(JSON.stringify({ calls, seen, say: parts.say.textContent, makeOff: parts.make.disabled, "
                "cancelHidden: parts.cancel.hidden, out: parts['seconds-out'].textContent }))",
                maker(monkeypatch), "steps.js")


@needs_node
def test_pressing_make_move_sends_it_follows_it_and_shows_the_new_move(monkeypatch):
    made = [{"id": "waves__20261211-131430", "label": "Waves"}, {"id": "waves-2__20261211-131435", "label": "Waves 2"}]
    running = {"status": "running", "last_event": moves_api.progress_of({"event": "loading"}, 2), "log_tail": ""}
    done = {"status": "done", "moves": made, "log_tail": "",
            "last_event": {"phase": "done", "overall_pct": 100, "message": moves_api.made_words(made)}}
    out = wired(monkeypatch, [202, {"job_id": "j1", "status_url": "/api/animate/j1/status"}], [running, done], """
      await parts.make.onclick();                       // nothing typed yet
      const empty = parts.say.textContent, sentEmpty = calls.length;
      parts.words.value = '  a person   waves '; parts.seconds.value = '3'; parts.tries.value = '2'; parts.repeats.checked = true;
      parts.seconds.oninput();
      await parts.make.onclick();
      seen.empty = empty; seen.sentEmpty = sentEmpty;""")
    seen = out["seen"]
    assert seen["empty"] == "Describe the move first." and seen["sentEmpty"] == 0          # nothing was sent
    assert out["calls"][0] == ["POST", "/api/moves", {"description": "a person waves", "seconds": 3, "tries": 2,
                                                      "repeats": True, "in_place": False}]
    assert [call[1] for call in out["calls"][1:]] == ["/api/animate/j1/status"] * 2
    assert seen["says"] == ["Starting…", "Loading the move maker · 2%"]                    # what was on screen at each look
    assert seen["busy"] == [True, False] and seen["added"] == [made[0]]                    # the page then shows it, picked
    assert out["out"] == "3 s"


@needs_node
def test_a_refusal_or_a_failed_job_is_said_in_words_and_the_form_comes_back(monkeypatch):
    missing = ("the move maker is not set up yet. Missing: the move model (1.13 GB). Open Setup to download it "
               "(17.5 GB in all).")
    out = wired(monkeypatch, [503, {"error": missing, "needs_setup": True}], [],
                "parts.words.value = 'a person waves'; await parts.make.onclick();")
    assert out["say"] == "T" + missing[1:] and out["makeOff"] is False and out["cancelHidden"] is True
    assert out["seen"]["busy"] == [True, False] and out["seen"]["added"] == []
    assert [call[1] for call in out["calls"]] == ["/api/moves"]                             # and nothing else: no download
    failed = {"status": "error", "moves": [], "log_tail": "Traceback",
              "last_event": {"phase": "error", "message": "RuntimeError: MPS backend out of memory"}}
    out = wired(monkeypatch, [202, {"job_id": "j1", "status_url": "/api/animate/j1/status"}], [failed],
                "parts.words.value = 'a person waves'; await parts.make.onclick();")
    assert "ran out of memory" in out["say"] and out["makeOff"] is False and out["seen"]["added"] == []


@needs_node
def test_cancel_stops_the_animate_job_and_a_move_already_saved_is_still_shown(monkeypatch):
    saved = [{"id": "waves__20261211-131430", "label": "Waves"}]
    running = {"status": "running", "last_event": moves_api.progress_of({"event": "loading"}, 2), "log_tail": ""}
    cancelled = {"status": "cancelled", "moves": saved, "log_tail": "", "last_event": {"phase": "error", "message": "Cancelled"}}
    out = wired(monkeypatch, [202, {"job_id": "j1", "status_url": "/api/animate/j1/status"}], [running, cancelled], """
      parts.words.value = 'a person waves';
      const going = parts.make.onclick();
      while (!parts.cancel.onclick) await new Promise((r) => setTimeout(r, 5));
      const shown = parts.cancel.hidden;
      parts.cancel.onclick();
      await going;
      seen.shown = shown;""")
    assert out["seen"]["shown"] is False                                                    # Cancel appears once it runs
    assert ["POST", "/api/animate/j1/cancel", None] in out["calls"]
    assert out["seen"]["added"] == [saved[0]] and out["seen"]["busy"] == [True, False]


def test_the_page_is_wired_to_the_form_the_job_and_the_lists():
    steps = (STUDIO / "steps.js").read_text(encoding="utf-8")
    app = (STUDIO / "app.js").read_text(encoding="utf-8")
    assert "moveMakerHtml(ctx.moveMaker)" in steps and "wireMoveMaker(card, ctx);" in steps
    assert "postStart('/api/moves', JSON.stringify(moveMakerRequest(asked)))" in steps
    # a move being made is followed and cancelled as the Animate job it is
    assert "followJob(statusUrlFor('animate', start)" in steps and "`/api/animate/${start.job_id}/cancel`" in steps
    assert "await ctx.onMoveAdded?.(made)" in steps                # the page then shows it, picked
    assert "animate.move_maker" in app and "get moveMaker()" in app
    # the page never starts a download: Setup is one link away and nothing more
    maker_code = steps[steps.index("function wireMoveMaker"):steps.index("/** Wire a step card's controls.")]
    assert "/api/setup" not in maker_code and "download" not in maker_code


def test_the_words_on_the_form_are_the_servers(monkeypatch):
    told = maker(monkeypatch)
    source = (STUDIO / "moves.js").read_text(encoding="utf-8")
    form = source[source.index("export function moveMakerHtml"):]
    # labels and hints come from the server's answer, so the studio, agents and the terminal agree
    assert "maker.repeats.label" in form and "maker.repeats.hint" in form
    assert "maker.in_place.label" in form and "maker.in_place.hint" in form and "maker.not_installed" in form
    assert told["repeats"]["label"] == "Repeats" and told["in_place"]["label"] == "In place"
    # ...and the terminal's --help says the same two hints
    runner = (REPO / "scripts" / "moves_generate.py").read_text(encoding="utf-8")
    assert "help=moves_api.REPEATS_HINT" in runner and "help=moves_api.IN_PLACE_HINT" in runner
