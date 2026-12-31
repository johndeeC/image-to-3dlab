"""Copy a video in the studio (viewer/studio/copy-video.js and its hooks), run under Node against
the shipped files with the server's own answers as input; and the page wiring, read from the
files that ship."""

from __future__ import annotations

import html as html_text
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STUDIO = REPO / "viewer" / "studio"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is required to execute browser ES modules")

sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import actionmesh_api

from image_to_3dlab import provenance

LIMIT = provenance.ACTIONMESH_USE_LIMIT
FINISHED = {"kind": "model", "model": "pixal3d/k/k.glb", "finished": "finish/k/k_20k.glb", "clips": []}


def tool(monkeypatch, installed: bool = True, here: bool = True) -> dict:
    """What the server tells the page, from the real function."""
    monkeypatch.setattr(actionmesh_api, "missing",
                        lambda engine=actionmesh_api.ACTIONMESH, hub=None: [] if installed else ["the motion model (4.25 GB)"])
    monkeypatch.setattr(actionmesh_api, "supported", lambda: here)
    return actionmesh_api.defaults_payload()


def _run(body: str, told: dict | None = None, module: str = "copy-video.js"):
    url = (STUDIO / module).as_uri()
    program = (f"import * as m from {json.dumps(url)};\nconst T = {json.dumps(told)};\n"
               f"const FINISHED = {json.dumps(FINISHED)};\n{body}")
    result = subprocess.run([NODE, "--input-type=module", "--eval", program],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


def words_of(html: str) -> str:
    return html_text.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


@needs_node
def test_the_form_on_a_model_reads_in_plain_words_and_says_the_limit_before_the_button(monkeypatch):
    html = _run("console.log(JSON.stringify(m.copyVideoHtml(T, FINISHED)))", tool(monkeypatch))
    assert words_of(html) == (
        "Copy a video Makes a 3D model move the way the subject in a video moves. "
        "The model should be standing like the subject in the first frame of the part you pick. "
        "One made here from the same video is fine as it is. "
        "Drop a video here, or click to choose MP4, MOV, WEBM, up to 200 MB. Show all of one subject, the whole way through. "
        "Start (s) Length (s) Which part to copy: 1.5 to 10 seconds. "
        "Advanced Seed The same seed gives the same result. "
        f"{LIMIT} Copy the video Cancel")
    assert html.index("never for money") < html.index("Copy the video")     # seen before pressing
    assert 'accept=".mp4,.mov,.webm,video/mp4,video/quicktime,video/webm"' in html
    assert "ActionMesh" not in words_of(html) and "MLX" not in words_of(html)
    assert html.count("<details") == 2 and 'data-cv="seed"' in html.split("Advanced")[1]


@needs_node
def test_it_is_only_words_when_it_cannot_run_and_nothing_at_all_when_there_is_no_model(monkeypatch):
    missing = _run("console.log(JSON.stringify(m.copyVideoHtml(T, FINISHED)))", tool(monkeypatch, installed=False))
    assert "Copy a video is not installed. Setup has it: 5.35 GB in all." in words_of(missing) and LIMIT in words_of(missing)
    assert 'href="./setup.html"' in missing and 'data-cv="go"' not in missing and 'type="file"' not in missing
    elsewhere = _run("console.log(JSON.stringify(m.copyVideoHtml(T, FINISHED)))", tool(monkeypatch, here=False))
    assert "Copy a video runs on Apple Silicon Macs only for now." in words_of(elsewhere) and 'data-cv="go"' not in elsewhere
    told = tool(monkeypatch)
    out = _run("""console.log(JSON.stringify([m.copyVideoHtml(null, FINISHED), m.copyVideoHtml(T, { kind: 'picture', picture: 'a.png' }),
      m.copyVideoHtml(T, { ...FINISHED, kind: 'prop set' }), m.copyVideoModel(FINISHED), m.copyVideoModel({ model: 'm.glb' })]))""", told)
    assert out == ["", "", "", "finish/k/k_20k.glb", "m.glb"]


@needs_node
def test_a_video_is_refused_in_the_browser_before_it_is_sent(monkeypatch):
    out = _run("""console.log(JSON.stringify([m.videoFileProblem(null, T), m.videoFileProblem({ name: 'a.gif', size: 5 }, T),
      m.videoFileProblem({ name: 'a.MOV', size: 5 }, T), m.videoFileProblem({ name: 'a.mp4', size: 201 * 1024 * 1024 }, T)]))""",
               tool(monkeypatch))
    assert out == ["Pick a video first: MP4, MOV, WEBM.", "Pick an MP4, MOV or WEBM video.", "",
                   "That video is over 200 MB. Cut it shorter first."]


@needs_node
def test_blank_boxes_are_left_for_the_server_to_choose():
    out = _run("""console.log(JSON.stringify([
      m.copyVideoRequest({ video: 'videos/uploads/a.mp4', start: '', seconds: '', seed: '' }, 'finish/k.glb'),
      m.copyVideoRequest({ video: 'v.mp4', start: '1.5', seconds: '3', seed: '7.9' }, 'm.glb'),
      m.partRequest({ video: 'v.mp4', start: 'abc' })]))""")
    assert out == [{"model": "finish/k.glb", "video": "videos/uploads/a.mp4"},
                   {"model": "m.glb", "video": "v.mp4", "start": 1.5, "seconds": 3, "seed": 7},
                   {"video": "v.mp4"}]


@needs_node
def test_the_part_and_the_estimate_are_said_from_the_server_s_own_answer(tmp_path):
    sys.path.insert(0, str(REPO / "tests"))
    from video_fixtures import blob_video

    output = tmp_path / "output"
    (output / "videos" / "uploads").mkdir(parents=True)
    blob_video(output / "videos" / "uploads" / "hop.mp4", seconds=3)
    plan = actionmesh_api.plan(output, {"video": "videos/uploads/hop.mp4", "start": 0.5})
    said = _run(f"console.log(JSON.stringify([m.partWords({json.dumps(plan)}), m.partWords(null), "
                "m.copyVideoProgress({ event: { message: 'Copying the movement: part 2 of 3' }, percent: 61.4 }), "
                "m.copyVideoProgress({ event: {} })]))")
    assert said[0] == f"Copies 2.5 s from 0.5 s of a 3 s video. {plan['estimate']}" and "M3 Max" in said[0]
    assert said[1:] == ["", "Copying the movement: part 2 of 3 · 61%", "Working…"]


@needs_node
def test_from_a_video_is_a_plan_the_studio_s_own_run_takes(monkeypatch):
    told = tool(monkeypatch)
    out = _run("""const plan = m.fromVideoPlan({ video: 'videos/uploads/hop.mp4', name: 'Hop', start: '0.5', seconds: '', seed: '',
        engine: 'pixal3d', want: 'character' });
      console.log(JSON.stringify({ plan, html: m.fromVideoHtml(T, [{ id: 'pixal3d', label: 'Pixal3D' }]),
        none: m.fromVideoHtml(T, []), steps: m.FROM_VIDEO_STEPS }))""", told)
    assert out["steps"] == ["frame", "model", "finished", "copied"] and out["plan"]["steps"] == out["steps"]
    assert out["plan"]["videoSettings"] == {"video": "videos/uploads/hop.mp4", "start": 0.5}
    assert out["plan"]["copySettings"] == {"video": "videos/uploads/hop.mp4", "start": 0.5}
    assert _run("console.log(JSON.stringify(m.fromVideoPlan({ video: 'v.mp4', want: 'prop' }).finishSettings))") == {}   # never tilted out of its pose
    assert out["plan"]["engine"] == "pixal3d" and out["plan"]["finishSettings"] == {"height_m": 1.8}
    who = _run("""const plan = m.fromVideoPlan({ video: 'v.mp4', start: '1', person: 2, engine: 'pixal3d' });
      console.log(JSON.stringify([plan.videoSettings, plan.copySettings]))""")
    assert who == [{"video": "v.mp4", "start": 1, "person": 2}, {"video": "v.mp4", "start": 1, "person": 2}]   # the model and the move: the same person
    words = words_of(out["html"])
    assert words.startswith("Create Start from a video Builds the 3D model from the first frame of the part you pick, so it "
                            "starts in the right pose, then makes it copy the video. Arms, legs and tail should be "
                            "clear of each other there: parts that touch are built joined, and stretch when they part. "
                            "If a hand touches the body, you are offered a better moment to build from.")
    assert "What is it? Kind A character A prop 3D engine Best detail" in words     # the engine by the name Create uses
    assert "Builds the model from one frame of the video." in words
    assert words.endswith(f"{LIMIT} Back Make it")                                  # the limit sits beside the button
    assert "No 3D engine is installed yet." in words_of(out["none"]) and 'data-cv="go"' not in out["none"]


@needs_node
def test_the_plan_form_and_the_step_names_carry_it():
    out = _run("""const form = m.planForm({ steps: ['frame', 'model', 'finished', 'copied'], description: 'Hop',
        videoSettings: { video: 'v.mp4', start: 1 }, copySettings: { video: 'v.mp4', start: 1, seed: 3 } });
      console.log(JSON.stringify({ video: form.get('video_settings'), copy: form.get('copy_settings'), steps: form.get('steps'),
        plain: m.planForm({ steps: ['model'] }).get('video_settings') }))""", module="create.js")
    assert json.loads(out["video"]) == {"video": "v.mp4", "start": 1}
    assert json.loads(out["copy"]) == {"video": "v.mp4", "start": 1, "seed": 3} and out["plain"] is None
    labels = _run("console.log(JSON.stringify(m.STEP_LABELS))", module="plan.js")
    assert labels["frame"] == "Video frame" and labels["copied"] == "Copy a video"
    # the server's keys are the ones the form sends
    import activity_api
    assert set(json.loads(out["copy"])) <= set(activity_api.COPY_KEYS) and set(json.loads(out["video"])) <= set(activity_api.VIDEO_KEYS)


@needs_node
def test_the_steps_panel_offers_it_under_rig_and_says_the_limit_beside_a_copied_model(monkeypatch):
    told = tool(monkeypatch)
    out = _run("""const ctx = { engines: [], presets: [], yourMoves: [], copyVideo: T };
      const copied = { ...FINISHED, kind: 'character', rigged: 'animate/k/k_rigged.glb', fits_moves: false, copied_video: true,
        use_limit: T.use_limit, clips: [{ name: 'kangaroo-hop', file: 'animate/k/k_kangaroo-hop.glb' }] };
      console.log(JSON.stringify({ rig: m.stepBody('rigged', FINISHED, ctx), again: m.stepBody('rigged', copied, ctx),
        animated: m.stepBody('animated', copied, ctx), none: m.stepBody('rigged', FINISHED, { ...ctx, copyVideo: null }),
        plain: m.stepBody('animated', { ...copied, copied_video: false }, ctx) }))""", told, module="steps.js")
    assert 'data-cv="form"' in out["rig"] and out["rig"].index("Yes, rig it") < out["rig"].index('data-cv="form"')
    assert 'data-cv="form"' in out["again"] and "Re-rig" in out["again"]
    assert 'data-cv="form"' not in out["none"]
    said = words_of(out["animated"])
    assert said == ("This model copies a video: “kangaroo hop”. It moves by many loose joints, not a skeleton: ready-made "
                    f"moves cannot be played on it. Save as takes it. {LIMIT}")
    assert "Preset moves are for humanoids only" in out["plain"] and LIMIT not in out["plain"]


@needs_node
def test_picking_a_video_sends_it_checks_it_and_says_what_is_wrong_before_anything_runs(monkeypatch):
    told = tool(monkeypatch)
    out = _run("""
      const el = (extra = {}) => ({ value: '', textContent: '', hidden: false, disabled: false, files: [], ...extra });
      const parts = { file: el(), start: el(), seconds: el(), seed: el(), say: el(), go: el(), cancel: el({ hidden: true }), picked: el(), drop: el(), clear: el(),
        who: el({ querySelectorAll: () => [], querySelector: () => null }) };
      const form = { querySelector: (sel) => parts[sel.match(/data-cv="(\\w+)"/)[1]] };
      const card = { querySelector: (sel) => (sel.includes('"form"') ? form : null) };
      const sent = [];
      let answer = { ok: true, body: { video: 'videos/uploads/hop__1.mp4', seconds: 3 } };
      const fetchImpl = async (url, init) => {
        sent.push([url, init.body instanceof FormData ? 'file' : JSON.parse(init.body || 'null')]);
        if (url.endsWith('/upload')) return { ok: answer.ok, status: 422, statusText: 'x', json: async () => answer.body };
        if (url.endsWith('/check')) return { ok: true, json: async () => ({ start: 0, seconds: 3, video: { seconds: 3 }, estimate: 'About 2 minutes on an M3 Max.' }) };
        if (url.endsWith('/api/copy-video')) return { ok: true, json: async () => ({ job_id: 'j', status_url: '/api/animate/j/status' }) };
        return { ok: true, json: async () => ({}) };
      };
      const done = [], busy = [];
      const ctx = { copyVideo: T, onBusy: (on) => busy.push(on), onDone: async (...a) => done.push(a) };
      const follow = (url, { onUpdate }) => { onUpdate({ event: { message: 'Copying the movement' }, percent: 50 });
        return { done: Promise.resolve({ status: 'done', made: { clip: 'hop' } }) }; };
      m.wireCopyVideo(card, FINISHED, ctx, { fetchImpl, follow });
      const said = [];
      await parts.go.onclick(); said.push(parts.say.textContent);            // nothing picked
      parts.file.files = [{ name: 'notes.txt', size: 4 }];
      await parts.file.onchange(); said.push(parts.say.textContent);        // not a video: never sent
      answer = { ok: false, body: { error: 'That file is not a video we can read. Pick an MP4, MOV or WEBM.' } };
      parts.file.files = [{ name: 'fake.mp4', size: 4 }];
      await parts.file.onchange(); said.push(parts.say.textContent);        // the server looked and said no
      await parts.go.onclick(); const before = sent.length;
      answer = { ok: true, body: { video: 'videos/uploads/hop__1.mp4', seconds: 3 } };
      parts.file.files = [{ name: 'hop.mp4', size: 4 }];
      await parts.file.onchange(); said.push(parts.say.textContent);        // the part and the estimate
      parts.seed.value = '9';
      await parts.go.onclick();
      console.log(JSON.stringify({ said, sent, before, done, busy, after: parts.say.textContent }))""", told)
    assert out["said"] == ["Pick a video first: MP4, MOV, WEBM.", "Pick an MP4, MOV or WEBM video.",
                           "That file is not a video we can read. Pick an MP4, MOV or WEBM.",
                           "Copies 3 s of a 3 s video. About 2 minutes on an M3 Max."]
    urls = [url for url, _ in out["sent"]]
    assert urls == ["/api/copy-video/upload", "/api/copy-video/upload", "/api/copy-video/check", "/api/copy-video"]
    assert out["before"] == 1                                                # a refused video never started a copy
    assert out["sent"][2][1] == {"model": "finish/k/k_20k.glb", "video": "videos/uploads/hop__1.mp4"}
    assert out["sent"][3][1] == {"model": "finish/k/k_20k.glb", "video": "videos/uploads/hop__1.mp4", "seed": 9}
    assert out["done"] == [["animated", {"preset": "hop"}]] and out["busy"] == [True, False]
    assert out["after"] == "Copying the movement · 50%"


def test_the_page_is_wired_with_few_lines_and_asks_the_server_for_the_words():
    app = (STUDIO / "app.js").read_text(encoding="utf-8")
    assert "/api/copy-video/defaults" in app and "get copyVideo()" in app and "openFromVideo(" in app
    create = (STUDIO / "create.js").read_text(encoding="utf-8")
    assert ">A video</button>" in create and "onFromVideo = null" in create           # a fourth "Start from"
    assert "place === 'asset' && !current?.copied_video ? viewer.currentClip()" in app     # no Footsteps: it has no feet to find
    steps = (STUDIO / "steps.js").read_text(encoding="utf-8")
    assert "copyVideoHtml(ctx.copyVideo, asset)" in steps and "wireCopyVideo(card, asset, ctx)" in steps
    module = (STUDIO / "copy-video.js").read_text(encoding="utf-8")
    # the licence words live on the server; the page never carries its own copy to drift
    assert "never for money" not in module and "tool.use_limit" in module
    assert "asset.copied_video ? 'Loose joints, from a video'" in app                  # the Rig step does not call it a skeleton
    assert len([line for line in app.splitlines() if "copyVideo" in line or "openFromVideo" in line]) <= 6


@needs_node
def test_starting_from_a_video_waits_its_turn_and_can_go_back(monkeypatch):
    """The handle Create's page holds: Back returns to Create, and while something else is being
    made the button is held and the page says what."""
    out = _run("""
      const nodes = {};
      const node = (key) => (nodes[key] ||= { key, value: '', textContent: '', hidden: key === 'busy', disabled: false, files: [] });
      const sheet = { set innerHTML(html) { this.html = html; }, querySelector: (sel) => (sel === 'form' ? node('form') : node(sel.match(/data-cv="(\\w+)"/)[1])) };
      globalThis.document = { createElement: () => sheet };
      let back = 0; const added = [];
      const handle = m.openFromVideo({ stage: { appendChild: (el) => added.push(el) }, tool: T, engines: [{ id: 'pixal3d', label: 'Pixal3D' }],
        onStart() {}, onBack: () => { back += 1; } });
      nodes.back.onclick();
      handle.setBusy('Knight'); const held = [nodes.go.disabled, nodes.busy.hidden, nodes.busy.textContent];
      handle.setBusy(null); const free = [nodes.go.disabled, nodes.busy.hidden];
      console.log(JSON.stringify({ back, added: added.length, held, free, picture: handle.canUseLibraryPicture() }))""", tool(monkeypatch))
    assert out == {"back": 1, "added": 1, "picture": False, "free": [False, True],
                   "held": [True, False, "“Knight” is being made. One thing at a time: you can start this when it is done."]}


# ----------------------------------------------------------------------------- more than one person

PEOPLE = [{"number": 1, "where": "on the left", "box": [0.1, 0.1, 0.3, 0.9], "picture": "data:image/jpeg;base64,AAAA"},
          {"number": 2, "where": "on the right", "box": [0.6, 0.1, 0.8, 0.9], "picture": "data:image/jpeg;base64,BBBB"}]


@needs_node
def test_who_should_it_copy_is_real_radio_buttons_with_a_picture_each():
    out = _run(f"""const people = {json.dumps(PEOPLE)};
      console.log(JSON.stringify({{ two: m.peopleHtml(people, 2, 'g1'), one: m.peopleHtml(people.slice(0, 1), null), none: m.peopleHtml([], null),
        missing: m.peopleHtml(undefined, null) }}))""")
    assert out["one"] == "" and out["none"] == "" and out["missing"] == ""               # nothing to choose: nothing shown
    html = out["two"]
    assert words_of(html) == ("Who should it copy? 1, on the left 2, on the right "
                              "It follows one person. What they hold in a hand is left out.")
    assert html.count('type="radio"') == 2 and html.count('name="g1"') == 2 and "<fieldset" in html and "<legend>" in html
    assert 'value="2" checked' in html and 'value="1" checked' not in html
    assert html.count("<label") == 2 and 'src="data:image/jpeg;base64,AAAA"' in html and html.count('alt=""') == 2
    css = (STUDIO / "studio.css").read_text(encoding="utf-8")
    block = css[css.index(".who-pick {"):css.index(".extra {")]
    assert ".who-one:has(:focus-visible) { outline: 2px solid var(--focus)" in block     # the keyboard's place is seen
    assert ".who-one:has(:checked)" in block and "flex-wrap: wrap" in block               # the pick is seen; it wraps on a phone
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", block)                          # the studio's own colours only


@needs_node
def test_a_pick_is_kept_only_while_it_still_makes_sense():
    out = _run(f"""const people = {json.dumps(PEOPLE)};
      const before = {{ start: 0, people }};
      console.log(JSON.stringify([
        m.keptPerson(2, before, {{ start: 0, people }}),               // only the length changed
        m.keptPerson(2, before, {{ start: 1.5, people }}),             // another first frame: they may have changed sides
        m.keptPerson(2, before, {{ start: 0, people: people.slice(0, 1) }}),
        m.keptPerson(2, null, {{ start: 0, people }}),
        m.keptPerson(null, before, {{ start: 0, people }}),
        m.personProblem({{ people }}, null), m.personProblem({{ people }}, 1), m.personProblem({{ people: people.slice(0, 1) }}, null),
        m.personProblem(null, null),
        m.partRequest({{ video: 'v.mp4', person: 2 }}), m.partRequest({{ video: 'v.mp4', person: null }}),
        m.copyVideoRequest({{ video: 'v.mp4', person: '1' }}, 'm.glb')]))""")
    assert out[:5] == [2, None, None, None, None]
    assert out[5:9] == ["There are 2 people in the video. Pick who it should copy.", "", "", ""]
    assert out[9:] == [{"video": "v.mp4", "person": 2}, {"video": "v.mp4"}, {"model": "m.glb", "video": "v.mp4", "person": 1}]


@needs_node
def test_with_two_people_the_button_says_what_is_missing_then_sends_the_pick(monkeypatch):
    told = tool(monkeypatch)
    out = _run(f"""const people = {json.dumps(PEOPLE)};
      const el = (extra = {{}}) => ({{ value: '', textContent: '', hidden: false, disabled: false, files: [], ...extra }});
      let radios = [];
      const who = el({{ innerHTML: '', focused: 0,
        querySelectorAll: () => (radios = [...who.innerHTML.matchAll(/type="radio"[^>]*value="(\\d)"/g)].map((hit) => ({{ value: hit[1] }}))),
        querySelector: () => ({{ focus: () => {{ who.focused += 1; }} }}) }});
      const parts = {{ file: el(), start: el(), seconds: el(), seed: el(), say: el(), go: el(), cancel: el({{ hidden: true }}), picked: el(), drop: el(), clear: el(), who }};
      const form = {{ querySelector: (sel) => parts[sel.match(/data-cv="(\\w+)"/)[1]] }};
      const card = {{ querySelector: (sel) => (sel.includes('"form"') ? form : null) }};
      const sent = [];
      let shown = people;
      const fetchImpl = async (url, init) => {{
        sent.push([url, init.body instanceof FormData ? 'file' : JSON.parse(init.body || 'null')]);
        if (url.endsWith('/upload')) return {{ ok: true, json: async () => ({{ video: 'videos/uploads/two__1.mp4', seconds: 8 }}) }};
        if (url.endsWith('/check')) return {{ ok: true, json: async () => ({{ start: Number(parts.start.value) || 0, seconds: 4, video: {{ seconds: 8 }}, estimate: 'About 1 minute.', people: shown }}) }};
        return {{ ok: true, json: async () => ({{ job_id: 'j', status_url: '/api/animate/j/status' }}) }};
      }};
      const follow = () => ({{ done: Promise.resolve({{ status: 'done', made: {{ clip: 'two' }} }}) }});
      m.wireCopyVideo(card, FINISHED, {{ copyVideo: T, onDone: async () => {{}} }}, {{ fetchImpl, follow }});
      const said = [];
      parts.file.files = [{{ name: 'two.mp4', size: 4 }}];
      await parts.file.onchange(); said.push(parts.say.textContent);
      const drawn = who.innerHTML;
      await parts.go.onclick(); said.push(parts.say.textContent);          // nobody picked: it says so and starts nothing
      const startedEarly = sent.some(([url]) => url.endsWith('/api/copy-video'));
      radios[1].onchange(); said.push(parts.say.textContent);              // picked the one on the right
      parts.seconds.value = '6'; await parts.start.onchange();             // only the length changed: the pick stays
      const kept = who.innerHTML.includes('value="2" checked');
      parts.start.value = '2'; await parts.start.onchange(); said.push(parts.say.textContent);   // another first frame: asked again
      const cleared = !who.innerHTML.includes('checked');
      radios[0].onchange();
      shown = people.slice(0, 1); parts.start.value = '3'; await parts.start.onchange();         // one person left: no question
      const gone = who.innerHTML;
      shown = people; parts.start.value = '0'; await parts.start.onchange();
      radios[1].onchange(); await parts.go.onclick();
      console.log(JSON.stringify({{ said, drawn, startedEarly, kept, cleared, gone, focused: who.focused, sent }}))""", told)
    need = "There are 2 people in the video. Pick who it should copy."
    assert out["said"] == [f"Copies 4 s of a 8 s video. About 1 minute. {need}", f"Copies 4 s of a 8 s video. About 1 minute. {need}",
                           "Copies 4 s of a 8 s video. About 1 minute.", f"Copies 4 s from 2 s of a 8 s video. About 1 minute. {need}"]
    assert "Who should it copy?" in out["drawn"] and out["drawn"].count('type="radio"') == 2
    assert out["startedEarly"] is False and out["focused"] == 1          # the keyboard is put on the choice
    assert out["kept"] is True and out["cleared"] is True and out["gone"] == ""
    checks = [body for url, body in out["sent"] if url.endswith("/check")]
    assert all("person" not in body for body in checks)                  # it looks afresh each time; the pick goes with the start
    assert out["sent"][-1] == ["/api/copy-video", {"model": "finish/k/k_20k.glb", "video": "videos/uploads/two__1.mp4", "start": 0, "seconds": 6, "person": 2}]


# ----------------------------------------------------------------------------- a clear moment

CLEAR = {"start": 0, "hands_over_body": True, "pose_at": 2.1,
         "words": "A hand overlaps the body at the start, so it may stretch when it moves away. Both hands are clear at 2.1 s."}


@needs_node
def test_a_clear_moment_is_one_line_and_one_button_and_only_words_when_there_is_none():
    out = _run(f"""const told = {json.dumps(CLEAR)}, people = {json.dumps(PEOPLE)};
      console.log(JSON.stringify({{ offer: m.clearMomentHtml(told), taken: m.takenMomentHtml(2.1),
        none: m.clearMomentHtml({{ ...told, pose_at: null }}), clear: m.clearMomentHtml({{ words: null, pose_at: null }}), looking: m.clearMomentHtml(null),
        odd: m.clearMomentHtml({{ words: '<img src=x>', pose_at: null }}),
        wants: [m.wantsClearMoment({{ people, hands_over_body: [2] }}, null), m.wantsClearMoment({{ people, hands_over_body: [2] }}, 1),
          m.wantsClearMoment({{ people, hands_over_body: [2] }}, 2), m.wantsClearMoment({{ people: people.slice(0, 1), hands_over_body: [1] }}, null),
          m.wantsClearMoment({{ people: [] }}, null), m.wantsClearMoment(null, null)] }}))""")
    assert words_of(out["offer"]) == CLEAR["words"] + " Build the model from 2.1 s"
    assert out["offer"].count('<button type="button"') == 1
    assert words_of(out["taken"]) == ("The 3D model will be built from 2.1 s. The whole part is still copied, from its start. "
                                      "Build it from the start instead")
    assert "<button" not in out["none"] and words_of(out["none"]) == CLEAR["words"] and out["clear"] == ""
    assert words_of(out["looking"]) == "A hand overlaps the body at the start. Looking for a better moment to build from…"
    assert "<img" not in out["odd"]
    assert out["wants"] == [False, False, True, True, False, False]


@needs_node
def test_taking_the_moment_leaves_the_part_alone_can_be_undone_and_never_blocks(monkeypatch):
    out = _run(f"""const people = {json.dumps(PEOPLE)}, told = {json.dumps(CLEAR)};
      const el = (extra = {{}}) => ({{ value: '', textContent: '', innerHTML: '', files: [], focus() {{}}, ...extra }});
      let radios = [], buttons = {{}}, focused = 0;
      const who = el({{ querySelectorAll: () => (radios = [...who.innerHTML.matchAll(/type="radio"[^>]*value="(\\d)"/g)].map((hit) => ({{ value: hit[1] }}))),
        querySelector: () => null }});
      const clear = el({{ querySelector: (sel) => {{
        if (sel === 'button') return {{ focus() {{ focused += 1; }} }};
        const key = sel.match(/data-cv="(\\w+)"/)[1];
        return clear.innerHTML.includes(`data-cv="${{key}}"`) ? (buttons[key] = {{}}) : null;
      }} }});
      const parts = {{ file: el(), start: el(), seconds: el(), seed: el(), say: el(), picked: el(), drop: el(), clear, who }};
      const root = {{ querySelector: (sel) => parts[sel.match(/data-cv="(\\w+)"/)[1]] }};
      const sent = []; let hold = null, broken = false;
      const fetchImpl = async (url, init) => {{
        const body = init.body instanceof FormData ? 'file' : JSON.parse(init.body || 'null');
        sent.push([url, body]);
        if (url.endsWith('/upload')) return {{ ok: true, json: async () => ({{ video: 'v.mp4', seconds: 6 }}) }};
        if (url.endsWith('/clear-moment')) {{
          if (hold) await hold;
          return {{ ok: !broken, status: 500, statusText: 'x', json: async () => told }};
        }}
        const start = Number(parts.start.value) || 0;
        return {{ ok: true, json: async () => ({{ start, seconds: 4, video: {{ seconds: 6 }}, estimate: body.pose_at ? 'LONGER.' : 'E.', people, hands_over_body: start ? [] : [1] }}) }};
      }};
      const settle = () => new Promise((done) => setTimeout(done, 5));
      const looks = () => sent.filter(([url]) => url.endsWith('/clear-moment')).length;
      const part = m.wirePart(root, T, {{ fetchImpl }});
      parts.file.files = [{{ name: 'two.mp4', size: 4 }}];
      await parts.file.onchange(); await settle(); const unpicked = [looks(), clear.innerHTML];     // nobody picked yet: nothing to look for
      radios[1].onchange(); await settle(); const other = [looks(), clear.innerHTML];                // the other one's hands are clear
      radios[0].onchange(); const during = [clear.innerHTML, part.ready()]; await settle();          // looking: it can start all the same
      const offered = [clear.innerHTML, part.ready(), parts.say.textContent];
      await buttons.take.onclick(); await settle();
      const taken = [clear.innerHTML, part.ready(), parts.say.textContent, focused];
      await buttons.untake.onclick(); await settle();
      const undone = [clear.innerHTML, part.ready(), parts.say.textContent];
      // picking the other person, or another part, drops what was taken: it was for this one
      await buttons.take.onclick(); await settle(); radios[1].onchange(); await settle(); const swapped = [clear.innerHTML, part.ready()];
      radios[0].onchange(); await settle(); await buttons.take.onclick(); parts.start.value = '3'; await parts.start.onchange(); radios[0].onchange(); await settle();
      const moved = [clear.innerHTML, part.ready()];
      // an answer that comes back after the part has changed is dropped
      parts.start.value = ''; await parts.start.onchange(); await settle();
      let release; hold = new Promise((go) => {{ release = go; }});
      radios[0].onchange(); parts.start.value = '3'; await parts.start.onchange(); release(); await settle(); hold = null;
      const late = clear.innerHTML;
      // a look that fails says nothing and stops nothing
      broken = true; parts.start.value = ''; await parts.start.onchange(); radios[0].onchange(); await settle();
      const failed = [clear.innerHTML, part.ready()];
      console.log(JSON.stringify({{ unpicked, other, during, offered, taken, undone, swapped, moved, late, failed,
        asked: sent.find(([url]) => url.endsWith('/clear-moment'))[1] }}))""", tool(monkeypatch))
    assert out["unpicked"] == [0, ""] and out["other"] == [0, ""]
    assert "Looking for a better moment" in out["during"][0] and out["during"][1]["person"] == 1
    assert "Build the model from 2.1 s" in out["offered"][0] and out["offered"][1]["poseAt"] is None
    assert out["asked"] == {"video": "v.mp4", "person": 1}
    html, ready, said, focused = out["taken"]
    assert "will be built from 2.1 s" in html and focused == 1                # the keyboard stays where it was
    assert ready["poseAt"] == 2.1 and ready["start"] == "" and ready["person"] == 1        # the part is as they set it
    assert "LONGER." in said and "LONGER." not in out["offered"][2]                       # the estimate follows
    assert "Build the model from 2.1 s" in out["undone"][0] and out["undone"][1]["poseAt"] is None and "LONGER." not in out["undone"][2]
    assert out["swapped"][0] == "" and out["swapped"][1]["poseAt"] is None
    assert out["moved"][0] == "" and out["moved"][1]["poseAt"] is None
    assert out["late"] == "" and out["failed"][0] == "" and out["failed"][1]["person"] == 1


@needs_node
def test_the_moment_goes_with_the_picture_and_the_copy_and_the_server_keeps_it():
    import activity_api

    out = _run("""const plan = m.fromVideoPlan({ video: 'v.mp4', start: '1', seconds: '3', person: 2, poseAt: 2.5, engine: 'pixal3d' });
      console.log(JSON.stringify([plan.videoSettings, plan.copySettings]))""")
    assert out == [{"video": "v.mp4", "start": 1, "person": 2, "pose_at": 2.5},
                   {"video": "v.mp4", "start": 1, "seconds": 3, "person": 2, "pose_at": 2.5}]
    assert set(out[0]) <= set(activity_api.VIDEO_KEYS) and set(out[1]) <= set(activity_api.COPY_KEYS)
