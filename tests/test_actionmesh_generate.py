"""scripts/actionmesh_generate.py: the runner, without MLX. Everything before the models is
tested by import; its use of the port is tested twice: against a look-alike package written
here (the call flow), and against the real clone's signatures when it is on this disk."""

from __future__ import annotations

import ast
import dataclasses
import json
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer"), str(REPO / "scripts")]

import actionmesh_api as api
import actionmesh_generate as runner
from glb_fixtures import (
    copied_video_glb,
    plain_model_glb,
    with_buttons,
    with_inner_skin,
)
from PIL import Image

from image_to_3dlab import video_copy_glb
from image_to_3dlab.glb_turn import parse_glb

ENGINE = api.ACTIONMESH
CLONE = Path.home() / "Repos" / "actionmesh-trial" / "mlx-actionmesh-v2"


def frames_in(folder: Path, count: int = 16, mode: str = "RGBA", size=(32, 32)) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(count):
        Image.new(mode, size, (255, 255, 255, 255) if mode == "RGBA" else (255, 255, 255)).save(folder / f"{number:04d}.png")
    return folder


# ----------------------------------------------------------------------------- before any model

def test_missing_weights_stop_the_run_naming_engine_route_size_and_the_way_in(tmp_path):
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "none")
    with pytest.raises(SystemExit) as stopped:
        runner.local_weights(engine, hub=tmp_path / "hub")
    said = str(stopped.value)
    assert "Copy a video (Meta ActionMesh V2 (Apple port))" in said and "MLX on Metal" in said and "5.35 GB" in said
    assert "Generation does not fetch them" in said and "scripts/bootstrap_actionmesh.py" in said
    assert "the motion model (ActionMesh V2) (4.25 GB)" in said


def test_the_wrong_code_stops_the_run_before_it_is_imported(tmp_path):
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "engine")
    folder = api.weights_folder(engine, tmp_path / "hub")
    for part in engine.parts:
        for name in part.needs:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(b"x")
    with pytest.raises(SystemExit, match=r"the code that runs it \(mlx-actionmesh-v2\) \(it belongs in"):
        runner.local_weights(engine, hub=tmp_path / "hub")
    engine.package.mkdir(parents=True)
    (engine.package / "pipeline.py").write_text("")
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text("0" * 40)
    with pytest.raises(SystemExit, match="not the version we tested"):
        runner.local_weights(engine, hub=tmp_path / "hub")
    (engine.code / ".git" / "HEAD").write_text(ENGINE.code_commit)
    assert runner.local_weights(engine, hub=tmp_path / "hub") == folder


def test_the_process_is_pinned_offline():
    environ = {"HF_HUB_OFFLINE": "0"}
    runner.go_offline(environ)
    assert environ["HF_HUB_OFFLINE"] == "1" and environ["HF_HUB_DISABLE_PROGRESS_BARS"] == "1"


def test_the_pictures_are_checked_before_the_models_load(tmp_path):
    assert len(runner.check_frames(frames_in(tmp_path / "ok", 16), 16)) == 16
    with pytest.raises(runner.CopyProblem, match="has 15 pictures; the engine needs at least 16"):
        runner.check_frames(frames_in(tmp_path / "few", 15), 16)
    with pytest.raises(runner.CopyProblem, match="has no clear background"):
        runner.check_frames(frames_in(tmp_path / "rgb", 16, mode="RGB"), 16)
    mixed = frames_in(tmp_path / "mixed", 16)
    Image.new("RGBA", (64, 32)).save(mixed / "0016.png")
    with pytest.raises(runner.CopyProblem, match="not all the same size"):
        runner.check_frames(mixed, 16)


def test_the_model_is_checked_before_the_models_load(tmp_path):
    good = tmp_path / "good.glb"
    good.write_bytes(plain_model_glb(required=("EXT_texture_webp",)))
    assert runner.check_model(good) == good.read_bytes()
    moving = copied_video_glb(tmp_path / "moving.glb", joints=8, frames=16)["path"]
    with pytest.raises(runner.CopyProblem, match="already has a skeleton or a move"):
        runner.check_model(moving)
    with pytest.raises(runner.CopyProblem, match="could not be read"):
        runner.check_model(tmp_path / "none.glb")
    obj = tmp_path / "a.obj"
    obj.write_text("v 0 0 0")
    with pytest.raises(runner.CopyProblem, match="must be a GLB"):
        runner.check_model(obj)


def test_the_pass_loop_reports_each_pass_of_each_stretch():
    seen = []
    walk = runner.step_reporter(lambda stretch, done, total: seen.append((stretch, done, total)))
    assert list(walk(range(3), desc="Flow steps", disable=True, leave=False)) == [0, 1, 2]
    assert list(walk(range(2))) == [0, 1]
    assert seen == [(1, 1, 3), (1, 2, 3), (1, 3, 3), (2, 1, 2), (2, 2, 2)]


# ----------------------------------------------------------------------------- against a look-alike port

LOOK_ALIKE = {
    "__init__.py": "",
    "models/__init__.py": "",
    "mesh/__init__.py": "",
    "video.py": '''
        import os
        CALLS = []
        def load_frames(path, start_frame=0, stride=1, max_frames=None):
            CALLS.append(("load_frames", path))
            return sorted(os.listdir(path))
        def preprocess_frames(frames, background_remover=None, padding=0.1):
            CALLS.append(("preprocess_frames", len(frames)))
            return frames
    ''',
    "models/flow.py": '''
        from tqdm import tqdm
        class FlowSampler:
            def sample(self, model, noise, video_features, known, known_values, pinned, progress=False):
                return [i for i in tqdm(range(15), desc="Flow steps", disable=not progress, leave=False)]
    ''',
    "mesh/representation.py": '''
        import os, shutil
        class MeshAnimation:
            def __init__(self, asset): self.asset = asset
            def save(self, output_dir, fps=24.0, save_frames=False, frame_ext="glb", glb_format="skinned"):
                self.saved = (fps, glb_format)
                shutil.copy(os.environ["LOOK_ALIKE_RESULT"], os.path.join(output_dir, "animated.glb"))
    ''',
    "pipeline.py": '''
        from dataclasses import dataclass
        from mlx_actionmesh_v2.mesh.representation import MeshAnimation
        from mlx_actionmesh_v2.models.flow import FlowSampler
        MADE = []
        @dataclass
        class ActionMeshV2Config:
            window_size: int = {window}
            num_steps: int = 15
            seed: int = 42
        class ActionMeshV2Pipeline:
            def __init__(self, weights_dir, dinov2_dir, triposg_dir, config=None, verbose=True):
                self.folders, self.config, self.verbose, self.loaded = (weights_dir, dinov2_dir, triposg_dir), config, verbose, False
                self.sampler = FlowSampler()
                MADE.append(self)
            def load_models(self, couple=False):
                self.loaded = True
            def animate(self, frames, asset):
                assert self.loaded
                self.asked = (len(frames), asset)
                for _ in range(2):                       # two stretches of the video
                    self.sampler.sample(None, None, None, None, None, None, progress=self.verbose)
                return MeshAnimation(asset)
    ''',
}


@pytest.fixture
def look_alike(tmp_path, monkeypatch):
    """An engine whose clone is a package with the port's names and signatures and none of its
    code, at the pinned commit, with every weight file named (and empty)."""
    def build(window: int = 16):
        engine = dataclasses.replace(ENGINE, environment=tmp_path / "engine")
        for name, body in LOOK_ALIKE.items():
            file = engine.package / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(textwrap.dedent(body).replace("{window}", str(window)))
        (engine.code / ".git").mkdir(exist_ok=True)
        (engine.code / ".git" / "HEAD").write_text(ENGINE.code_commit)
        monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
        folder = api.weights_folder(engine)
        for part in engine.parts:
            for name in part.needs:
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(b"x")
        monkeypatch.setitem(api.ENGINES, engine.id, engine)
        result = copied_video_glb(tmp_path / "result.glb", joints=8, frames=16, rings=9, around=8)["path"]
        monkeypatch.setenv("LOOK_ALIKE_RESULT", str(result))
        monkeypatch.setenv("HF_HUB_OFFLINE", "1")
        import huggingface_hub.constants as hub_settings
        monkeypatch.setattr(hub_settings, "HF_HUB_OFFLINE", True)
        return engine
    yield build
    for name in [n for n in sys.modules if n == "mlx_actionmesh_v2" or n.startswith("mlx_actionmesh_v2.")]:
        del sys.modules[name]
    sys.path[:] = [p for p in sys.path if "engine/mlx-actionmesh-v2" not in p]


def run(tmp_path, capsys, *more):
    model = tmp_path / "knight.glb"
    model.write_bytes(plain_model_glb(required=("EXT_texture_webp",)))
    code = runner.main(["--model", str(model), "--frames", str(frames_in(tmp_path / "frames", 31)),
                        "--out", str(tmp_path / "out"), "--seed", "7", *more], metal=lambda: True)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return code, lines


def test_a_run_goes_through_the_port_s_own_calls_and_reports_each_pass(tmp_path, capsys, look_alike):
    engine = look_alike()
    code, lines = run(tmp_path, capsys)
    assert code == 0
    events = [line["event"] for line in lines]
    assert events[:3] == ["note", "loading", "reading"] and events[-2:] == ["saving", "done"]
    assert lines[0]["note"] == api.USE_LIMIT                                   # the command line says the limit too
    steps = [line for line in lines if line["event"] == "step"]
    assert len(steps) == 30 and steps[0] == {"event": "step", "window": 1, "windows": 2, "step": 1, "total": 15}
    assert steps[-1]["window"] == 2 and steps[-1]["step"] == 15
    import mlx_actionmesh_v2.pipeline as port
    import mlx_actionmesh_v2.video as port_video
    from mlx_actionmesh_v2.models import flow
    made = port.MADE[-1]
    weights = api.weights_folder(engine)
    assert made.folders == (str(weights), str(weights / "dinov2-large"), str(weights / "triposg"))
    assert made.config.seed == 7 and made.verbose is False and made.loaded
    # the model the port was handed no longer requires the picture extension; what it made does again
    handed = Path(made.asked[1])
    assert made.asked[0] == 31 and handed.parent == tmp_path / "out" and not handed.exists()
    assert port_video.CALLS == [("load_frames", str(tmp_path / "frames")), ("preprocess_frames", 31)]
    assert flow.tqdm.__module__ == "tqdm.std"                                  # the port's own bar is back
    done = lines[-1]
    assert done["file"] == str(tmp_path / "out" / "animated.glb") and done["joints"] == 9 and done["frames"] == 16
    assert parse_glb((tmp_path / "out" / "animated.glb").read_bytes())[0]["extensionsRequired"] == ["EXT_texture_webp"]


def test_loose_parts_are_tied_on_before_the_file_is_handed_over(tmp_path, capsys, look_alike):
    look_alike()
    truth = copied_video_glb(tmp_path / "result.glb", joints=8, frames=16, rings=9, around=8)
    truth["path"].write_bytes(with_buttons(truth, [truth["vertices"][40] + [.01, 0, 0]]))
    code, lines = run(tmp_path, capsys)
    assert code == 0 and [line["event"] for line in lines][-3:] == ["saving", "held", "done"]
    assert next(line for line in lines if line["event"] == "held")["parts"] == 1
    made = (tmp_path / "out" / "animated.glb").read_bytes()
    assert video_copy_glb.hold_loose_parts(made) == (made, 0)
    assert parse_glb(made)[0]["extensionsRequired"] == ["EXT_texture_webp"]


def test_the_inside_of_a_hollow_model_is_tied_before_the_file_is_handed_over(tmp_path, capsys, look_alike):
    look_alike()
    truth = copied_video_glb(tmp_path / "result.glb", joints=8, frames=16, rings=41, around=32)
    truth["path"].write_bytes(with_inner_skin(truth, around=32))
    code, lines = run(tmp_path, capsys)
    held = next(line for line in lines if line["event"] == "held")
    assert code == 0 and held["parts"] == 0 and 0.3 < held["inside"] <= 0.5
    made = (tmp_path / "out" / "animated.glb").read_bytes()
    assert video_copy_glb.hold_inner_skin(made) == (made, 0.0)


def test_code_that_works_differently_from_what_we_tested_stops_before_the_run(tmp_path, capsys, look_alike):
    look_alike(window=24)
    with pytest.raises(SystemExit, match="works 24 frames at a time in 15 passes, not the 16 and 15 we tested"):
        run(tmp_path, capsys)


def test_no_metal_and_bad_input_stop_it_in_words(tmp_path, capsys, look_alike):
    look_alike()
    model = tmp_path / "knight.glb"
    model.write_bytes(plain_model_glb())
    ask = ["--model", str(model), "--frames", str(frames_in(tmp_path / "frames", 16)), "--out", str(tmp_path / "out")]
    with pytest.raises(SystemExit, match="Apple Silicon Macs only for now. Metal"):
        runner.main(ask, metal=lambda: False)
    capsys.readouterr()
    assert runner.main([*ask[:3], str(frames_in(tmp_path / "few", 3)), *ask[4:]], metal=lambda: True) == 1
    assert "has 3 pictures" in json.loads(capsys.readouterr().out.splitlines()[0])["error"]
    with pytest.raises(SystemExit, match="--fps is 1 to 60"):
        runner.main([*ask, "--fps", "500"], metal=lambda: True)
    assert not (tmp_path / "out").exists()


def test_help_says_the_limit(capsys):
    with pytest.raises(SystemExit):
        runner.main(["--help"])
    said = " ".join(capsys.readouterr().out.split())
    assert api.USE_LIMIT in said and "never opens a video" in said


# ----------------------------------------------------------------------------- against the real clone

def _signatures(source: str) -> dict[str, set[str]]:
    """Every function, method and dataclass in a file, with the names of what it takes."""
    found: dict[str, set[str]] = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = {a.arg for a in [*node.args.args, *node.args.kwonlyargs]}
        elif isinstance(node, ast.ClassDef):
            found[node.name] = {item.target.id for item in node.body
                                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)}
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    found[f"{node.name}.{item.name}"] = {a.arg for a in [*item.args.args, *item.args.kwonlyargs]}
    return found


def test_the_look_alike_has_everything_the_runner_uses():
    for file, uses in runner.USES.items():
        have = _signatures(textwrap.dedent(LOOK_ALIKE[file.removeprefix("mlx_actionmesh_v2/")]).replace("{window}", "16"))
        for name, arguments in uses.items():
            assert name in have and set(arguments) <= have[name], (file, name)


@pytest.mark.skipif(not (CLONE / "mlx_actionmesh_v2" / "pipeline.py").is_file(),
                    reason="the port's code is not on this disk (it is cloned at install, never kept in this repo)")
class TestAgainstTheRealPort:
    def test_every_call_the_runner_makes_matches_the_port_s_own_signature(self):
        for file, uses in runner.USES.items():
            have = _signatures((CLONE / file).read_text(encoding="utf-8"))
            for name, arguments in uses.items():
                assert name in have, f"{file} no longer has {name}"
                assert set(arguments) <= have[name], f"{file}: {name} no longer takes {set(arguments) - have[name]}"

    def test_the_pass_loop_is_still_the_bar_the_runner_swaps(self):
        file, name = runner.STEP_LOOP
        tree = ast.parse((CLONE / file).read_text(encoding="utf-8"))
        imported = {alias.asname or alias.name for node in tree.body if isinstance(node, ast.ImportFrom) for alias in node.names}
        assert name in imported
        sample = next(item for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FlowSampler"
                      for item in node.body if isinstance(item, ast.FunctionDef) and item.name == "sample")
        loops = [node for node in ast.walk(sample) if isinstance(node, ast.For) and isinstance(node.iter, ast.Call)
                 and getattr(node.iter.func, "id", None) == name]
        assert len(loops) == 1 and loops[0].iter.args, "the passes are no longer walked through one tqdm(...) call"

    def test_the_port_s_own_numbers_are_the_ones_we_planned_for(self):
        source = (CLONE / "mlx_actionmesh_v2" / "pipeline.py").read_text(encoding="utf-8")
        config = next(node for node in ast.parse(source).body if isinstance(node, ast.ClassDef) and node.name == "ActionMeshV2Config")
        values = {item.target.id: ast.literal_eval(item.value) for item in config.body
                  if isinstance(item, ast.AnnAssign) and isinstance(item.value, ast.Constant)}
        assert (values["window_size"], values["num_steps"]) == (ENGINE.window, ENGINE.steps)
        export = (CLONE / "mlx_actionmesh_v2" / "mesh" / "representation.py").read_text(encoding="utf-8")
        assert '"skinned"' in export and f'"{runner.MADE}"' in export

    def test_a_folder_of_pictures_needs_no_video_reader(self):
        """The port lists imageio-ffmpeg, which ships a GPL ffmpeg. Reading a folder of PNGs never
        reaches it: only a video file goes through imageio's reader."""
        source = (CLONE / "mlx_actionmesh_v2" / "video.py").read_text(encoding="utf-8")
        load = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == "load_frames")
        folder_branch = load.body[1] if isinstance(load.body[0], ast.Expr) else load.body[0]
        assert isinstance(folder_branch, ast.If) and "isdir" in ast.unparse(folder_branch.test)
        assert "iio" not in ast.unparse(ast.Module(body=folder_branch.body, type_ignores=[]))
        everything = "\n".join(p.read_text(encoding="utf-8") for p in (CLONE / "mlx_actionmesh_v2").rglob("*.py"))
        assert "imageio_ffmpeg" not in everything and "rembg" not in everything and "RMBG" not in everything.replace(
            "upstream `RMBG-1.4`", "")

    def test_the_clone_is_at_the_commit_we_pinned(self):
        assert api.moves_api.clone_commit(CLONE) == ENGINE.code_commit
