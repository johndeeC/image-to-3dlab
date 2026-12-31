"""Copy a video: make a 3D model move the way the subject in a video moves.

One engine, Meta **ActionMesh V2**, run on a Mac by the pure-MLX port `vanch007/mlx-actionmesh-v2`
from an environment of its own (`vendor/actionmesh/.venv` and the clone
`vendor/actionmesh/mlx-actionmesh-v2`), started as `scripts/actionmesh_generate.py`. This
module never imports it, and none of its code (or Meta's) is copied into this repository.

What goes in and what comes out:

- A 3D model (a GLB the studio made: one mesh in one piece, no skeleton yet) **standing like the
  subject in the first frame**, and a video (MP4, MOV or WEBM). The part of the video you pick,
  1.5 to 10 seconds, is read here at 12 frames a second (`image_to_3dlab/video_frames.py`),
  each frame's background is cleared with the studio's own remover, and the engine is handed
  that folder of pictures. It never opens the video and never loads a remover of its own.
- The same model comes back with a skin of up to 1,024 loose joints and one move, its shape,
  UVs and pictures untouched. It is **not a normal skeleton**: ready-made moves cannot be
  played on it, and it has no named bones. Save as (FBX, FBX for Unreal, USDZ) takes it.
- It lands as a new rigged version of the asset, `output/animate/<name>__rig__<time>/`, the
  folder shape every rigged model has, so the Library, the 3D view and Save as find it:
  `<name>_rigged.glb` (the new skin, standing still) and `<name>_<video>.glb` (the move).

**The licence limits what it makes.** ActionMesh V2 is under Meta's FAIR Noncommercial Research
License, whose clause 1.b.i covers "any outputs or results". So every file made here is
recorded research-only (`provenance.LICENSES["actionmesh-v2"]`), whatever the model it started
from, and everything made from it stays so (`provenance.mixed_class`). The words people are
shown are `provenance.ACTIONMESH_USE_LIMIT`, the same in the studio, the agent tools and the
command line.

First run for real on 2026-12-30, on an M5 Max: 4 seconds of video in 70 s, over half of it our own
background remover (`TIMINGS`). Limits refuse and never clip, as everywhere else.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import moves_api

from image_to_3dlab import host, video_copy_glb, video_frames, video_hands, video_people
from image_to_3dlab.host import venv_python
from image_to_3dlab.provenance import (
    ACTIONMESH_USE_LIMIT,
    LICENSES,
    MATTE_LICENSES,
    RESEARCH_ONLY,
)
from image_to_3dlab.video_route import Route

Part = moves_api.Part                  # one download: where from, what it does, its size and licence

RUNNER = REPO / "scripts" / "actionmesh_generate.py"
NAME = "Copy a video"                  # what the studio, the canvas and agents call it
ENGINE_NAME = "ActionMesh V2"          # named on Setup and in the docs, never on the button
HINT = "Makes a 3D model move the way the subject in a video moves."
MODEL_HINT = ("The model should be standing like the subject in the first frame of the part you pick. "
              "One made here from the same video is fine as it is.")
FROM_VIDEO_HINT = ("Builds the 3D model from the first frame of the part you pick, so it starts in the "
                   "right pose, then makes it copy the video. Arms, legs and tail should be clear of each other "
                   "there: parts that touch are built joined, and stretch when they part. If a hand touches "
                   "the body, you are offered a better moment to build from.")
NOT_A_SKELETON = ("It moves by many loose joints, not a skeleton: ready-made moves cannot be played on it. "
                  "Save as takes it.")
APPLE_ONLY = "Copy a video runs on Apple Silicon Macs only for now."
USE_LIMIT = ACTIONMESH_USE_LIMIT
VIDEO_FOLDER = "videos/uploads"        # in output/: where an uploaded video is kept
MODEL_SUFFIXES = (".glb",)
CLIP_LIMIT = 30                        # the longest name a copied move gets from its video
REPO_ID = "vanch007/ActionMeshV2-MLX-bf16"
REVISION = "d78e8365820c37c6d9cb513ca1980881477331eb"
FAIR = "FAIR Noncommercial Research License v1"

# One Hugging Face repository, three things in it, each with its own licence. Only what
# animating a mesh loads: the repository's `mesh/coupler` (read only to turn poses back into
# shapes, which nothing here does) and both `gaussians/` folders are never fetched.
PARTS = (
    Part("motion", "motion model (ActionMesh V2)", "Copies the movement onto the model.",
         REPO_ID, REVISION, 3_243_446_826 + 194 + 1_008_889_024 + 44 + 58 + 11_471,
         FAIR, LICENSES["actionmesh-v2"].license_url, RESEARCH_ONLY,
         ("config.json", "LICENSE.txt", "motion_diffusion_model/config.json",
          "motion_diffusion_model/model.safetensors", "mesh/decoupler/config.json",
          "mesh/decoupler/model.safetensors")),
    Part("video-reader", "video reader (DINOv2-large)", "Reads each frame of the video.",
         REPO_ID, REVISION, 608_785_904 + 549 + 436,
         "Apache-2.0", "https://huggingface.co/facebook/dinov2-large", "commercial-clear",
         ("dinov2-large/config.json", "dinov2-large/preprocessor_config.json", "dinov2-large/model.safetensors")),
    Part("shape-reader", "shape reader (TripoSG)", "Reads the model's shape.",
         REPO_ID, REVISION, 485_361_818 + 525 + 335,
         "MIT", "https://huggingface.co/VAST-AI/TripoSG", "commercial-clear",
         ("triposg/model_index.json", "triposg/vae/config.json", "triposg/vae/diffusion_pytorch_model.safetensors")),
)


@dataclass(frozen=True)
class CopyEngine:
    """The model that copies a video: where it lives, its limits and its licence."""

    id: str
    label: str
    setup_id: str                 # its card on Setup (viewer/backend_catalog.py)
    licence_key: str              # its reviewed profile in provenance.LICENSES
    route: str
    size: str
    environment: Path             # the folder holding its own .venv and the clone
    code_repo: str
    code_commit: str              # the commit the runner was written against
    code_licence: str
    upstream_repo: str            # Meta's own code, which the port is a port of
    upstream_commit: str
    parts: tuple[Part, ...]
    fps: float                    # what the video is read at, and the move is saved at
    min_frames: int               # the engine's own floor: one window
    window: int                   # frames it works on at a time
    steps: int                    # passes it makes over each window
    min_seconds: float
    max_seconds: float
    default_seconds: float

    @property
    def licence(self):
        return LICENSES[self.licence_key]

    @property
    def python(self) -> Path:
        return venv_python(self.environment)

    @property
    def code(self) -> Path:
        return self.environment / "mlx-actionmesh-v2"

    @property
    def package(self) -> Path:
        return self.code / "mlx_actionmesh_v2"

    @property
    def repo(self) -> str:
        return self.parts[0].repo

    @property
    def revision(self) -> str:
        return self.parts[0].revision

    @property
    def max_seed(self) -> int:
        return 2**31 - 1


ACTIONMESH = CopyEngine(
    id="actionmesh-v2", label="Meta ActionMesh V2 (Apple port)", setup_id="copy-video",
    licence_key="actionmesh-v2", route="MLX on Metal, through the mlx-actionmesh-v2 port", size="5.35 GB",
    environment=REPO / "vendor" / "actionmesh",
    code_repo="https://github.com/vanch007/mlx-actionmesh-v2",
    code_commit="9008f22840459773b1d81654d6b82e785144a04d",
    code_licence=f"{FAIR} (the port labels itself MIT; it is a port of Meta's code, whose licence covers "
                 "derivative works, so we treat it as FAIR)",
    upstream_repo="https://github.com/facebookresearch/ActionMeshV2",
    upstream_commit="faa3d3c092b989f65af71afe911b18751c54abd8",
    parts=PARTS,
    # Meta's own examples are rendered at 12 frames a second; the engine wants a moderate rate.
    fps=12.0, min_frames=16, window=16, steps=15,
    # 1.5 s is 19 frames, clear of the engine's floor of 16. 10 s is 121 frames: about six minutes
    # on the author's M3 Max by `estimate_seconds`.
    min_seconds=1.5, max_seconds=10.0, default_seconds=4.0,
)

ENGINES = {engine.id: engine for engine in (ACTIONMESH,)}


class MissingEngine(RuntimeError):
    """Copy a video is not installed. Names what is absent; never fetches it."""

    def __init__(self, missing: list[str], engine: CopyEngine = ACTIONMESH):
        self.missing = missing
        super().__init__(f"{NAME} is not set up yet. Missing: " + ", ".join(missing)
                         + f". Open Setup to download it ({engine.size} in all).")


def pick_engine(requested: str | None = None) -> CopyEngine:
    if requested and requested not in ENGINES:
        raise ValueError(f"no engine {requested!r}; choose {' or '.join(ENGINES)}")
    return ENGINES[requested] if requested else ACTIONMESH


def supported() -> bool:
    """Whether this machine can run it: an Apple Silicon Mac, for now."""
    return host.host_platform() == host.APPLE


# ----------------------------------------------------------------------------- what is on disk

def weights_folder(engine: CopyEngine = ACTIONMESH, hub: Path | None = None) -> Path:
    """Where the weights sit in the Hugging Face cache, at the revision we pinned."""
    return moves_api.part_folder(engine.parts[0], hub)


def code_missing(engine: CopyEngine = ACTIONMESH) -> list[str]:
    """What is wrong with the clone of the port's code. Empty when it is the one we tested."""
    if not (engine.package / "pipeline.py").is_file():
        return ["the code that runs it (mlx-actionmesh-v2)"]
    if moves_api.clone_commit(engine.code) != engine.code_commit:
        return ["the code that runs it is not the version we tested"]
    return []


def missing(engine: CopyEngine = ACTIONMESH, hub: Path | None = None) -> list[str]:
    """What it still needs before it can run, in plain words. Empty when ready. Looks; never downloads."""
    absent = [] if engine.python.exists() else ["its own Python environment"]
    absent += code_missing(engine)
    for part in engine.parts:
        absent += moves_api.part_missing(part, hub)
    return absent


def check_ready(engine: CopyEngine = ACTIONMESH, hub: Path | None = None) -> None:
    absent = missing(engine, hub)
    if absent:
        raise MissingEngine(absent, engine)


def is_installed(engine: CopyEngine = ACTIONMESH, hub: Path | None = None) -> bool:
    return not missing(engine, hub)


# ----------------------------------------------------------------------------- how long it takes

@dataclass(frozen=True)
class Timing:
    """What each stage of a run took on one Mac, in seconds."""

    mac: str
    load: float        # reading the engine from disk
    shape: float       # reading the model's shape and fitting the skin
    cut: float         # our background remover, one frame
    step: float        # one pass over one stretch: nearly all of the engine's own time


# The first is ours: 48 frames in 70 s and 46 in 28 s without the cut-out, 2026-12-30. The second
# is the port author's (2,066.7 ms a pass), with a second a frame for the cut-out, a guess there.
TIMINGS = (Timing("an M5 Max", load=2.2, shape=4.0, cut=0.86, step=0.41),
           Timing("an M3 Max", load=5.0, shape=6.0, cut=1.0, step=2.07))


def windows(frames: int, window: int = ACTIONMESH.window) -> int:
    """How many overlapping stretches the engine works through: the first holds `window` frames,
    each one after it carries one frame over and adds the rest."""
    return 1 + max(0, math.ceil((int(frames) - window) / (window - 1)))


def stretches(route: Route, engine: CopyEngine = ACTIONMESH) -> int:
    """How many stretches the engine works through on this route, all runs together."""
    return sum(windows(len(leg), engine.window) for leg in route.legs(engine.window))


def estimate_seconds(route: Route | int, engine: CopyEngine = ACTIONMESH, on: Timing = TIMINGS[0]) -> float:
    """About how long a copy takes on one of the Macs it was measured on: along `route`, or for that
    many pictures from the first one on."""
    route = route if isinstance(route, Route) else Route(route)
    return round(on.load + on.shape + on.cut * route.pictures + on.step * engine.steps * stretches(route, engine), 1)


def _about(seconds: float) -> str:
    minutes = max(1, round(seconds / 60.0))
    return (f"about {minutes} minute{'s' if minutes > 1 else ''}" if seconds >= 50
            else f"about {int(round(seconds, -1)) or 10} seconds")


def estimate_words(route: Route | int, engine: CopyEngine = ACTIONMESH) -> str:
    """The estimate as a person reads it, before the run: whose Mac each figure is from."""
    said = ", ".join(f"{_about(estimate_seconds(route, engine, on))} on {on.mac}" for on in TIMINGS)
    return f"{said[0].upper()}{said[1:]}. It uses about 11 GB of memory."


# ----------------------------------------------------------------------------- what was asked

def _number(raw: dict[str, Any], key: str, kind: type, what: str) -> Any:
    value = raw.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{what} must be a number")
    try:
        number = kind(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if kind is int and isinstance(value, float) and value != number:
        raise ValueError(f"{what} must be a whole number")
    if kind is float and not math.isfinite(number):
        raise ValueError(f"{what} must be a number")
    return number


def _inside(relative: Any) -> str:
    """A path in output/ as a plan names one: no folders above it, no drive, no backslash."""
    text = str(relative or "").strip()
    parts = Path(text).parts
    if not text or text.startswith(("/", "\\")) or ".." in parts or "\\" in text or ":" in text \
            or any(part.startswith(".") for part in parts):
        return ""
    return text


def clean_request(raw: Any, engine: CopyEngine = ACTIONMESH) -> dict[str, Any]:
    """What to copy onto what, checked. Outside the limits is refused with the limit named
    (ValueError), never quietly pulled inside it. `seconds` stays None when not asked for: the
    video decides (`fit_part`)."""
    if not isinstance(raw, dict):
        raise ValueError("send the model and the video to copy")
    model, video = _inside(raw.get("model")), _inside(raw.get("video"))
    if not model or Path(model).suffix.lower() not in MODEL_SUFFIXES:
        raise ValueError("pick the 3D model to animate: a GLB in your Library")
    if not video or Path(video).suffix.lower() not in video_frames.VIDEO_SUFFIXES:
        raise ValueError("pick a video: an MP4, MOV or WEBM")
    start = _number(raw, "start", float, "the start")
    start = 0.0 if start is None else start
    if not 0.0 <= start <= 3600.0:
        raise ValueError("the start is how many seconds into the video to begin, 0 or more")
    seconds = _number(raw, "seconds", float, "the length")
    if seconds is not None and not engine.min_seconds <= seconds <= engine.max_seconds:
        raise ValueError(f"{NAME} copies from {engine.min_seconds:g} to {engine.max_seconds:g} seconds of a video")
    seed = _number(raw, "seed", int, "the seed")
    if seed is None:
        seed = secrets.randbelow(engine.max_seed + 1)
    elif not 0 <= seed <= engine.max_seed:
        raise ValueError(f"the seed must be between 0 and {engine.max_seed}")
    person = _number(raw, "person", int, "the person")
    if person is not None and not 1 <= person <= video_people.MOST:
        raise ValueError(f"the person is a number from 1 to {video_people.MOST}, counting from the left of the picture")
    pose_at = _number(raw, "pose_at", float, "the moment the model is built from")
    if pose_at is not None and not 0.0 <= pose_at <= 3600.0:
        raise ValueError("the moment the model is built from is a time in the video in seconds, 0 or more")
    return {"kind": "copy-video", "engine": engine.id, "model": model, "video": video,
            "start": round(start, 2), "pose_at": None if pose_at is None else round(pose_at, 2),
            "seconds": None if seconds is None else round(seconds, 1), "seed": seed,
            "person": person,
            "name": " ".join(str(raw.get("name") or "").split())[:60]}


def fit_part(request: dict[str, Any], video: dict[str, Any], engine: CopyEngine = ACTIONMESH) -> dict[str, Any]:
    """The part of the video that will be copied, now that the video's own length is known:
    {start, seconds, frames, pose_at, estimate_seconds, estimate}. With no length asked for it is the
    usual one, or what is left of a shorter video. A part that does not fit is refused
    (`VideoProblem`), saying how long the video is."""
    start, asked, total = request["start"], request["seconds"], float(video["seconds"])
    left = math.floor((total - start) * 10 + 1e-6) / 10       # a tenth of a second, never rounded up
    if left < engine.min_seconds:
        raise video_frames.VideoProblem(
            f"The video is {total:.1f} s long, so from {start:g} s there is {max(left, 0):.1f} s left. "
            f"The shortest part {NAME} takes is {engine.min_seconds:g} s. Pick an earlier start or a longer video.")
    if asked is not None and asked > left + 1e-6:
        raise video_frames.VideoProblem(
            f"The video is {total:.1f} s long, so from {start:g} s there is {left:.1f} s left, and "
            f"{asked:g} s was asked for. Pick a shorter length or an earlier start.")
    seconds = asked if asked is not None else min(engine.default_seconds, engine.max_seconds, left)
    frames = video_frames.frame_count(seconds, engine.fps)
    if frames < engine.min_frames:      # the limits above already keep this from happening; the engine's floor is said anyway
        raise video_frames.VideoProblem(f"That part is {frames} pictures long and the engine needs {engine.min_frames}.")
    pose_at = request.get("pose_at")
    check_moment(pose_at, start, seconds, total)
    _, route = reading(start, frames, pose_at, total, engine.fps)
    took = estimate_seconds(route, engine)       # on the fastest Mac we timed
    return {"start": start, "seconds": round(seconds, 1), "frames": frames, "pose_at": pose_at,
            "estimate_seconds": took, "estimate": estimate_words(route, engine)}


FAR = 5.0              # seconds the pose may lie outside the part: every picture up to it is read and copied too


def check_moment(pose_at: float | None, start: float, seconds: float, total: float) -> None:
    """Refuse (`VideoProblem`) a moment to build the model from that is not in the video, or too far from the part."""
    if pose_at is None:
        return
    if pose_at > total:
        raise video_frames.VideoProblem(f"The video is {total:.1f} s long, so the model cannot be built from {pose_at:g} s.")
    if not start - FAR <= pose_at <= start + seconds + FAR:
        raise video_frames.VideoProblem(
            f"The model is built from {pose_at:g} s, too far from the part to copy ({start:g} to {start + seconds:g} s). "
            f"Pick a moment inside the part, or within {FAR:g} s of it.")


def reading(start: float, frames: int, pose_at: float | None, total: float, fps: float) -> tuple[float, Route]:
    """Which pictures a copy reads: (the second of the video the first one is at, the way through
    them). The part is `frames` pictures from `start`. With the model standing like another
    moment, `pose_at`, the pictures run on to reach it, if it is not inside the part already."""
    if pose_at is None:
        return start, Route(frames)
    pose = round((pose_at - start) * fps)
    pose = min(max(pose, -int(start * fps + 1e-6)), int((total - start) * fps + 1e-6))       # never outside the video
    low, high = min(0, pose), max(frames - 1, pose)
    return start + low / fps, Route(high - low + 1, pose=pose - low, first=-low, last=frames - 1 - low)


def clip_name(video: str, name: str = "") -> str:
    """What the copied move is called, from the video's file name ("Kangaroo hop.mp4" is
    "kangaroo-hop"). Dashes only: a name ending in "_b" would read as a second take of a move."""
    stem = Path(video).stem.split("__")[0]
    words = re.sub(r"[^a-z0-9]+", "-", (name or stem).lower()).strip("-")[:CLIP_LIMIT].strip("-")
    return words if words and words != "rigged" else "video"


# ----------------------------------------------------------------------------- files in output/

def resolve(output: Path, relative: str, suffixes: tuple[str, ...], what: str) -> Path:
    """A file a job may read: inside output/, existing, of the right kind."""
    root = Path(output).resolve()
    path = (root / _inside(relative)).resolve() if _inside(relative) else root
    if root not in path.parents or not path.is_file() or path.suffix.lower() not in suffixes:
        raise ValueError(f"not {what} in output/: {relative}")
    return path


def keep_video_upload(output: Path, name: Any, data: bytes) -> dict[str, Any]:
    """A video someone picked, kept as `videos/uploads/<name>__<id>.<ending>` once it has passed
    every check: its size, what the file really is, and that it opens and has pictures in it.
    One that fails is not kept. Returns {video: its path in output/, ...what `probe` found}."""
    video_frames.check_upload(name, data)
    suffix = Path(str(name)).suffix.lower()
    stem = re.sub(r"[^a-z0-9]+", "-", Path(str(name)).stem.lower()).strip("-")[:40] or "video"
    relative = f"{VIDEO_FOLDER}/{stem}__{os.urandom(4).hex()}{suffix}"
    path = Path(output) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    try:
        facts = video_frames.probe(path)
    except video_frames.VideoProblem:
        path.unlink(missing_ok=True)
        raise
    return {"video": relative, **facts}


def find_people(frames: list[Any]) -> list[list[Any]] | None:
    """Who is in each picture (`video_people.find_people`). Here by name so a test can stand in
    for the Mac's people finder."""
    return video_people.find_people(frames)


def people_at(video: Path, start: float, person: int | None = None, *, longest: int = video_frames.LONGEST_SIDE,
              frame: Any = None) -> dict[str, Any]:
    """Who is in the first frame of the part, and who is to be copied: {frame, shapes (left to
    right), people (what the form shows), person (the checked pick, or None when there is
    nothing to choose), choose (the words asking for a pick, when one is needed and missing)}.
    Without the people finder there is nobody to tell apart: people is empty, and a pick is
    refused in words. A pick that names nobody is refused too (`VideoProblem`)."""
    if frame is None:
        frame = video_frames.read_frames(video, start, 0.0, ACTIONMESH.fps, longest=longest)[0]
    # always looked at at the size the copy reads, so the form, the first frame and the copy count the same people
    small = video_frames.smaller(frame.size)
    found = find_people([frame if small == frame.size else frame.resize(small)])
    if found is not None and small != frame.size:
        from PIL import Image

        found = [[Image.fromarray(mask).resize(frame.size, Image.BILINEAR) for mask in found[0]]]
    if found is None:
        if person is not None:
            raise video_frames.VideoProblem(video_people.no_finder_words())
        return {"frame": frame, "shapes": [], "people": [], "person": None, "choose": None}
    shapes = video_people.people_in(found[0])
    people = video_people.describe(frame, shapes)
    choose = None
    try:
        person = video_people.pick(people, person)
    except video_frames.VideoProblem as problem:
        if person is not None:
            raise
        choose = str(problem)
    return {"frame": frame, "shapes": shapes, "people": people, "person": person, "choose": choose}


def need_person(output: Path, video: str, start: Any = 0, person: Any = None) -> int | None:
    """Refuse (`VideoProblem`) a video with two or more people in it and nobody picked, saying
    who is there. A second or so, so it is asked before the slow steps of a run. Returns the pick."""
    source = resolve(output, video, video_frames.VIDEO_SUFFIXES, "a video")
    asked = clean_request({"model": "not-yet.glb", "video": video, "start": start, "person": person})
    seen = people_at(source, asked["start"], asked["person"])
    if seen["choose"]:
        raise video_frames.VideoProblem(seen["choose"])
    return seen["person"]


def need_moment(output: Path, settings: dict[str, Any], *, copying: bool, engine: CopyEngine = ACTIONMESH) -> None:
    """Refuse (`VideoProblem`) a `pose_at` that will not do, before the slow steps of a run. `copying`:
    these are the settings of the copy itself, so the part is known."""
    if settings.get("pose_at") is None:
        return
    source = resolve(output, str(settings.get("video", "")), video_frames.VIDEO_SUFFIXES, "a video")
    request = clean_request({**settings, "model": "not-yet.glb"}, engine)
    facts = video_frames.probe(source)
    if copying:
        fit_part(request, facts, engine)
    else:
        check_moment(request["pose_at"], request["start"], engine.max_seconds, float(facts["seconds"]))


def _checksums(record: Any) -> set[str]:
    """Every file checksum in a licence record, and in the records it carries."""
    if isinstance(record, dict):
        own = {record["sha256"]} if isinstance(record.get("sha256"), str) else set()
        return own.union(*(_checksums(value) for value in record.values()))
    return set().union(*(_checksums(value) for value in record)) if isinstance(record, list) else set()


def built_at(output: Path, model: Path, video: Path) -> float | None:
    """The second of this very video the model was built from, or None: it was built from something
    else, or its records do not reach back that far. A model's record holds the checksum of its
    picture, and the picture's record (`frame_work`) holds the video's and the moment."""
    import json

    import autorig_api

    pictures = _checksums(autorig_api.source_record_for(model))
    if not pictures:
        return None
    of_video = None
    for beside in sorted((Path(output) / "images").glob("*__frame__*/*.provenance.json")):
        try:
            record = json.loads(beside.read_text(encoding="utf-8"))
            if record["operation"] != FRAME_KIND or record["output"]["sha256"] not in pictures:
                continue
            of_video = of_video or _sha(video)
            if record["video"]["sha256"] == of_video:
                return float(record["video"]["at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue                         # a record from before this was kept, or not one of ours
    return None


def know_the_pose(output: Path, request: dict[str, Any], model: Path, video: Path, facts: dict[str, Any],
                  engine: CopyEngine = ACTIONMESH) -> str | None:
    """Fill in `pose_at` for a model that was built from this very video, when nobody said and the
    part can be reached from there. Saying the start is saying so. Returns the words for it, or None
    when there is nothing to say."""
    if request["pose_at"] is not None:
        return None
    moment = built_at(output, model, video)
    if moment is None or abs(moment - request["start"]) < 1 / engine.fps:        # not a picture apart: the start
        return None
    try:
        fit_part({**request, "pose_at": moment}, facts, engine)
    except video_frames.VideoProblem:
        return None
    request["pose_at"] = round(moment, 2)
    return f"This model was built from this video at {moment:.1f} s, so the copy works back and on from there."


def plan(output: Path, raw: Any, engine: CopyEngine = ACTIONMESH) -> dict[str, Any]:
    """Everything that can be known before the run, for the form and for agents: the video's
    facts, the part that will be copied, how long it should take, and the licence words. Reads
    the files; starts nothing. ValueError (or VideoProblem) says what is wrong."""
    has_model = isinstance(raw, dict) and bool(raw.get("model"))      # "From a video" has no model yet
    request = clean_request(raw if has_model or not isinstance(raw, dict) else {**raw, "model": "not-yet.glb"}, engine)
    video = resolve(output, request["video"], video_frames.VIDEO_SUFFIXES, "a video")
    facts, known = video_frames.probe(video), None
    if has_model:
        model = resolve(output, request["model"], MODEL_SUFFIXES, "a 3D model")
        video_copy_glb.check_model(model.read_bytes())
        known = know_the_pose(output, request, model, video, facts, engine)
    part = fit_part(request, facts, engine)
    seen = people_at(video, request["start"], request["person"])
    # only when the model will be built from the first frame: a model they already have keeps its own hands
    overlap = [] if has_model or part["pose_at"] not in (None, part["start"]) else hands_over_body(seen["frame"], seen["shapes"])
    return {"video": {"path": request["video"], **facts}, **part, "fps": engine.fps,
            "people": seen["people"], "person": seen["person"], "choose_person": seen["choose"],
            "hands_over_body": overlap, "pose_words": known, "use_limit": USE_LIMIT, "model_hint": MODEL_HINT}


# ----------------------------------------------------------------------------- a clear moment
#
# "From a video" builds the model from the first frame, and a hand hanging against the body there is
# built stuck to it (`image_to_3dlab/video_hands.py`). `plan` says whose hands are; `clear_moment`
# looks for the nearest moment with both hands clear, to build the model from instead (`pose_at`).
# The whole part is still copied: the engine works back and on from there. It is a suggestion:
# nothing here refuses, changes or starts anything, and a copy onto a model you have never asks.

LOOK_BACK, LOOK_AHEAD = 1.5, 4.0       # seconds before the start, and after it (or to the end of a longer part)
LOOK_FPS = 10                          # ten looks a second, so the answer is a tidy tenth
HANDS_WORDS = "A hand overlaps the body at the start, so it may stretch when it moves away."


def find_joints(frames: list[Any]) -> list[list[dict[str, Any]]] | None:
    """Everybody's joints in each picture (`video_hands.find_joints`). Here by name so a test can
    stand in for the Mac's finder."""
    return video_hands.find_joints(frames)


def hands_over_body(frame: Any, shapes: list[Any]) -> list[int]:
    """Whose hands lie over their body in this frame, as numbers from the left (`people_at`).
    Empty when nobody's do, and when it cannot be told."""
    joints = find_joints([frame]) if shapes else None
    if not joints:
        return []
    looks = [video_hands.look(joints[0], mine, _others(shapes, number)) for number, mine in enumerate(shapes)]
    return [number for number, one in enumerate(looks, start=1) if one is not None and one.state == "touching"]


def _others(shapes: list[Any], number: int) -> Any:
    """Everybody's outline but one person's, together."""
    import numpy as np

    return np.logical_or.reduce([np.zeros(shapes[number].shape, bool), *shapes[:number], *shapes[number + 1:]])


def clear_moment(output: Path, raw: Any, engine: CopyEngine = ACTIONMESH) -> dict[str, Any]:
    """A better moment to build the model from, for the form and for agents: {start (as asked),
    hands_over_body, pose_at, words}. `pose_at` is the moment, or None when there is none to offer.
    `words` is None when the hands are clear already. It takes a few seconds, and only when a hand
    is over the body. ValueError (or VideoProblem) says what is wrong with the request."""
    asked = {**raw, "model": "not-yet.glb", "pose_at": None} if isinstance(raw, dict) else raw
    request = clean_request(asked, engine)
    source = resolve(output, request["video"], video_frames.VIDEO_SUFFIXES, "a video")
    facts = video_frames.probe(source)
    part = fit_part(request, facts, engine)
    seen = people_at(source, request["start"], request["person"])
    if seen["choose"]:
        raise video_frames.VideoProblem(seen["choose"])
    person = seen["person"] or 1
    told: dict[str, Any] = {"start": request["start"], "hands_over_body": False, "pose_at": None, "words": None}
    if person not in hands_over_body(seen["frame"], seen["shapes"]):
        return told
    found = _nearest_clear(source, request["start"], part["seconds"], person, facts)
    if found is None:
        return told | {"hands_over_body": True, "words": f"{HANDS_WORDS} No better moment was found close by."}
    return told | {"hands_over_body": True, "pose_at": found,
                   "words": f"{HANDS_WORDS} Both hands are clear at {found:g} s. The 3D model can be built from there, "
                            "and the whole part is still copied."}


def canvas_clear_words(told: dict[str, Any]) -> str:
    """What to set on a Video box to take the suggestion. '' without one."""
    return "" if told["pose_at"] is None else f"To do that, set Build model from to {told['pose_at']:g} on the Video box."


def _nearest_clear(source: Path, start: float, seconds: float, person: int, facts: dict[str, Any]) -> float | None:
    """The nearest moment with the person's hands clear, looking both ways from the start."""
    from concurrent.futures import ThreadPoolExecutor

    back = int(min(LOOK_BACK, start) * LOOK_FPS + 1e-6)
    ahead = int(min(max(LOOK_AHEAD, seconds), float(facts["seconds"]) - start) * LOOK_FPS + 1e-6)
    if back + ahead < 1:
        return None
    frames = video_frames.read_frames(source, round(start - back / LOOK_FPS, 2), (back + ahead) / LOOK_FPS, LOOK_FPS)
    with ThreadPoolExecutor(2) as both:         # two programs of the Mac's own, side by side
        people, joints = both.submit(find_people, frames), both.submit(find_joints, frames)
        found, bodies = people.result(), joints.result()
    if not found or not bodies:
        return None
    options = []
    # forwards from the start, then backwards from it: the same walk with the frames turned round
    for step, order in ((1, range(back, len(frames))), (-1, range(back, -1, -1))):
        at = list(order)
        followed = video_people.follow([frames[k] for k in at], [found[k] for k in at], person, LOOK_FPS, to_the_end=False)
        looks = [video_hands.look(bodies[k], *shapes) if kind == "good" else None
                 for k, shapes, kind in zip(at, followed.shapes, followed.kinds)]
        pick = video_hands.best(looks, LOOK_FPS)
        if pick is not None:
            options.append((pick, step))
    if not options:
        return None
    pick, step = min(options)                   # the nearest; as near both ways, the earlier one
    return round(start + step * pick / LOOK_FPS, 2)


def person_at(source: Path, start: float, person: int | None, pose_at: float, total: float,
              fps: float = ACTIONMESH.fps) -> int | None:
    """The number, at `pose_at`, of the person who was `person` at the start of the part: people
    can swap sides or walk in between the two. None when there is nobody to tell apart there.
    `VideoProblem` when nobody was picked and it matters, or the person cannot be followed that far."""
    begin, route = reading(start, 1, pose_at, total, fps)
    frames = video_frames.read_frames(source, begin, (route.pictures - 1) / fps, fps)
    found = find_people(frames)
    if not found or not video_people.people_in(found[route.first]):
        return None
    person = video_people.pick(video_people.describe(frames[route.first], video_people.people_in(found[route.first])), person) or 1
    step = 1 if route.pose >= route.first else -1
    order = list(range(route.first, route.pose + step, step))
    followed = video_people.follow([frames[k] for k in order], [found[k] for k in order], person, fps,
                                   moments=[(k - route.first) / fps for k in order])
    there, mine = video_people.people_in(found[route.pose]), followed.shapes[-1][0]
    if len(there) < 2:
        return None
    return max(range(len(there)), key=lambda one: int((there[one] & mine).sum())) + 1


# ----------------------------------------------------------------------------- the record

def licence_block(engine: CopyEngine = ACTIONMESH, source: dict[str, Any] | None = None) -> dict[str, Any]:
    """The licence a copied move carries: the engine's reviewed profile, with the licence of the
    model it was made from named beside it and its conditions kept. Always research-only."""
    profile = engine.licence
    block: dict[str, Any] = {"name": profile.license_name, "url": profile.license_url,
                             "conditions": list(profile.conditions), "use_limit": USE_LIMIT}
    theirs = (source or {}).get("license")
    if isinstance(theirs, dict) and theirs.get("name"):
        block["name"] = f"{profile.license_name} + {theirs['name']}"
        block["conditions"] += [term for term in theirs.get("conditions", []) if term not in block["conditions"]]
        if theirs.get("verified") is False:
            block["verified"] = False
    else:
        block["name"] = f"{profile.license_name} + {theirs or 'the model: licence not checked'}"
        block["verified"] = False
        block["conditions"].append("The model it was made from has no licence record: check that one yourself.")
    return block


def parts_used(engine: CopyEngine = ACTIONMESH, remover: str | None = None, people: bool = False) -> list[dict[str, Any]]:
    """Everything a copy ran through, each with its own licence: the three models in the
    download, the port's code, Meta's code it ports, the background remover, and the Mac's
    people finder when one person was picked out of several."""
    used = [{"part": part.label, "does": part.does, "model": part.repo, "revision": part.revision,
             "licence": part.licence, "licence_url": part.licence_url,
             "classification": part.classification} for part in engine.parts]
    used.append({"part": "code", "does": "Runs the models on a Mac.", "model": engine.code_repo,
                 "revision": engine.code_commit, "licence": engine.code_licence,
                 "licence_url": engine.licence.license_url, "classification": RESEARCH_ONLY})
    used.append({"part": "Meta's own code", "does": "What the Mac code is a port of. Not run here.",
                 "model": engine.upstream_repo, "revision": engine.upstream_commit, "licence": FAIR,
                 "licence_url": engine.licence.license_url, "classification": RESEARCH_ONLY})
    if remover:
        used.append({"part": "background remover", "does": "Clears the background of each frame.",
                     "model": f"rembg/{remover}", "licence": MATTE_LICENSES.get(remover, "see the remover's card"),
                     "classification": "commercial-clear"})
    if people:
        used.append({"part": "people finder", "does": "Finds the people in each frame, so one can be followed.",
                     "model": video_people.FINDER, "licence": "Part of macOS. Runs on this Mac; nothing is sent anywhere.",
                     "classification": "commercial-clear"})
    return used


def copy_record(job: Any, facts: dict[str, Any], *, moving: bool, remover: str | None = None) -> dict[str, Any]:
    """The record beside a file a copy made. It has the shape a rigged model's record has (the
    Library links it to its model by `input.sha256`), and says research-only at the top."""
    engine, request, part = job.engine, job.request, job.part
    record: dict[str, Any] = {
        "schema_version": 1,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tool": job.tool,
        "input": {"name": Path(request["model"]).name, "path": request["model"], "sha256": job.model_sha,
                  "source": "generated" if job.source_record else "uploaded"},
        "video": {"path": request["video"], "sha256": job.video_sha, "start": part["start"],
                  "seconds": part["seconds"], "frames": part["frames"], "fps": engine.fps,
                  "its_own": {k: job.video_facts[k] for k in ("width", "height", "fps", "seconds")}},
        "license": licence_block(engine, job.source_record),
        "classification": RESEARCH_ONLY,
        "rig": {"tool": ENGINE_NAME, "kind": "copied-video", "joints": facts["joints"],
                "note": NOT_A_SKELETON, "license": {"name": engine.licence.license_name,
                                                    "url": engine.licence.license_url, "model": engine.repo}},
        "making": {"engine": engine.id, "label": engine.label, "route": engine.route, "repo": engine.repo,
                   "revision": engine.revision, "code": engine.code_repo, "code_commit": engine.code_commit,
                   "seed": request["seed"], "steps": engine.steps, "windows": stretches(job.route, engine),
                   "notes": list(job.notes)},
        "parts": parts_used(engine, remover, people=bool(request.get("person"))),
        "source_record": job.source_record,
    }
    if part.get("pose_at") is not None:
        record["video"]["pose_at"] = part["pose_at"]          # the second of the video the model stands like
    if request.get("person"):
        record["video"]["person"] = {"number": request["person"], "counted": "from the left, in the first frame of the part",
                                     "found_with": video_people.FINDER}
    if moving:
        record["motion"] = {"preset": job.clip, "label": job.clip.replace("-", " "), "made_with": ENGINE_NAME,
                            "license": {"name": engine.licence.license_name, "url": engine.licence.license_url,
                                        "classification": RESEARCH_ONLY, "use_limit": USE_LIMIT},
                            "seconds": facts["seconds"], "frames": facts["frames"], "fps": engine.fps,
                            "loop": False, "in_place": False}
    return record


# ----------------------------------------------------------------------------- the studio

def not_installed_words(engine: CopyEngine = ACTIONMESH) -> str:
    return (f"{NAME} is not installed. Setup has it: {engine.size} in all. {USE_LIMIT}")


def defaults_payload(engine: CopyEngine = ACTIONMESH) -> dict[str, Any]:
    """What the "Copy a video" form needs to draw itself. `GET /api/copy-video/defaults`."""
    absent = missing(engine)
    profile = engine.licence
    return {
        "engine": engine.id, "name": NAME, "label": engine.label, "hint": HINT, "model_hint": MODEL_HINT,
        "from_video_hint": FROM_VIDEO_HINT, "not_a_skeleton": NOT_A_SKELETON,
        "supported": supported(), "not_here": None if supported() else APPLE_ONLY,
        "installed": not absent, "missing": absent, "setup_id": engine.setup_id, "download_size": engine.size,
        "not_installed": not_installed_words(engine),
        "use_limit": USE_LIMIT,
        "limits": {"min_seconds": engine.min_seconds, "max_seconds": engine.max_seconds,
                   "default_seconds": engine.default_seconds, "fps": engine.fps, "min_frames": engine.min_frames,
                   "upload_mb": video_frames.UPLOAD_LIMIT // (1024 * 1024), "max_seed": engine.max_seed},
        "kinds": [video_frames.KIND_NAMES[kind] for kind in ("mp4", "mov", "webm")],
        "accept": ",".join(video_frames.VIDEO_SUFFIXES) + ",video/mp4,video/quicktime,video/webm",
        "parts": [{"label": part.label, "does": part.does, "gb": part.gb, "licence": part.licence}
                  for part in engine.parts],
        "license": {"name": profile.license_name, "url": profile.license_url,
                    "classification": profile.classification},
    }


# ----------------------------------------------------------------------------- the first frame

FRAME_KIND = "video-frame"
FRAME_SIDE = 2048       # the first frame is a 3D engine's picture: kept larger than the frames the copy reads


def studio_cutter() -> tuple[Any, str]:
    """The studio's own background remover, loaded once for a whole video: (cut, its name)."""
    from image_to_3dlab import matte

    session = matte.new_session()
    return (lambda picture: matte.cut_out(picture, session)[0]), getattr(session, "model_name", matte.matte_model())


def frame_work(output: Path, video: str, start: Any = 0, cut: Any = None, person: Any = None, pose_at: Any = None):
    """The tool job behind a Video box and "From a video": the first frame of the part, its
    background cleared, as a picture in output/images/. A 3D engine builds from it, so the model
    starts standing as the video does. With `pose_at`, the frame at that moment instead, and the
    copy works outwards from there. With more than one person in it, `person` (from 1, left
    to right) says who: the picture shows only them, and with nobody picked it is refused."""
    import tool_jobs

    source = resolve(output, video, video_frames.VIDEO_SUFFIXES, "a video")
    asked = clean_request({"model": "not-yet.glb", "video": video, "start": start, "person": person, "pose_at": pose_at})
    begin, who, moment = asked["start"], asked["person"], asked["pose_at"]
    moment = None if moment == begin else moment

    def work(job: Any) -> dict[str, Any]:
        job.emit("Reading the first frame" if moment is None else f"Reading the frame at {moment:g} s", 20)
        at, number = begin, who
        if moment is not None:
            total = float(video_frames.probe(source)["seconds"])
            check_moment(moment, begin, ACTIONMESH.max_seconds, total)      # how much is copied is not known here
            first, route = reading(begin, 1, moment, total, ACTIONMESH.fps)
            at = first + route.pose / ACTIONMESH.fps        # the very frame the copy starts from, not one beside it
            number = person_at(source, begin, who, moment, total)
        frame = video_frames.read_frames(source, at, 0.0, ACTIONMESH.fps, longest=FRAME_SIDE)[0]
        seen = people_at(source, at, number, frame=frame)
        if seen["choose"]:
            raise video_frames.VideoProblem(seen["choose"])
        job.emit("Cutting out the background", 50)
        cutter = cut or studio_cutter()[0]
        cleared = video_frames.cut_frames([frame], cutter)
        if seen["person"]:
            cleared = [video_people.cut_one(cleared[0], seen["shapes"], seen["person"])]
        video_frames.check_subject(cleared, ACTIONMESH.fps)
        target = tool_jobs.made_path(output, "images", tool_jobs.stem_of(source), "frame", ".png")
        target.parent.mkdir(parents=True, exist_ok=True)
        cleared[0].save(target, "PNG")
        # which moment of which video, so a copy onto the model built from this picture knows its pose (`built_at`)
        tool_jobs.carry_provenance(output, source, target, FRAME_KIND,
                                   {"video": {"sha256": _sha(source), "at": round(at, 3)}})
        return {"picture": tool_jobs.rel(output, target)}
    return work


# ----------------------------------------------------------------------------- the job
#
# Copying a video is an Animate job (`autorig_api.ANIMATE_JOBS`), as making a move is: the same
# one-at-a-time rule as a rig, and the same status, events and cancel (`/api/animate/<id>/...`).
# `autorig_api` is imported inside these functions: the runner imports this module from the
# engine's own environment, which has none of the studio's.

JOB_KIND = "copy-video"
STUDIO_TOOL, AGENT_TOOL = "studio: Copy a video", "agent: copy_video"
FRAMES_PCT, LOADED_PCT, SAVING_PCT = 15.0, 20.0, 96.0     # how far along the bar is after each stage


def build_command(job_dir: Path, model: Path, frames: Path, work: Path, request: dict[str, Any],
                  engine: CopyEngine = ACTIONMESH, tool: str = STUDIO_TOOL, route: Route | None = None) -> list[str]:
    """The runner's argument list, as a pure function so a test can read it without a model."""
    outwards = [] if route is None or route.plain else ["--pose", str(route.pose), "--keep", str(route.first), str(route.last)]
    return [str(engine.python), str(RUNNER), "--engine", engine.id, "--model", str(model),
            "--frames", str(frames), "--out", str(work), "--fps", f"{engine.fps:g}",
            "--seed", str(request["seed"]), "--tool", tool, *outwards]


def read_event(line: str) -> dict[str, Any] | None:
    return moves_api.read_event(line)


def progress_of(event: dict[str, Any]) -> dict[str, Any] | None:
    """What a runner event means for the progress card: how far along, and a line to show."""
    kind = event.get("event")
    if kind == "loading":
        return {"phase": "loading", "overall_pct": FRAMES_PCT + 1, "message": "Loading the engine"}
    if kind == "reading":
        return {"phase": "reading", "overall_pct": LOADED_PCT, "message": "Reading the model's shape"}
    if kind == "step":
        total = max(1, int(event.get("windows") or 1))
        window = min(total, max(1, int(event.get("window") or 1)))
        share = (window - 1 + int(event.get("step") or 0) / max(1, int(event.get("total") or 1))) / total
        return {"phase": "copying", "overall_pct": round(LOADED_PCT + (SAVING_PCT - LOADED_PCT) * min(1.0, share), 1),
                "message": "Copying the movement" + (f": part {window} of {total}" if total > 1 else "")}
    if kind == "saving":
        return {"phase": "saving", "overall_pct": SAVING_PCT, "message": "Fitting the skin and saving"}
    if kind == "note":
        return {"phase": "note", "message": str(event.get("note") or "")}
    if kind == "problem":
        return {"phase": "problem", "message": str(event.get("error") or "")}
    return None


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_job(raw: Any, engine: CopyEngine = ACTIONMESH, *, manager: Any = None, output: Path | None = None,
               by_agent: bool = False) -> Any:
    """Check everything that can be checked in seconds (the request, the model, the video and
    the part of it), then claim the Animate queue. ValueError: refused as asked; RuntimeError: an
    Animate job is already running. Nothing is started yet, and nothing is written when refused."""
    import autorig_api

    manager = manager or autorig_api.ANIMATE_JOBS
    output = Path(output) if output is not None else manager.output_root.parent
    request = clean_request(raw, engine)
    model = resolve(output, request["model"], MODEL_SUFFIXES, "a 3D model")
    video = resolve(output, request["video"], video_frames.VIDEO_SUFFIXES, "a video")
    data = model.read_bytes()
    video_copy_glb.check_model(data)
    facts = video_frames.probe(video)
    known = know_the_pose(output, request, model, video, facts, engine)
    part = fit_part(request, facts, engine)
    begin, route = reading(part["start"], part["frames"], part["pose_at"], float(facts["seconds"]), engine.fps)
    seen = people_at(video, request["start"], request["person"])
    if seen["choose"]:
        raise video_frames.VideoProblem(seen["choose"])
    request["person"] = seen["person"]
    with manager.lock:
        if manager.busy():
            raise RuntimeError("an Animate job is already running")
        stem = autorig_api._slug(model.stem)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        directory, suffix = manager.output_root / f"{stem}__rig__{stamp}", 2
        while directory.exists():
            directory = manager.output_root / f"{stem}__rig__{stamp}-{suffix}"
            suffix += 1
        (directory / "input").mkdir(parents=True)
        source = directory / "input" / "source.glb"
        source.write_bytes(data)
        clip = clip_name(request["video"], request["name"])
        result = directory / f"{stem}_{clip}.glb"
        tool = AGENT_TOOL if by_agent else STUDIO_TOOL
        work, frames = directory / "steps" / "copy", directory / "input" / "frames"
        handed, taken = video_copy_glb.without_required(data)
        prepared = source
        if taken:
            prepared = directory / "input" / "prepared.glb"
            prepared.write_bytes(handed)
        job = autorig_api.AnimateJob(
            uuid.uuid4().hex, JOB_KIND, directory, result,
            [(build_command(directory, prepared, frames, work, request, engine, tool, route), REPO)],
            part["estimate_seconds"], {"name": stem, "request": dict(request)})
        job.request, job.engine, job.part, job.tool, job.clip = request, engine, part, tool, clip
        job.begin, job.route = begin, route
        job.output, job.video_path, job.video_facts, job.frames_dir, job.work_dir = output, video, facts, frames, work
        job.rigged = directory / f"{stem}_rigged.glb"
        job.taken, job.notes, job.made = taken, [known] if known else [], None
        job.alone = len(seen["people"]) == 1        # one person at the start: somebody may still walk in later
        job.model_sha, job.video_sha = hashlib.sha256(data).hexdigest(), _sha(video)
        job.source_record = autorig_api.source_record_for(model)
        return manager._claim(job)


def status_payload(job: Any) -> dict[str, Any]:
    """A copy job's status: the Animate one, plus what was asked and what it made."""
    return {"status": job.status, "kind": job.kind, "log_tail": "\n".join(job.log_lines)[-4000:],
            "last_event": job.events[-1] if job.events else None,
            "model": job.request["model"], "video": job.request["video"], "seed": job.request["seed"],
            "person": job.request.get("person"), **job.part, "made": job.made, "use_limit": USE_LIMIT}


class Cancelled(RuntimeError):
    """The job was stopped while the frames were being read."""


def follow_one(job: Any, frames: list[Any]) -> Any:
    """The one person to copy, followed through the part (`video_people.Followed`), or None when
    the whole subject is copied. Before the background remover, so a person who cannot be
    followed is refused in seconds.

    That is the person who was picked. With nobody picked because only one was there at the
    start, somebody may still walk in: then it is the one who was there first, and the note says
    so. If those two cannot be told apart, both stay in, as they always did, and the note warns."""
    fps, picked, before = job.engine.fps, job.request.get("person"), job.route.first
    if not picked and not job.alone:
        return None
    job.emit({"phase": "frames", "overall_pct": 1,
              "message": "Following the person you picked" if picked else "Looking for anyone else in the video"})
    found = find_people(frames)
    # who is who is known at the start of the part. With pictures ahead of it, the walk goes back
    # to the first of them and forward again; the way forward is the one that is kept
    order = [*range(before, 0, -1), *range(len(frames))]
    moments = [(number - before) / fps for number in order]

    def follow(person: int) -> Any:
        assert found is not None
        followed = video_people.follow([frames[k] for k in order], [found[k] for k in order], person, fps, moments=moments)
        return video_people.Followed(followed.shapes[before:], followed.kinds[before:], followed.colours)

    if picked:
        if found is None:
            raise video_frames.VideoProblem(video_people.no_finder_words())
        return follow(picked)
    joined = video_people.joined_at([found[k] for k in order] if found else [], fps)
    if joined is None:
        return None
    came = f"Someone else comes into the picture {video_frames.into_the_part(moments[joined])}."
    try:
        followed = follow(1)
    except video_frames.VideoProblem:
        job.notes.append(f"{came} The two could not be told apart, so both were left in and the copy may go wrong "
                         "from there. Pick a part with one person in it.")
        return None
    job.request["person"] = 1
    job.notes.append(f"{came} Only the person who was there from the start is copied.")
    return followed


def prepare_frames(job: Any, cut: Any = None) -> str | None:
    """Stage one, here in the studio: the part of the video as cut-out pictures in the job's own
    folder, checked. Returns the remover's name. VideoProblem says what is wrong with the video."""
    engine, route = job.engine, job.route
    job.emit({"phase": "frames", "overall_pct": 1, "message": "Reading the video"})
    frames = video_frames.read_frames(job.video_path, job.begin, (route.pictures - 1) / engine.fps, engine.fps)
    followed = follow_one(job, frames)
    remover = None
    if cut is None:
        cut, remover = studio_cutter()

    def tell(done: int, total: int) -> None:
        if job.cancel_requested:
            raise Cancelled()
        job.emit({"phase": "frames", "overall_pct": round(1 + (FRAMES_PCT - 1) * done / total, 1),
                  "message": f"Cutting out frame {done} of {total}"})

    cleared = video_frames.cut_frames(frames, cut, tell)
    if followed is not None:
        cleared = video_people.cut_people(cleared, followed)
    job.notes += video_frames.check_subject(cleared, engine.fps, pose=route.pose, before=route.first)
    for note in job.notes:
        job.append_log(note)
    video_frames.save_frames(cleared, job.frames_dir)
    cleared[route.pose].save(job.directory / "input" / "first-frame.png", "PNG")       # the one the model stands like
    return remover


def finish(job: Any, remover: str | None = None) -> dict[str, Any]:
    """Stage three: what the engine wrote becomes the two files a rigged asset has, each with
    its record. ValueError when the engine's file is not a model with a skin and a move."""
    from image_to_3dlab.provenance import set_glb_generator, write_provenance

    made = job.work_dir / "animated.glb"
    if not made.is_file():
        raise ValueError("the engine wrote no file")
    data = video_copy_glb.with_required(made.read_bytes(), job.taken)
    facts = video_copy_glb.move_facts(data)
    job.result.write_bytes(data)
    job.rigged.write_bytes(video_copy_glb.standing_still(data))
    for file, moving in ((job.rigged, False), (job.result, True)):
        set_glb_generator(file)
        write_provenance(file.with_suffix(".provenance.json"),
                         copy_record(job, facts, moving=moving, remover=remover), output_root=job.output)
    shutil.rmtree(job.frames_dir, ignore_errors=True)            # 50 to 120 pictures nobody reads again
    shutil.rmtree(job.work_dir, ignore_errors=True)
    (job.directory / "input" / "prepared.glb").unlink(missing_ok=True)
    return facts


def run_job(job: Any, manager: Any = None, command: list[str] | None = None, cut: Any = None) -> None:
    """Drive one copy to its end: the frames, the engine, the two files and their records."""
    import autorig_api

    from image_to_3dlab import processes

    manager = manager or autorig_api.ANIMATE_JOBS
    problem = None

    def fail(message: str, **extra: Any) -> None:
        job.status = "error"
        job.emit({"phase": "error", "message": message, **extra})
        autorig_api.write_history(job, manager, message)

    try:
        job.status = "running"
        job.emit({"phase": "queued", "overall_pct": 0, "message": f"Starting {NAME}"})
        if command is None:
            check_ready(job.engine)
            command = job.commands[0][0]
        remover = prepare_frames(job, cut)
        job.process = subprocess.Popen(
            command, cwd=str(REPO), env=processes.child_env(HF_HUB_OFFLINE="1"), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, bufsize=1, **processes.TEXT_PIPE, **processes.group_popen_kwargs())
        job.directory.joinpath("pid").write_text(processes.pid_record(job.process.pid), encoding="utf-8")
        assert job.process.stdout is not None
        for raw in job.process.stdout:
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            event = read_event(line)
            if event is None:
                job.append_log(line)
                continue
            if event["event"] == "problem":
                problem = str(event.get("error") or "")
                job.append_log(problem)
            shown = progress_of(event)
            if shown:
                job.emit(shown)
        code = job.process.wait()
        if job.cancel_requested:
            raise Cancelled()
        if code != 0:
            reason = problem or next((line for line in reversed(job.log_lines) if line.strip()), None) \
                or f"the engine stopped with code {code}"
            fail(reason, log_tail="\n".join(job.log_lines)[-6000:])
            return
        facts = finish(job, remover)
        relative = job.result.relative_to(job.output).as_posix()
        job.made = {"path": relative, "rigged": job.rigged.relative_to(job.output).as_posix(), "clip": job.clip,
                    "seconds": facts["seconds"], "frames": facts["frames"], "joints": facts["joints"]}
        # the done event goes out before the status flips: whoever polls the status reads the last event
        job.emit({"phase": "done", "overall_pct": 100, "kind": job.kind, "humanoid": False,
                  "message": f"Copied. It is in the Library as a new version, playing “{job.clip}”.",
                  "path": relative, "rigged": job.made["rigged"], "clip": job.clip,
                  "result_url": autorig_api.served_url(job.result), "size_bytes": job.result.stat().st_size,
                  "use_limit": USE_LIMIT, **({"note": " ".join(job.notes)} if job.notes else {})})
        job.status = "done"
    except Cancelled:
        job.status = "cancelled"
        job.emit({"phase": "error", "message": "Cancelled"})
    except MissingEngine as exc:
        job.status = "error"
        job.emit({"phase": "error", "message": str(exc), "needs_setup": True, "setup_id": job.engine.setup_id})
    except (video_frames.VideoProblem, ValueError) as exc:
        fail(str(exc))
    except Exception as exc:
        fail(f"{type(exc).__name__}: {exc}")
    finally:
        job.directory.joinpath("pid").unlink(missing_ok=True)
        if job.process is not None and job.process.poll() is None:
            try:
                processes.terminate_group(job.process.pid)
                job.process.wait(timeout=30)
            except Exception as cleanup_exc:
                job.append_log(f"cleanup warning: {cleanup_exc}")
        if job.status != "done":
            # a run that made nothing leaves no half-made version in the Library; its log stays in the history
            shutil.rmtree(job.directory, ignore_errors=True)
        manager.finish(job)


def start(raw: Any, engine: CopyEngine = ACTIONMESH, *, manager: Any = None, output: Path | None = None,
          by_agent: bool = False) -> Any:
    """Check the request, then copy in the background. ValueError: refused as asked;
    RuntimeError: an Animate job is already running."""
    job = create_job(raw, engine, manager=manager, output=output, by_agent=by_agent)
    threading.Thread(target=run_job, args=(job, manager), daemon=True, name=f"copy-video-{job.id[:8]}").start()
    return job


def started_payload(job: Any) -> dict[str, Any]:
    """What the caller is told when a copy starts: where to follow it, the part, the estimate
    and the licence words, before a minute of work is done."""
    return {"job_id": job.id, "kind": job.kind, "engine": job.engine.id, "seed": job.request["seed"],
            "person": job.request.get("person"), **job.part,
            "use_limit": USE_LIMIT, "events_url": f"/api/animate/{job.id}/events",
            "status_url": f"/api/animate/{job.id}/status"}
