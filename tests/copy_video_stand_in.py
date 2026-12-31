"""A stand-in for scripts/actionmesh_generate.py: the same arguments, the same lines on standard
output, and a small valid skinned GLB, without a model. Tests of the API, the HTTP endpoints,
the canvas and the agent tools run this in place of the engine; so does a studio started by
hand with no weights on disk.

    python tests/copy_video_stand_in.py --model IN.glb --frames FOLDER --out FOLDER [--fail WORDS] [--wait]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer"), str(REPO / "tests")]

SCRIPT = Path(__file__).resolve()


def say(event: str, **fields) -> None:
    print(json.dumps({"event": event, **fields}), flush=True)


def command(real: list[str], *extra: str) -> list[str]:
    """The stand-in's command line for the real runner's: the same arguments, this script."""
    return [sys.executable, str(SCRIPT), *real[2:], *extra]


def install(monkeypatch, *extra: str):
    """Point viewer/actionmesh_api.py at this script and at a remover that needs no model:
    what is bright in a frame is the subject. Returns the module."""
    import actionmesh_api
    from video_fixtures import bright_cut

    real = actionmesh_api.build_command
    monkeypatch.setattr(actionmesh_api, "build_command", lambda *a, **k: command(real(*a, **k), *extra))
    monkeypatch.setattr(actionmesh_api, "missing", lambda engine=actionmesh_api.ACTIONMESH, hub=None: [])
    monkeypatch.setattr(actionmesh_api, "studio_cutter", lambda: (bright_cut, "stand-in"))
    monkeypatch.setattr(actionmesh_api, "supported", lambda: True)
    return actionmesh_api


def main(argv: list[str] | None = None) -> int:
    from glb_fixtures import copied_video_glb

    parser = argparse.ArgumentParser()
    for name in ("engine", "model", "frames", "out", "fps", "seed", "tool", "fail"):
        parser.add_argument("--" + name)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--pose", type=int, default=0)
    parser.add_argument("--keep", type=int, nargs=2)
    args = parser.parse_args(argv)
    frames = sorted(Path(args.frames).glob("*.png"))
    if not Path(args.model).is_file() or len(frames) < 16:
        say("problem", error=f"stand-in: {len(frames)} pictures and model {args.model}")
        return 1
    say("note", note="Research and learning use only, never for money.")
    say("loading", engine=args.engine, frames=len(frames))
    if args.wait:
        time.sleep(60)
    print("library chatter that is not an event", flush=True)
    say("reading")
    stretches = 1 + max(0, -(-(len(frames) - 16) // 15))
    for stretch in range(1, stretches + 1):
        say("step", window=stretch, windows=stretches, step=15, total=15)
    if args.fail:
        say("problem", error=args.fail)
        return 1
    say("saving")
    first, last = args.keep or (0, len(frames) - 1)
    if not (0 <= args.pose < len(frames) and 0 <= first <= last < len(frames)):
        say("problem", error=f"stand-in: {len(frames)} pictures, pose {args.pose}, keep {first} to {last}")
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    copied_video_glb(out / "animated.glb", joints=8, frames=last - first + 1, fps=float(args.fps or 12), rings=9, around=8)
    say("done", file=str(out / "animated.glb"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
