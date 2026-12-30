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
    words = words_of(out["html"])
    assert words.startswith("Create Start from a video Builds the 3D model from the first frame of the part you pick, so it "
                            "starts in the right pose, then makes it copy the video. Start where arms, legs and tail are "
                            "clear of each other: parts that touch in that frame are built joined, and stretch when they part.")
    assert "What is it? Kind A character A prop 3D engine Best detail" in words     # the engine by the name Create uses
    assert "Builds the model from the first frame." in words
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
    assert labels["frame"] == "First frame" and labels["copied"] == "Copy a video"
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
      const parts = { file: el(), start: el(), seconds: el(), seed: el(), say: el(), go: el(), cancel: el({ hidden: true }), picked: el(), drop: el() };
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
