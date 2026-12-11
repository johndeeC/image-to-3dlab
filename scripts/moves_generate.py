#!/usr/bin/env python3
"""Make a move from a description with NVIDIA Kimodo, saved into Your moves with its licence record.

Runs inside the move maker's own environment (`vendor/moves/.venv`, made by
`bootstrap_moves.py`), because that is where PyTorch and what Kimodo imports live. The studio
starts it for "Describe a move"; it also works by hand:

    vendor/moves/.venv/bin/python scripts/moves_generate.py \\
        --description "a person waves hello with the right hand" --seconds 3
    vendor/moves/.venv/bin/python scripts/moves_generate.py \\
        --description "a person walks forward" --seconds 4 --repeats --in-place --tries 2 --seed 7

`--repeats` marks a move that loops round and round, like a walk; leave it off for a one-off
like a jump. `--in-place` marks one that stays on the spot. Both are notes for Animate, which
trims the loop and holds the character in place when the move is played.

It never downloads anything. Every file must already be on disk, at the revision we pinned
(Setup, or the bootstrap); if one is not, it stops and says what is missing and how big it is.
Kimodo and its text reader would fetch missing models by themselves: this checks first, then
gives them a folder of links to exactly the pinned files and pins the process offline.

NVIDIA's own foot-slide fixer is left off: it is C++ for Intel chips and does not build on
Apple ones. Animate plants the feet itself when the move is played.

Each try is checked (the right shape, every value a real number), packed, and saved under
`--out` as `<name>__<time>/move.npz` with `move.provenance.json` beside it: the description,
the seed, what made it and the licence of every part. Try n uses seed + n - 1.

It runs on Metal, the Mac's graphics path. Without Metal it runs on the processor and says so.

Progress goes to standard output as one JSON object per line, which is what the studio reads.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import moves_api

from image_to_3dlab import moves, weight_gate

VIEW = "hub"                   # vendor/moves/hub: links to the pinned weights, never the download itself
OUTPUT_ROOT = REPO / "output" / "moves"
READER_DIM = 4096              # the size of what the text reader hands the move model
READER_DTYPE = "bfloat16"      # how the reader's numbers are held: half the memory, and what Kimodo uses
LENGTH_SLACK = 2               # frames a move may come out longer or shorter than asked
# Settings that would send Kimodo or its reader somewhere other than the pinned files.
DROPPED = ("CHECKPOINT_DIR", "TEXT_ENCODERS_DIR", "HUGGINGFACE_CACHE_DIR", "TEXT_ENCODER_URL", "TEXT_ENCODER")


class MoveProblem(RuntimeError):
    """A try that did not come out as a move. Said, skipped, and the rest still get made."""


def say(event: str, **fields: Any) -> None:
    print(json.dumps({"event": event, **fields}, separators=(",", ":"), ensure_ascii=False), flush=True)


# ----------------------------------------------------------------------------- before any model

def local_weights(engine: moves_api.MoveEngine, hub: Path | None = None) -> Path:
    """The Hugging Face cache that holds every part, at the revisions we pinned. Refuses, naming
    the engine, route and size, when anything is missing. Looks; never downloads."""
    absent = [item for part in engine.parts for item in moves_api.part_missing(part, hub)]
    if absent:
        weight_gate.refuse_hub_download(
            backend=f"{moves_api.NAME} ({engine.label})", route=engine.route, size=engine.size,
            detail="Missing: " + ", ".join(absent) + ". Open Setup, or run scripts/bootstrap_moves.py.")
    wrong = moves_api.code_missing(engine)
    if wrong:
        raise SystemExit(f"{moves_api.NAME}: {wrong[0]} (it belongs in {engine.code}). "
                         "Open Setup, or run scripts/bootstrap_moves.py.")
    return weight_gate.hub_dir(hub)


def weights_view(engine: moves_api.MoveEngine, hub: Path, root: Path | None = None) -> Path:
    """`root`/hub: a Hugging Face cache holding links to exactly the files we pinned, and nothing
    else. Kimodo and its reader ask for each model by name, and a name means "whatever this cache
    calls current": here that is always our revision, whatever the real cache has since fetched."""
    view = (root or engine.environment) / VIEW
    for part in engine.parts:
        model = view / f"models--{part.repo.replace('/', '--')}"
        (model / "refs").mkdir(parents=True, exist_ok=True)
        (model / "refs" / "main").write_text(part.revision, encoding="utf-8")
        for name in part.needs:
            source = (moves_api.part_folder(part, hub) / name).resolve()
            target = model / "snapshots" / part.revision / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink() and target.resolve() == source:
                continue
            if target.is_symlink() or target.exists():
                target.unlink()
            target.symlink_to(source)
    return view


def offline_settings(view: Path) -> dict[str, str]:
    """What the process is told so that nothing can reach the network or another cache."""
    return {
        "HF_HUB_CACHE": str(view), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "LOCAL_CACHE": "true",                    # Kimodo's own switch: without it, it asks online every run
        "PYTORCH_ENABLE_MPS_FALLBACK": "1",       # a few operations have no Metal version yet
        "TOKENIZERS_PARALLELISM": "false",
        # the log is for people: no progress bars, no table of every layer loaded
        "HF_HUB_DISABLE_PROGRESS_BARS": "1", "TRANSFORMERS_VERBOSITY": "error",
    }


def go_offline(view: Path, environ: Any = None) -> None:
    """Pin the process to `view` and offline. Before PyTorch, Hugging Face or Kimodo is imported:
    they read these once, when first imported."""
    environ = os.environ if environ is None else environ
    for name in DROPPED:
        environ.pop(name, None)
    environ.update(offline_settings(view))


def check_clip(turns: Any, joints: Any, frames: int) -> tuple[Any, Any]:
    """What the model answered, as one take: [frames, 77, 3, 3] turns and [frames, 77, 3] joint
    positions. MoveProblem when it is not a move: the wrong shape, the wrong length, or a value
    that is not a number."""
    import numpy as np

    turns, joints = np.asarray(turns), np.asarray(joints)
    if turns.ndim == 5 and joints.ndim == 4 and len(turns) and len(joints):       # [takes, ...]: the first
        turns, joints = turns[0], joints[0]
    if turns.ndim != 4 or turns.shape[1:] != (moves.JOINTS, 3, 3) or joints.shape != (turns.shape[0], moves.JOINTS, 3):
        raise MoveProblem(f"it came out the wrong shape ({turns.shape} and {joints.shape}), so it was dropped")
    if abs(turns.shape[0] - frames) > LENGTH_SLACK or turns.shape[0] < moves.MIN_FRAMES:
        raise MoveProblem(f"it came out {turns.shape[0]} frames long, not the {frames} asked, so it was dropped")
    if not (np.isfinite(turns).all() and np.isfinite(joints).all()):
        raise MoveProblem("it came out with values that are not numbers, so it was dropped")
    square = np.einsum("...ji,...jk->...ik", turns.astype(np.float64), turns.astype(np.float64))
    if np.abs(square - np.eye(3)).max() > 0.05:
        raise MoveProblem("its joints came out skewed, not turned, so it was dropped")
    return turns.astype(np.float32), joints.astype(np.float32)


def steps_reporter(report: Callable[[int, int], None]) -> Callable[[Iterable[Any]], Iterator[Any]]:
    """What Kimodo is given in place of its progress bar: walks the steps and reports each."""
    def walk(steps: Iterable[Any]) -> Iterator[Any]:
        steps = list(steps)
        for done, step in enumerate(steps, start=1):
            yield step
            report(done, len(steps))
    return walk


# ----------------------------------------------------------------------------- the model

class Mover:
    """Kimodo through its own code: words in, one take of a move out."""

    def __init__(self, model: Any, seed_with: Callable[[int], None]):
        self.model, self.seed_with = model, seed_with

    def make(self, request: dict[str, Any], *, seed: int,
             progress: Callable[[int, int], None] | None = None) -> tuple[Any, Any]:
        walk = steps_reporter(progress or (lambda done, total: None))
        # Kimodo takes a progress hook but, on the path we call, does not pass it on to the loop
        # that does the work (kimodo_model.py at our commit). Hand it to that loop ourselves.
        loop = getattr(self.model, "_generate", None)
        if loop is not None:
            self.model._generate = lambda *args, **options: loop(*args, **{**options, "progress_bar": walk})
        try:
            self.seed_with(seed)
            made = self.model(
                [request["prompt"]], [request["frames"]], constraint_lst=[],
                num_denoising_steps=request["steps"], num_samples=1, multi_prompt=True,
                num_transition_frames=5,
                post_processing=False,           # the foot-slide fixer: not built on Apple chips
                return_numpy=True, progress_bar=walk)
        finally:
            if loop is not None:
                del self.model._generate         # back to Kimodo's own
        return made["global_rot_mats"], made["posed_joints"]


def load_mover(engine: moves_api.MoveEngine, device: str) -> Mover:
    """The models, from files on disk. The only place PyTorch and Kimodo are imported."""
    os.environ["TEXT_ENCODER_DEVICE"] = device
    if str(engine.code) not in sys.path:
        sys.path.insert(0, str(engine.code))
    import warnings

    # notes from libraries to their own developers, not news for whoever is making a move
    warnings.filterwarnings("ignore", category=FutureWarning)
    warnings.filterwarnings("ignore", category=UserWarning)
    import huggingface_hub.constants as hub_settings
    import kimodo
    import torch

    # seconds now, against a download or a wrong model minutes in
    view = os.environ.get("HF_HUB_CACHE")
    if not hub_settings.HF_HUB_OFFLINE or str(hub_settings.HF_HUB_CACHE) != view:
        raise SystemExit(f"{moves_api.NAME}: could not pin Hugging Face offline to {view}. Nothing was made.")
    if Path(kimodo.__file__).resolve().parents[1] != engine.code.resolve():
        raise SystemExit(f"{moves_api.NAME}: another copy of Kimodo is installed ({kimodo.__file__}). "
                         f"It must run from {engine.code}. Nothing was made.")
    from kimodo.model.llm2vec.llm2vec_wrapper import LLM2VecEncoder
    from kimodo.model.load_model import load_model
    from transformers.utils import logging as reader_log

    reader_log.disable_progress_bar()
    add_on, tuned = engine.parts[2].repo, engine.parts[3].repo
    reader = LLM2VecEncoder(add_on, tuned, READER_DTYPE, READER_DIM, device=device)
    # On the processor first: the model carries a few 64-bit tables, which Metal cannot hold.
    model = load_model(engine.model_name, device="cpu", default_family="Kimodo", text_encoder=reader)
    if device != "cpu":
        model = model.float().to(device)
        model.device = device
        model.text_encoder = reader
    return Mover(model, torch.manual_seed)


def metal_here() -> bool:
    """Whether this PyTorch can use Metal on this machine."""
    import torch

    return bool(torch.backends.mps.is_available())


# ----------------------------------------------------------------------------- making

def make_one(mover: Any, engine: moves_api.MoveEngine, request: dict[str, Any], number: int, label: str,
             root: Path, device: str, tool: str, tell: Callable[..., None] = say) -> dict[str, Any]:
    """Make, check, pack and save try `number`, with its record. Returns it as the picker sees it."""
    started = time.monotonic()
    seed = moves_api.try_seed(request["seed"], number)
    turns, joints = mover.make(request, seed=seed,
                               progress=lambda done, total: tell("step", number=number, step=done, total=total))
    turns, joints = check_clip(turns, joints, request["frames"])
    packed = moves.pack_clip(turns, joints, engine.fps)
    took = time.monotonic() - started
    made = moves.write_move(
        root, packed, label=label, description=request["prompt"], loop=request["repeats"],
        in_place=request["in_place"], seed=seed, licences=[moves_api.move_licence(engine)],
        source=moves_api.SOURCE, tool=tool, engine=moves_api.engine_block(engine, device),
        extra=moves_api.record_extra(engine, request, number, device, took))
    return {"number": number, "seed": seed, "id": made["id"], "label": made["label"],
            "seconds": made["seconds"], "frames": made["frames"], "licence": made["licence"],
            "checked": made["checked"], "took": round(took, 1)}


def make_batch(mover: Any, engine: moves_api.MoveEngine, request: dict[str, Any], root: Path, device: str,
               tool: str, tell: Callable[..., None] = say) -> list[dict[str, Any]]:
    """Every try of one request, one after another. A try that does not come out as a move is
    reported and skipped; the rest still get made."""
    taken = {move["id"].split("__", 1)[0] for move in moves.list_moves(root)}
    labels = moves_api.try_labels(request["label"], request["tries"], taken)
    made = []
    for number, label in enumerate(labels, start=1):
        try:
            facts = make_one(mover, engine, request, number, label, root, device, tool, tell)
        except MoveProblem as exc:
            tell("problem", number=number, error=f"Try {number}: {exc}.")
            continue
        made.append(facts)
        tell("move", **facts)
    return made


def main(argv: list[str] | None = None, load: Callable[[moves_api.MoveEngine, str], Any] = load_mover,
         metal: Callable[[], bool] = metal_here) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--description", required=True,
                        help='The move: who does what. "a person waves hello with the right hand".')
    parser.add_argument("--seconds", type=float, help="How long, in seconds (1 to 10). Default 4.")
    parser.add_argument("--tries", type=int, help="How many tries to make (1 to 4). Default 1.")
    parser.add_argument("--seed", type=int, help="Try 1's seed; try n uses seed + n - 1. Random if left out.")
    parser.add_argument("--repeats", action="store_true",
                        help="Loops round and round, like a walk. Leave off for a one-off like a jump.")
    parser.add_argument("--in-place", action="store_true", help="Stays on the spot instead of moving forward.")
    parser.add_argument("--steps", type=int, help="How many passes the model takes (10 to 200). Default 100.")
    parser.add_argument("--name", help="A name for the move. Default: taken from the description.")
    parser.add_argument("--out", type=Path, help="Your moves folder to save into. Default: output/moves/.")
    parser.add_argument("--device", default="auto", choices=moves_api.DEVICES,
                        help="Where it runs: Metal (mps) when the Mac has it, else the processor (cpu).")
    parser.add_argument("--engine", default=moves_api.KIMODO.id, choices=sorted(moves_api.ENGINES))
    parser.add_argument("--tool", default="scripts/moves_generate.py", help="Who asked, for the move's record.")
    args = parser.parse_args(argv)

    engine = moves_api.pick_engine(args.engine)
    try:
        request = moves_api.clean_request(
            {"description": args.description, "seconds": args.seconds, "tries": args.tries, "seed": args.seed,
             "repeats": args.repeats, "in_place": args.in_place, "steps": args.steps, "name": args.name}, engine)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    # before the models are loaded, and before anything could reach for the network
    hub = local_weights(engine)
    go_offline(weights_view(engine, hub))
    device, note = moves_api.pick_device(metal(), args.device)
    if note:
        say("note", note=note)

    say("loading", engine=engine.id, device=device)
    mover = load(engine, device)
    made = make_batch(mover, engine, request, args.out or OUTPUT_ROOT, device, args.tool)
    if not made:
        print("No try came out as a move. Try other words, or another length.")
        return 1
    say("done", moves=len(made), out=str(args.out or OUTPUT_ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
