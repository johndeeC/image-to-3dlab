#!/usr/bin/env python3
"""Make a 3D model copy the movement in a video, with Meta ActionMesh V2 on an Apple Silicon Mac.

Runs inside the engine's own environment (`vendor/actionmesh/.venv`, made by
`bootstrap_actionmesh.py`), because that is where MLX and what the port imports live. The
studio starts it for "Copy a video"; it also works by hand:

    vendor/actionmesh/.venv/bin/python scripts/actionmesh_generate.py \\
        --model knight.glb --frames frames/ --out copied/ --seed 7

`--model` is a GLB of one mesh in one piece, Y up, with no skeleton, standing like the subject
in the first frame. `--frames` is a folder of at least 16 numbered PNG pictures, all one size,
each with its background already clear. The studio makes that folder from a video
(`image_to_3dlab/video_frames.py`); this script never opens a video and never removes a
background. `--out` gets `animated.glb`: the same model with a skin of up to 1,024 loose joints
and one move. Not a normal skeleton: ready-made moves cannot be played on it.

Research and learning use only, never for money. Meta's licence does not let you sell this, or
use it in a game you make money from. That covers what this script makes, not only running it.

It never downloads anything. The weights must already be on disk at the revision we pinned
(Setup, or the bootstrap); if not, it stops and says what is missing and how big it is. The
port would fetch missing weights by itself: this checks first, hands it folders, and pins the
process offline.

None of the port's code is in this repository. It is cloned at install and put on the path here.

Progress goes to standard output as one JSON object per line, which is what the studio reads.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import actionmesh_api

from image_to_3dlab import video_copy_glb, weight_gate

BOOTSTRAP = "scripts/bootstrap_actionmesh.py"
MADE = "animated.glb"          # what the port's own save writes
# Everything this script calls in the port, with the arguments it passes by name. A test reads
# the clone's real signatures against this table, so a renamed argument is caught in seconds,
# not after the models have loaded.
USES: dict[str, dict[str, tuple[str, ...]]] = {
    "mlx_actionmesh_v2/pipeline.py": {
        "ActionMeshV2Config": ("seed", "window_size", "num_steps"),
        "ActionMeshV2Pipeline.__init__": ("weights_dir", "dinov2_dir", "triposg_dir", "config", "verbose"),
        "ActionMeshV2Pipeline.load_models": (),
        "ActionMeshV2Pipeline.animate": ("frames", "asset"),
    },
    "mlx_actionmesh_v2/video.py": {"load_frames": ("path",), "preprocess_frames": ("frames",)},
    "mlx_actionmesh_v2/mesh/representation.py": {"MeshAnimation.save": ("output_dir", "fps", "glb_format")},
    "mlx_actionmesh_v2/models/flow.py": {"FlowSampler.sample": ("progress",)},
}
STEP_LOOP = ("mlx_actionmesh_v2/models/flow.py", "tqdm")     # the name the port's pass loop walks through


class CopyProblem(RuntimeError):
    """The run could not make a moving model. Said in words; nothing half-made is left."""


def say(event: str, **fields: Any) -> None:
    print(json.dumps({"event": event, **fields}, separators=(",", ":"), ensure_ascii=False), flush=True)


# ----------------------------------------------------------------------------- before any model

def local_weights(engine: actionmesh_api.CopyEngine, hub: Path | None = None) -> Path:
    """The folder holding every weight file, at the revision we pinned. Refuses, naming the
    engine, route and size, when anything is missing. Looks; never downloads."""
    absent = [item for part in engine.parts for item in actionmesh_api.moves_api.part_missing(part, hub)]
    if absent:
        weight_gate.refuse_hub_download(
            backend=f"{actionmesh_api.NAME} ({engine.label})", route=engine.route, size=engine.size,
            detail="Missing: " + ", ".join(absent) + f". Open Setup, or run {BOOTSTRAP}.")
    wrong = actionmesh_api.code_missing(engine)
    if wrong:
        raise SystemExit(f"{actionmesh_api.NAME}: {wrong[0]} (it belongs in {engine.code}). "
                         f"Open Setup, or run {BOOTSTRAP}.")
    return actionmesh_api.weights_folder(engine, hub)


def offline_settings() -> dict[str, str]:
    """What the process is told so that nothing can reach the network."""
    return {"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}


def go_offline(environ: Any = None) -> None:
    """Pin the process offline. Before the port or Hugging Face is imported: they read this once."""
    (os.environ if environ is None else environ).update(offline_settings())


def check_frames(folder: Path, least: int) -> list[Path]:
    """The pictures to copy from, in order. CopyProblem when the folder is not what the engine
    takes: too few, not PNG with a clear background, or not all one size."""
    from PIL import Image

    paths = sorted(p for p in Path(folder).glob("*.png") if not p.name.startswith("."))
    if len(paths) < least:
        raise CopyProblem(f"{folder} has {len(paths)} pictures; the engine needs at least {least}.")
    sizes = set()
    for path in paths:
        with Image.open(path) as picture:
            if picture.mode != "RGBA":
                raise CopyProblem(f"{path.name} has no clear background. Each picture must be a PNG with one.")
            sizes.add(picture.size)
    if len(sizes) > 1:
        raise CopyProblem("The pictures are not all the same size.")
    return paths


def check_model(path: Path) -> bytes:
    """The model's bytes when the engine can animate it; CopyProblem, in words, when it cannot."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise CopyProblem(f"The model could not be read: {exc}") from exc
    if Path(path).suffix.lower() != ".glb":
        raise CopyProblem("The model must be a GLB file.")
    try:
        video_copy_glb.check_model(data)
    except ValueError as exc:
        raise CopyProblem(str(exc)) from exc
    return data


def step_reporter(report: Callable[[int, int, int], None]) -> Callable[..., Iterator[Any]]:
    """What the port's pass loop is given in place of its progress bar: it walks the passes and
    reports each as (which stretch of the video, pass, passes). Each call is one stretch."""
    stretch = [0]

    def walk(passes: Iterable[Any], **_bar_settings: Any) -> Iterator[Any]:
        passes = list(passes)
        stretch[0] += 1
        for done, one in enumerate(passes, start=1):
            yield one
            report(stretch[0], done, len(passes))
    return walk


# ----------------------------------------------------------------------------- the model

class Copier:
    """ActionMesh V2 through the port's own code: pictures and a model in, a moving model out."""

    def __init__(self, pipeline: Any, video: Any, flow: Any):
        self.pipeline, self.video, self.flow = pipeline, video, flow

    def copy(self, frames: Path, model: Path, out: Path, fps: float, *, stretches: int,
             tell: Callable[..., None] = say) -> Path:
        pictures = self.video.preprocess_frames(frames=self.video.load_frames(path=str(frames)))
        own = getattr(self.flow, STEP_LOOP[1])
        setattr(self.flow, STEP_LOOP[1], step_reporter(
            lambda stretch, done, total: tell("step", window=stretch, windows=stretches, step=done, total=total)))
        try:
            tell("reading")
            animation = self.pipeline.animate(frames=pictures, asset=str(model))
        finally:
            setattr(self.flow, STEP_LOOP[1], own)          # back to the port's own
        tell("saving")
        animation.save(output_dir=str(out), fps=float(fps), glb_format="skinned")
        return Path(out) / MADE


def load_copier(engine: actionmesh_api.CopyEngine, weights: Path, seed: int) -> Copier:
    """The models, from files on disk. The only place the port (and so MLX) is imported."""
    if str(engine.code) not in sys.path:
        sys.path.insert(0, str(engine.code))
    import huggingface_hub.constants as hub_settings
    import mlx_actionmesh_v2

    # seconds now, against a download or the wrong code minutes in
    if not hub_settings.HF_HUB_OFFLINE:
        raise SystemExit(f"{actionmesh_api.NAME}: could not pin Hugging Face offline. Nothing was made.")
    if Path(mlx_actionmesh_v2.__file__).resolve().parent != engine.package.resolve():
        raise SystemExit(f"{actionmesh_api.NAME}: another copy of the engine's code is installed "
                         f"({mlx_actionmesh_v2.__file__}). It must run from {engine.code}. Nothing was made.")
    from mlx_actionmesh_v2 import pipeline, video
    from mlx_actionmesh_v2.models import flow

    config = pipeline.ActionMeshV2Config(seed=int(seed))
    if (config.window_size, config.num_steps) != (engine.window, engine.steps):
        raise SystemExit(f"{actionmesh_api.NAME}: the engine's code works {config.window_size} frames at a time "
                         f"in {config.num_steps} passes, not the {engine.window} and {engine.steps} we tested. "
                         "Nothing was made.")
    made = pipeline.ActionMeshV2Pipeline(
        weights_dir=str(weights), dinov2_dir=str(weights / "dinov2-large"), triposg_dir=str(weights / "triposg"),
        config=config, verbose=False)
    made.load_models()
    return Copier(made, video, flow)


def metal_here() -> bool:
    """Whether MLX can use Metal, the Mac's graphics path, on this machine."""
    import mlx.core as mx

    return bool(mx.metal.is_available())


# ----------------------------------------------------------------------------- making

def main(argv: list[str] | None = None, load: Callable[[actionmesh_api.CopyEngine, Path, int], Any] = load_copier,
         metal: Callable[[], bool] = metal_here) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=actionmesh_api.USE_LIMIT)
    parser.add_argument("--model", type=Path, required=True,
                        help="The 3D model to animate: a GLB, standing like the subject in the first picture.")
    parser.add_argument("--frames", type=Path, required=True,
                        help="A folder of numbered PNG pictures with clear backgrounds, 16 or more, all one size.")
    parser.add_argument("--out", type=Path, required=True, help="The folder animated.glb is written into.")
    parser.add_argument("--fps", type=float, default=actionmesh_api.ACTIONMESH.fps,
                        help="How many of the pictures make one second. Default 12.")
    parser.add_argument("--seed", type=int, default=42, help="Another seed, another try at the same video.")
    parser.add_argument("--engine", default=actionmesh_api.ACTIONMESH.id, choices=sorted(actionmesh_api.ENGINES))
    parser.add_argument("--tool", default="scripts/actionmesh_generate.py", help="Who asked, for the log.")
    args = parser.parse_args(argv)

    engine = actionmesh_api.pick_engine(args.engine)
    if not 1.0 <= args.fps <= 60.0 or not 0 <= args.seed <= engine.max_seed:
        raise SystemExit(f"--fps is 1 to 60 and --seed is 0 to {engine.max_seed}")
    try:
        # everything that takes seconds, before the 5 GB of models are read
        data = check_model(args.model)
        frames = check_frames(args.frames, engine.min_frames)
    except CopyProblem as exc:
        say("problem", error=str(exc))
        return 1
    weights = local_weights(engine)
    go_offline()
    if not metal():
        raise SystemExit(f"{actionmesh_api.APPLE_ONLY} Metal, the Mac's graphics path, is not available here.")
    say("note", note=actionmesh_api.USE_LIMIT)

    args.out.mkdir(parents=True, exist_ok=True)
    model, taken = args.model, []
    handed, taken = video_copy_glb.without_required(data)
    if taken:                                                # the studio does this itself; by hand, here
        model = args.out / "model-for-the-engine.glb"
        model.write_bytes(handed)
    say("loading", engine=engine.id, frames=len(frames))
    copier = load(engine, weights, args.seed)
    try:
        made = copier.copy(args.frames, model, args.out, args.fps,
                           stretches=actionmesh_api.windows(len(frames), engine.window))
        held, inside = video_copy_glb.hold_inner_skin(made.read_bytes())
        held, parts = video_copy_glb.hold_loose_parts(held)
        made.write_bytes(video_copy_glb.with_required(held, taken))
        if taken:
            model.unlink(missing_ok=True)
        if parts or inside:
            say("held", parts=parts, inside=round(inside, 3))
        facts = video_copy_glb.move_facts(made.read_bytes())
    except (CopyProblem, ValueError, OSError) as exc:
        say("problem", error=f"It could not copy that video onto that model: {exc}")
        return 1
    say("done", file=str(made), **facts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
