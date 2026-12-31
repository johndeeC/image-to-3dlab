"""The canvas's Video and Copy a video boxes (viewer/graph_api.py, viewer/activity_api.py,
viewer/studio/canvas.js): how a line with them is planned, checked and run."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import actionmesh_api
import activity_api as aa
import graph_api as ga
import pytest
from test_viewer_graph_api import RECIPES, graph, node

from image_to_3dlab import provenance

REPO = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
VIDEO = "videos/uploads/hop__1a2b3c4d.mp4"
LINE = graph(
    [node("v1", "video", file=VIDEO, start=0.5, seconds=3), node("m1", "model", engine="pixal3d"),
     node("f1", "finish"), node("c1", "copyvideo"), node("s1", "saveas", format="fbx_unreal")],
    [("v1", "m1"), ("m1", "f1"), ("f1", "c1"), ("c1", "s1")], name="Hop")


# ---------------------------------------------------------------- the tables
def test_the_two_boxes_take_and_make_what_the_brief_says():
    assert ga.LABELS["video"] == "Video" and ga.LABELS["copyvideo"] == "Copy a video"
    assert ga.TAKES["video"] == () and ga.MAKES["video"] == "picture" and "video" in ga.ROOTS
    assert ga.TAKES["copyvideo"] == ("model", "finished") and ga.MAKES["copyvideo"] == "animated"
    assert "animated" in ga.TAKES["saveas"] and "animated" in ga.TAKES["export"]
    assert ga.STEP["video"] == "frame" and ga.STEP["copyvideo"] == "copied"
    assert aa.KIND["frame"] == "tool" and aa.KIND["copied"] == "animate"
    assert aa.STEP_MADE["frame"] == "picture" and aa.STEP_MADE["copied"] == "animated"
    assert aa.LABELS["copied"] == actionmesh_api.NAME and {"frame", "copied"} <= set(aa.STEPS)
    assert "frame" in aa.SIDE_STEPS and "copied" not in aa.SIDE_STEPS        # the copy is a big model: never beside one


def test_the_box_s_limits_are_the_engine_s():
    engine = actionmesh_api.ACTIONMESH
    assert ga.VIDEO_SECONDS == (engine.min_seconds, engine.max_seconds) and ga.MAX_SEED == engine.max_seed
    kept = ga.clean_settings("copyvideo", {"file": VIDEO, "start": 2, "seconds": 4, "seed": 7, "other": 1})
    assert kept == {"file": VIDEO, "start": 2.0, "seconds": 4.0, "seed": 7}
    assert ga.clean_settings("video", {"file": "../etc/passwd", "seconds": 60, "start": -1, "goal": "prop"}) == {"goal": "prop"}


def test_agents_are_told_the_boxes_and_the_limit():
    told = ga.box_types()
    assert told["types"]["video"]["makes"] == "picture" and told["types"]["copyvideo"]["takes"] == ["model", "finished"]
    assert told["types"]["copyvideo"]["settings"] == {"file": "path", "start": {"float": [0.0, 3600.0]},
                                                      "seconds": {"float": [1.5, 10.0]}, "person": {"int": [1, 4]},
                                                      "seed": {"int": [0, 2**31 - 1]}}
    assert told["types"]["video"]["settings"]["person"] == {"int": [1, 4]}
    notes = " ".join(told["notes"])
    assert "two or more people" in notes and "Ask the user who; never pick for them." in notes
    assert provenance.ACTIONMESH_USE_LIMIT in notes and "standing like the first frame" in notes
    assert "picture, asset or video box" in notes


# ---------------------------------------------------------------- graph -> stages (pure)
def test_video_to_model_to_finish_to_copy_works_with_nothing_else_to_set():
    plan = ga.plan_graph(LINE, RECIPES)
    assert len(plan.stages) == 1
    stage = plan.stages[0]
    assert stage.steps == ["frame", "model", "finished", "copied", "export"]
    assert stage.video_settings == {"video": VIDEO, "start": 0.5}
    # the Copy box has no video of its own: it copies the Video box's, part and all
    assert stage.copy_settings == {"video": VIDEO, "start": 0.5, "seconds": 3.0}
    assert stage.tool_settings == {"export": {"format": "fbx_unreal"}} and stage.want == "character"
    lines = ga.describe_plan(plan)
    assert lines[0] == "Run 1: Video → 3D model → Finish → Copy a video → Save as"
    assert lines[-1] == f"Copy a video: {provenance.ACTIONMESH_USE_LIMIT}"      # said before the run


def test_a_prop_built_from_a_video_is_not_stood_upright_unless_asked():
    """Standing it upright would tilt it out of the pose the video starts in."""
    def finish_of(**box):
        line = graph([node("v1", "video", file=VIDEO, goal="prop"), node("m1", "model", engine="pixal3d"), node("f1", "finish", **box),
                      node("c1", "copyvideo")], [("v1", "m1"), ("m1", "f1"), ("f1", "c1")])
        return ga.plan_graph(line, RECIPES).stages[0].finish_settings
    assert finish_of() == {} and finish_of(upright=True) == {"upright": True}


def test_a_video_picked_on_the_copy_box_wins_with_its_own_part():
    own = graph([node("a1", "asset", file="finish/k/knight.glb"),
                 node("c1", "copyvideo", file="videos/uploads/dance__00000000.mov", start=2, seconds=5, seed=9)],
                [("a1", "c1")])
    stage = ga.plan_graph(own, RECIPES).stages[0]
    assert stage.steps == ["copied"] and stage.made == {"model": "finish/k/knight.glb"}
    assert stage.copy_settings == {"video": "videos/uploads/dance__00000000.mov", "start": 2.0, "seconds": 5.0, "seed": 9}
    both = json.loads(json.dumps(LINE))
    both["nodes"][3]["settings"] = {"file": "videos/uploads/other__00000000.mp4"}
    assert ga.plan_graph(both, RECIPES).stages[0].copy_settings == {"video": "videos/uploads/other__00000000.mp4"}


def test_the_person_picked_on_the_video_box_goes_to_the_first_frame_and_to_the_copy():
    line = json.loads(json.dumps(LINE))
    line["nodes"][0]["settings"]["person"] = 2
    stage = ga.plan_graph(line, RECIPES).stages[0]
    assert stage.video_settings["person"] == 2 and stage.copy_settings["person"] == 2
    assert ga.VIDEO_PERSON == (1, actionmesh_api.video_people.MOST)
    assert ga.clean_settings("video", {"file": VIDEO, "person": 9}) == {"file": VIDEO}          # nobody is number 9
    own = graph([node("a1", "asset", file="finish/k/knight.glb"), node("c1", "copyvideo", file=VIDEO, person=1)], [("a1", "c1")])
    assert ga.plan_graph(own, RECIPES).stages[0].copy_settings == {"video": VIDEO, "person": 1}


def test_the_check_says_clearly_when_there_is_no_video_to_be_found():
    words = "Copy a video: there is no video to copy. Pick one on this box, or start its line with a Video box."
    for start in (node("a1", "asset", file="finish/k/knight.glb"), node("a1", "picture", prompt="a knight")):
        nodes = [start, node("c1", "copyvideo")] if start["type"] == "asset" else \
            [start, node("m1", "model", engine="pixal3d"), node("c1", "copyvideo")]
        edges = [("a1", "c1")] if start["type"] == "asset" else [("a1", "m1"), ("m1", "c1")]
        with pytest.raises(ValueError) as refused:
            ga.plan_graph(graph(nodes, edges), RECIPES)
        assert str(refused.value) == words
    with pytest.raises(ValueError, match="^Video: pick a video.$"):
        ga.plan_graph(graph([node("v1", "video")], []), RECIPES)


def test_it_takes_a_model_or_a_finished_model_and_nothing_that_already_moves():
    rigged = graph([node("a1", "asset", file="finish/k/knight.glb"), node("r1", "rig"), node("c1", "copyvideo", file=VIDEO)],
                   [("a1", "r1"), ("r1", "c1")])
    with pytest.raises(ValueError, match="Copy a video takes a 3D model or a game-ready model, and Rig makes a rigged model"):
        ga.plan_graph(rigged, RECIPES)
    moved = graph([node("a1", "asset", file="finish/k/knight.glb"), node("c1", "copyvideo", file=VIDEO), node("m1", "move", move="walk")],
                  [("a1", "c1"), ("c1", "m1")])
    with pytest.raises(ValueError, match="Move takes a rigged model, and Copy a video makes a moving model"):
        ga.plan_graph(moved, RECIPES)
    with pytest.raises(ValueError, match="Video takes no line in"):
        ga.plan_graph(graph([node("p1", "picture", prompt="x"), node("v1", "video", file=VIDEO)], [("p1", "v1")]), RECIPES)


def test_a_video_s_picture_feeds_whatever_a_picture_feeds():
    cut = graph([node("v1", "video", file=VIDEO), node("b1", "back"), node("m1", "model", engine="pixal3d"), node("r1", "repaint")],
                [("v1", "b1"), ("b1", "m1"), ("m1", "r1")])
    assert ga.plan_graph(cut, RECIPES).stages[0].steps == ["frame", "back", "model", "repaint"]


def test_one_box_runs_from_what_the_boxes_above_it_made(tmp_path):
    results = {"v1": [{"status": "done", "file": "images/hop__frame__1/hop__frame__1.png"}],
               "m1": [{"status": "done", "file": "pixal3d/m/m.glb"}], "f1": [{"status": "done", "file": "finish/f/f_20k.glb"}]}
    plan = ga.plan_from(LINE, "c1", "only", results, RECIPES)
    stage = plan.stages[0]
    assert stage.steps == ["copied"] and stage.copy_settings["video"] == VIDEO
    # the Video box hands on the picture it made, never the video file itself
    assert stage.seeds == [{"made": {"picture": "images/hop__frame__1/hop__frame__1.png", "model": "pixal3d/m/m.glb",
                                     "finished": "finish/f/f_20k.glb"}, "label": None}]
    with pytest.raises(ValueError, match="Run Video first: it has made nothing yet"):
        ga.plan_from(LINE, "m1", "only", {}, RECIPES)
    assert "copyvideo" in ga.REMAKE                                          # with no seed set, another run is another try


# ---------------------------------------------------------------- running it
class Jobs:
    """The studio's job endpoints, answering at once, keeping what each was sent."""

    def __init__(self, output: Path):
        self.output, self.sent, self.jobs = output, [], {}

    def __call__(self, method, path, body, content_type, headers=None):
        if method == "POST":
            kind = {"/api/tool/frame": "frame", "/api/generate": "model", "/api/finish": "finished",
                    "/api/copy-video": "copied", "/api/tool/export": "export"}[path]
            self.sent.append((path, json.loads(body) if content_type == "application/json" else body))
            job = f"job-{len(self.sent)}"
            self.jobs[job] = kind
            return 202, {"job_id": job, "status_url": f"/api/x/{job}/status"}
        kind = self.jobs[path.split("/")[3]]
        files = {"frame": "images/hop__frame__1/hop__frame__1.png", "model": "pixal3d/m/m.glb",
                 "finished": "finish/f__finish__20261230-100000/f_20k.glb",
                 "copied": "animate/f_20k__rig__20261230-100500/f_20k_hop.glb", "export": "exports/e/e.fbx"}
        (self.output / files[kind]).parent.mkdir(parents=True, exist_ok=True)
        (self.output / files[kind]).write_bytes(b"x")
        event = {"phase": "done", "message": "done", "overall_pct": 100}
        if kind in ("finished", "copied"):
            event["path"] = files[kind]
        return 200, {"status": "done", "last_event": event, "log_tail": "", "picture": files["frame"] if kind == "frame" else None,
                     "model": files["model"] if kind == "model" else None, "file": files["export"] if kind == "export" else None}


def test_the_line_runs_each_job_with_the_right_file_and_the_video_s_own_part(tmp_path):
    (tmp_path / VIDEO).parent.mkdir(parents=True)
    (tmp_path / VIDEO).write_bytes(b"video")
    jobs = Jobs(tmp_path)
    chains = aa.ChainRunner(tmp_path, jobs, poll=0, sleep=lambda s: None)
    runner = ga.GraphRunner(tmp_path, chains, recipes=RECIPES, sleep=lambda s: None, random=lambda: 77)
    run = runner.start(LINE, background=False)
    assert run.status == "done", run.error
    assert [path for path, _ in jobs.sent] == ["/api/tool/frame", "/api/generate", "/api/finish", "/api/copy-video",
                                               "/api/tool/export"]
    assert jobs.sent[0][1] == {"video": VIDEO, "start": 0.5}
    # the 3D engine is handed the cut-out first frame
    assert b'filename="hop__frame__1.png"' in jobs.sent[1][1]
    assert jobs.sent[3][1] == {"model": "finish/f__finish__20261230-100000/f_20k.glb", "video": VIDEO, "start": 0.5,
                               "seconds": 3.0, "seed": 77}
    # Save as is handed the moving model, not the still one it came from
    assert jobs.sent[4][1] == {"model": "animate/f_20k__rig__20261230-100500/f_20k_hop.glb", "format": "fbx_unreal"}
    results = run.to_dict()["results"]
    assert results["v1"] == [{"status": "done", "file": "images/hop__frame__1/hop__frame__1.png"}]
    assert results["c1"] == [{"status": "done", "file": "animate/f_20k__rig__20261230-100500/f_20k_hop.glb"}]
    assert results["s1"] == [{"status": "done", "file": "exports/e/e.fbx"}]
    assert run.to_dict()["plan"][-1].startswith("Copy a video: Research and learning use only")


def test_the_moment_the_model_is_built_from_goes_to_the_picture_and_to_the_copy(tmp_path):
    line = json.loads(json.dumps(LINE))
    line["nodes"][0]["settings"]["pose_at"] = 2.5
    stage = ga.plan_graph(line, RECIPES).stages[0]
    assert stage.video_settings == {"video": VIDEO, "start": 0.5, "pose_at": 2.5}
    assert stage.copy_settings == {"video": VIDEO, "start": 0.5, "seconds": 3.0, "pose_at": 2.5}
    jobs = Jobs(tmp_path)                                      # and out of the runner, in what each step is asked
    (tmp_path / VIDEO).parent.mkdir(parents=True)
    (tmp_path / VIDEO).write_bytes(b"video")
    runner = ga.GraphRunner(tmp_path, aa.ChainRunner(tmp_path, jobs, poll=0, sleep=lambda s: None), recipes=RECIPES,
                            sleep=lambda s: None, random=lambda: 77)
    assert runner.start(line, background=False).status == "done"
    assert jobs.sent[0][1]["pose_at"] == jobs.sent[3][1]["pose_at"] == 2.5


def test_a_seed_set_on_the_box_is_kept_and_a_plan_from_the_studio_reads_the_same_keys(tmp_path):
    seeded = json.loads(json.dumps(LINE))
    seeded["nodes"][3]["settings"] = {"seed": 5}
    jobs = Jobs(tmp_path)
    (tmp_path / VIDEO).parent.mkdir(parents=True)
    (tmp_path / VIDEO).write_bytes(b"video")
    runner = ga.GraphRunner(tmp_path, aa.ChainRunner(tmp_path, jobs, poll=0, sleep=lambda s: None), recipes=RECIPES,
                            sleep=lambda s: None, random=lambda: 77)
    assert runner.start(seeded, background=False).status == "done"
    assert jobs.sent[3][1]["seed"] == 5
    chain = aa.chain_from_form({"steps": {"value": '["frame", "model", "copied"]'}, "engine": {"value": "pixal3d"},
                                "video_settings": {"value": json.dumps({"video": VIDEO, "start": 1, "junk": 2})},
                                "copy_settings": {"value": json.dumps({"video": VIDEO, "start": 1, "seconds": 4, "seed": 3,
                                                                       "model": "../x.glb"})}})
    assert chain.video_settings == {"video": VIDEO, "start": 1}
    assert chain.copy_settings == {"video": VIDEO, "start": 1, "seconds": 4, "seed": 3}


def test_a_step_with_nothing_to_work_on_says_so(tmp_path):
    runner = aa.ChainRunner(tmp_path, Jobs(tmp_path), poll=0, sleep=lambda s: None)
    chain = runner.submit(aa.Chain(title="x", steps=["copied"], made={"model": "a.glb"}), background=False)
    assert chain.status == "error" and chain.error == "Copy a video needs a 3D model and a video"
    chain = runner.submit(aa.Chain(title="x", steps=["frame"]), background=False)
    assert chain.status == "error" and chain.error == "This step needs a video, and there is none yet"


# ---------------------------------------------------------------- the page's tables
needs_node = pytest.mark.skipif(NODE is None, reason="Node is required to execute browser ES modules")


def _js(module: str, body: str):
    url = (REPO / "viewer" / "studio" / module).as_uri()
    result = subprocess.run([NODE, "--input-type=module", "--eval", f"import * as m from {json.dumps(url)};\n{body}"],
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


@needs_node
def test_the_page_says_the_limit_in_the_same_words_and_names_the_box_by_what_it_does():
    told = _js("canvas.js", "console.log(JSON.stringify({ words: m.COPY_VIDEO_USE_LIMIT, copy: m.NODES.copyvideo, "
                            "video: m.NODES.video, kinds: m.FILE_KINDS, accept: m.UPLOAD_ACCEPT, takers: m.takersOf('copyvideo'), "
                            "feeds: m.takersOf('video') }))")
    assert told["words"] == provenance.ACTIONMESH_USE_LIMIT
    assert told["copy"]["label"] == "Copy a video" and told["copy"]["hint"].endswith(provenance.ACTIONMESH_USE_LIMIT)
    assert told["copy"]["hint"].startswith("Makes the model move the way the subject in a video moves.")
    assert "ActionMesh" not in told["copy"]["hint"] + told["video"]["hint"]
    assert told["kinds"] == {"picture": "picture", "repaint": "picture", "asset": "model", "video": "video", "copyvideo": "video"}
    assert ".webm" in told["accept"]["video"] and ".glb" in told["accept"]["model"]
    assert sorted(told["takers"]) == ["export", "saveas"] and "model" in told["feeds"] and "cutout" in told["feeds"]


@needs_node
def test_the_fields_are_few_plain_and_say_how_the_model_should_stand():
    fields = _js("canvas-settings.js", "console.log(JSON.stringify({ video: m.FIELDS.video, copy: m.FIELDS.copyvideo }))")
    assert [f[0] for f in fields["video"]] == ["file", "start", "seconds", "pose_at", "person", "goal"]
    assert [f[0] for f in fields["copy"]] == ["file", "start", "seconds", "person", "seed"]
    pose, who = fields["video"][3], fields["video"][4]
    assert pose[1] == "Build model from (s)" and pose[5] is True and "from the start of the video. The whole part is still copied." in pose[2]
    assert who[1] == "Who to copy" and who[4] == [1, 4] and who[5] is True and "1 is the one on the left" in who[2]
    by_key = {f[0]: f for f in fields["copy"]}
    assert "Leave empty to copy the Video box at the start of this line" in by_key["file"][2]
    assert "standing like its first frame" in by_key["file"][2]
    assert by_key["seed"][5] is True and by_key["start"][5] is True          # under More settings
    assert "about 1 minute on an M5 Max, 3 on an M3 Max" in by_key["seconds"][2]
    assert by_key["seconds"][4] == [1.5, 10] and fields["video"][2][4] == [1.5, 10]
