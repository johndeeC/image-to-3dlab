"""The Helper machine words on screen (viewer/studio/helpers.js), run under Node against the
shipped file, with what the server really answers as input; and the page wiring, read from
the files that ship."""

from __future__ import annotations

import html as html_text
import json
import re
import shutil
import subprocess
from pathlib import Path

import helper_api
import pytest

from image_to_3dlab.helper_jobs import Board

REPO = Path(__file__).resolve().parents[1]
STUDIO = REPO / "viewer" / "studio"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is required to execute browser ES modules")
LABELS = {"flux": "FLUX.2 [klein] 4B", "flux-light": "FLUX.2 [klein] 4B Light"}


def _run(body: str, module: str = "helpers.js", **given):
    url = (STUDIO / module).as_uri()
    consts = "".join(f"const {name} = {json.dumps(value)};\n" for name, value in given.items())
    result = subprocess.run([NODE, "--input-type=module", "--eval", f"import * as m from {json.dumps(url)};\n{consts}{body}"],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


def words_of(html: str) -> str:
    """The words a person reads, without the markup."""
    return html_text.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


def told(tmp_path, *, listening: bool = True, helpers=()):
    """What GET /api/helpers answers, from the real functions."""
    board = Board(tmp_path / ".helpers.json")
    the = helper_api.HelperListener(board, port=0, environ={"I3D_HELPER_HOST": "127.0.0.1"})
    for name, state in helpers:
        public, _key = board.add(name)
        if state != "waiting":
            board.pair(public["id"], pair=True, name=name, platform="nvidia", system="windows", engines=["flux", "test"])
        if state == "away":
            board.helpers[public["id"]].last_heard = None
    answer = helper_api.payload(the)
    if listening:
        answer |= {"listening": True, "address": "http://192.168.1.84:8778"}
    return answer


# --------------------------------------------------------------------------- Setup & Status
@needs_node
def test_the_card_when_nothing_listens(tmp_path):
    html = _run("console.log(JSON.stringify(m.helperCardHtml(T)))", T=told(tmp_path, listening=False))
    assert words_of(html) == (
        "○ Helper machine Off "
        "A second computer on your Wi-Fi that does jobs for this studio. "
        "Listen for helpers Lets a paired helper ask this Mac for work. Off: nothing listens. "
        "On plain Wi-Fi, the prompts and pictures sent to a helper are signed but not hidden: "
        "others on the network could read them.")
    assert "data-helper-add" not in html, "no helper can be added while nothing listens"
    assert re.search(r'<input type="checkbox" data-helper-listen\s*>', html), "the switch is off"


@needs_node
def test_the_card_with_the_switch_on_and_helpers_in_each_state(tmp_path):
    answer = told(tmp_path, helpers=[("Den PC", "connected"), ("Loft PC", "away"), ("New helper", "waiting")])
    html = _run("console.log(JSON.stringify(m.helperCardHtml(T, {labels: L})))", T=answer, L=LABELS)
    assert words_of(html) == (
        "● Helper machine Listening on http://192.168.1.84:8778 Add a helper "
        "A second computer on your Wi-Fi that does jobs for this studio. "
        "Listen for helpers Lets a paired helper ask this Mac for work. Off: nothing listens. "
        "On plain Wi-Fi, the prompts and pictures sent to a helper are signed but not hidden: "
        "others on the network could read them. "
        "● Den PC Connected · draws with FLUX.2 [klein] 4B Test Forget this helper "
        "○ Loft PC Not connected. On that computer, run: lab helper Test Forget this helper "
        "○ New helper Waiting for its key to be typed in Forget this helper "
        "Test Sends a small file there and back. Forget this helper Its key stops working at once.")
    assert html.count('title="Sends a small file there and back."') == 2      # no Test for one not yet paired
    assert html.count('title="Its key stops working at once."') == 3
    assert re.search(r'data-helper-listen checked', html)
    assert [m for m in re.findall(r'data-helper="([0-9a-f]{16})"', html)] == [h["id"] for h in answer["helpers"]]


@needs_node
def test_the_one_time_key_is_shown_only_in_the_answer_to_add(tmp_path):
    answer = told(tmp_path, helpers=[("New helper", "waiting")])
    added = {"id": answer["helpers"][0]["id"], "address": "http://192.168.1.84:8778", "key": "01234-56789-ABCDE-FGHJK-MNPQRS"}
    html = _run("console.log(JSON.stringify(m.helperCardHtml(T, {added: A})))", T=answer, A=added)
    assert ("On the helper, run lab helper pair and type these in: Address http://192.168.1.84:8778 "
            "One-time key 01234-56789-ABCDE-FGHJK-MNPQRS "
            "Shown once. It stops working in 10 minutes if nobody types it in.") in words_of(html)
    again = _run("console.log(JSON.stringify(m.helperCardHtml(T)))", T=answer)
    assert "One-time key" not in again and "01234" not in again and "key" not in json.dumps(answer)


@needs_node
def test_the_last_result_and_a_refusal_are_said_on_the_card(tmp_path):
    answer = told(tmp_path, helpers=[("Den PC", "connected")])
    html = _run("console.log(JSON.stringify(m.helperCardHtml(T, {note: 'Sent 64 KB to Den PC and back in 0.2 s.'})))", T=answer)
    assert words_of(html).endswith("Sent 64 KB to Den PC and back in 0.2 s.")
    refused = {**told(tmp_path, listening=False), "error": "Helpers are only listened for on this Mac's home Wi-Fi "
               "address (like 192.168.1.20), not on 8.8.8.8."}
    assert words_of(_run("console.log(JSON.stringify(m.helperCardHtml(T)))", T=refused)).endswith("not on 8.8.8.8.")


@needs_node
def test_a_helpers_name_cannot_inject_markup(tmp_path):
    answer = told(tmp_path, helpers=[("Den PC", "connected")])
    answer["helpers"][0]["name"] = '<img src=x onerror="alert(1)">'     # the server strips these; the page escapes anyway
    for body in ("m.helperCardHtml(T)", "m.runOnField(m.pairedHelpers(T), 'mac')", "m.lostHelperButtons(T.helpers[0].name)"):
        html = _run(f"console.log(JSON.stringify({body}))", T=answer)
        assert "<img" not in html and "&lt;img" in html, body


@needs_node
def test_a_busy_helper_and_one_with_no_picture_engine_say_so():
    out = _run("""console.log(JSON.stringify([
      m.helperState({paired: true, state: 'connected', busy: true, engines: ['flux', 'test']}, L),
      m.helperState({paired: true, state: 'connected', busy: false, engines: ['test']}, L),
      m.helperState({paired: true, state: 'connected', busy: false, engines: ['flux', 'flux-light']}, {}),
    ]))""", L=LABELS)
    assert out == ["Connected · busy · draws with FLUX.2 [klein] 4B",
                   "Connected · no picture engine installed there yet",
                   "Connected · draws with flux, flux-light"]


# --------------------------------------------------------------------------- Create: Run on
@needs_node
def test_run_on_is_only_there_once_a_helper_is_paired(tmp_path):
    none = told(tmp_path, helpers=[("New helper", "waiting")])
    assert _run("console.log(JSON.stringify(m.runOnField(m.pairedHelpers(T), 'mac')))", T=none) == ""
    assert _run("console.log(JSON.stringify(m.runOnField(m.pairedHelpers(null), 'mac')))") == ""
    one = told(tmp_path / "b", helpers=[("Den PC", "connected"), ("New helper", "waiting")])
    html = _run("console.log(JSON.stringify(m.runOnField(m.pairedHelpers(T), 'mac')))", T=one)
    assert words_of(html) == ("Run on This Mac Den PC Whichever is free Where the picture is drawn. A helper sends it "
                              "back signed, but on plain Wi-Fi others on the network could read it.")
    helper = one["helpers"][0]["id"]
    assert re.findall(r'<option value="([^"]+)" (selected)?', html) == [("mac", "selected"), (helper, ""), ("any", "")]
    picked = _run(f"console.log(JSON.stringify(m.runOnField(m.pairedHelpers(T), {json.dumps(helper)}, 'This computer')))", T=one)
    assert re.findall(r'<option value="([^"]+)" (selected)?', picked) == [("mac", ""), (helper, "selected"), ("any", "")]
    assert "This computer" in picked and "This Mac" not in picked


@needs_node
def test_this_machine_is_called_a_mac_only_when_it_is_one():
    assert _run("console.log(JSON.stringify(['apple-silicon', 'nvidia', 'amd', 'other'].map(m.hereWords)))") == [
        "This Mac", "This computer", "This computer", "This computer"]


@needs_node
def test_the_choice_falls_back_to_this_machine_when_its_helper_is_gone():
    helpers = [{"id": "aaaa", "name": "Den PC", "engines": ["flux-light"]}]
    out = _run("""console.log(JSON.stringify([
      m.runOnChoice(H, 'aaaa'), m.runOnChoice(H, 'any'), m.runOnChoice(H, 'mac'), m.runOnChoice(H, 'gone'),
      m.runOnChoice([], 'any'), m.runOnChoice([], 'aaaa'),
      m.runOnNote(H, 'aaaa'), m.runOnNote(H, 'any'), m.runOnNote(H, 'mac'), m.runOnNote([], 'any'),
    ]))""", H=helpers)
    assert out == ["aaaa", "any", "mac", "mac", "mac", "mac",
                   "run on Den PC", "run on whichever is free", "run on this machine", "run on this machine"]


@needs_node
def test_a_helper_without_this_machines_engine_draws_with_its_own():
    helpers = [{"id": "aaaa", "name": "Den PC", "engines": ["flux-light", "test"]}]
    out = _run("""console.log(JSON.stringify([
      m.pictureEngineFor('aaaa', 'flux', H), m.pictureEngineFor('aaaa', 'flux-light', H),
      m.pictureEngineFor('mac', 'flux', H), m.pictureEngineFor('any', 'flux', H), m.pictureEngineFor(null, 'qwen', []),
    ]))""", H=helpers)
    assert out == [None, "flux-light", "flux", "flux", "qwen"]


@needs_node
def test_the_plan_carries_run_on_only_for_a_helper():
    body = """
      const fields = (plan) => Object.fromEntries([...m.planForm(plan).entries()].filter(([k]) => k === 'run_on' || k === 'picture_engine'));
      console.log(JSON.stringify([
        fields({steps: ['picture'], description: 'a barrel', runOn: 'aaaa', pictureEngine: 'flux'}),
        fields({steps: ['picture'], description: 'a barrel', runOn: 'any'}),
        fields({steps: ['picture'], description: 'a barrel', runOn: null, pictureEngine: 'flux'}),
      ]));"""
    assert _run(body, module="create.js") == [{"run_on": "aaaa", "picture_engine": "flux"}, {"run_on": "any"},
                                              {"picture_engine": "flux"}]


# --------------------------------------------------------------------------- a lost helper: the studio asks
@needs_node
def test_a_lost_helper_gets_two_buttons_and_no_automatic_rerun():
    html = _run("console.log(JSON.stringify(m.lostHelperButtons('Den PC')))")
    assert words_of(html) == "Try again on Den PC Run on this Mac"
    assert re.findall(r'data-lost="(\w+)"', html) == ["again", "here"]
    assert words_of(_run("console.log(JSON.stringify(m.lostHelperButtons('Den PC', 'This computer')))")) == (
        "Try again on Den PC Run on this computer")


@needs_node
def test_a_run_that_lost_its_helper_tells_the_card_which():
    body = """
      const lost = {status: 'error', done: [], current: 'picture', error: 'Lost touch with Den PC. Nothing was saved.',
                    full_log: '', lost_helper: 'Den PC'};
      const plain = {status: 'error', done: [], current: 'picture', error: 'x', full_log: ''};
      console.log(JSON.stringify([m.chainEvents(null, lost), m.chainEvents(null, plain)]));"""
    lost, plain = _run(body, module="create.js")
    assert lost == [["fail", "picture", "Lost touch with Den PC. Nothing was saved.", "", "Den PC"]]
    assert plain == [["fail", "picture", "x", "", None]]


@needs_node
def test_what_a_helper_says_is_not_reworded_on_the_page():
    messages = ["Lost touch with Den PC. Nothing was saved.", "Den PC could not do it: sd-cli exited with code 1: out of memory",
                "Den PC is not connected. On that computer, run: lab helper", "Den PC is busy with another job.",
                "Den PC does not have FLUX.2 [klein] 4B installed. Install it there, on that computer's own Setup page."]
    assert _run("console.log(JSON.stringify(M.map((text) => m.plainError(text))))", module="jobs.js", M=messages) == messages


def test_the_page_and_the_server_keep_the_same_helper_words():
    import activity_api

    page = re.search(r"const HELPER_WORDS = /(.+)/;", (STUDIO / "jobs.js").read_text(encoding="utf-8"))[1]
    assert page == activity_api.HELPER_WORDS.pattern


# --------------------------------------------------------------------------- the wiring, from the files that ship
def test_the_pages_use_the_shared_words_and_the_studios_routes():
    setup = (STUDIO / "setup.js").read_text(encoding="utf-8")
    assert "import { helperCardHtml } from './helpers.js';" in setup
    for route in ("'/api/helpers'", "'/api/helpers/listen'", "'/api/helpers/add'", "/test`", "/forget`"):
        assert route in setup, route
    assert "localStorage" not in setup[setup.index("async function helperCard()"):setup.index("/* Blender is the one requirement")], \
        "the one-time key is never stored by the page"
    create = (STUDIO / "create.js").read_text(encoding="utf-8")
    assert "runOnField(helpers, runOnChoice(helpers, state.runOn), here)" in create
    assert "form.append('run_on', plan.runOn)" in create
    app = (STUDIO / "app.js").read_text(encoding="utf-8")
    assert "helpers = pairedHelpers(catalog?.helpers)" in app and "lostHelperButtons(run.lostHelper, here)" in app
    assert "[data-lost]" in app
    css = (STUDIO / "setup.css").read_text(encoding="utf-8")
    assert ".setup-helper-list" in css and ".setup-helper-switch" in css
