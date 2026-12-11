"""What a helper machine may be asked to do, and the rules both computers check it against.

A job is an engine name, checked options and input files (docs/helper.md). Nothing in a job
is a command, a path or a file name: the helper builds its own command from its own engine
code, and both sides name their own files. So the only things that cross the Wi-Fi are an
engine id from the list below, a handful of numbers and short texts checked here, and file
contents with a size and a SHA-256.

The Mac checks a job before offering it and the helper checks it again before running it,
with this same module, each from its own copy. Unknown engines and unknown options are
refused, never ignored: an option this version does not know could mean anything.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

# The picture rules, as viewer/image_api.py has them (a test keeps the two the same).
PICTURE_SAMPLERS = ("euler", "euler_a", "heun", "dpm2", "dpmpp2m", "lcm")
PICTURE_SIZE_STEP = 32
PICTURE_MIN_SIZE, PICTURE_MAX_SIZE = 256, 1536
PICTURE_MAX_STEPS = 50
PICTURE_MAX_PROMPT = 2000
PICTURE_MAX_SIDE = 4096             # the largest picture decoded from the other computer
SEED_LIMIT = 2 ** 63

KIB, MIB = 1024, 1024 * 1024
JOB_ID = re.compile(r"[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
# what the helper says about itself; anything else reads as "other"
PLATFORMS = ("apple-silicon", "nvidia", "amd", "other")
SYSTEMS = ("windows", "linux", "macos", "other")
NAME_LIMIT = 40


@dataclass(frozen=True)
class Slot:
    """One file a job takes or gives back: a fixed name, what it must be, and its largest size."""

    name: str
    kind: str                       # "png", "json" or "bytes"
    max_bytes: int


@dataclass(frozen=True)
class HelperEngine:
    id: str
    label: str
    check: Callable[[Mapping[str, Any]], dict[str, Any]]
    inputs: tuple[Slot, ...] = ()
    results: tuple[Slot, ...] = ()

    def slot(self, name: str, *, result: bool) -> Slot:
        for slot in (self.results if result else self.inputs):
            if slot.name == name:
                return slot
        raise ValueError(f"{self.label} has no {'result' if result else 'input'} called {name!r}")


def _only(options: Mapping[str, Any], known: set[str]) -> None:
    if not isinstance(options, Mapping):
        raise ValueError("options must be a set of named values")
    extra = sorted(str(k) for k in options if k not in known)
    if extra:
        raise ValueError(f"unknown option: {', '.join(extra)}")
    missing = sorted(known - set(options))
    if missing:
        raise ValueError(f"missing option: {', '.join(missing)}")


def _whole(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}")
    return value


def _text(value: Any, name: str, limit: int, *, empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError(f"{name} must be text of up to {limit} characters")
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{name} has characters that cannot be typed")
    return value


def check_picture(options: Mapping[str, Any]) -> dict[str, Any]:
    """A text-to-picture job's options, exactly as the picture maker would have cleaned them:
    anything it would have rounded or clamped is refused here, because a value that needs
    fixing did not come from the picture maker."""
    _only(options, {"prompt", "negative_prompt", "width", "height", "steps", "cfg_scale", "sampler", "seed"})
    out: dict[str, Any] = {
        "prompt": _text(options["prompt"], "prompt", PICTURE_MAX_PROMPT),
        "negative_prompt": _text(options["negative_prompt"], "negative_prompt", PICTURE_MAX_PROMPT, empty=True),
    }
    for side in ("width", "height"):
        out[side] = _whole(options[side], side, PICTURE_MIN_SIZE, PICTURE_MAX_SIZE)
        if out[side] % PICTURE_SIZE_STEP:
            raise ValueError(f"{side} must be a multiple of {PICTURE_SIZE_STEP}")
    out["steps"] = _whole(options["steps"], "steps", 1, PICTURE_MAX_STEPS)
    cfg = options["cfg_scale"]
    if isinstance(cfg, bool) or not isinstance(cfg, (int, float)) or not 0.0 <= cfg <= 20.0:
        raise ValueError("cfg_scale must be a number from 0 to 20")
    out["cfg_scale"] = float(cfg)
    if options["sampler"] not in PICTURE_SAMPLERS:
        raise ValueError(f"sampler must be one of {', '.join(PICTURE_SAMPLERS)}")
    out["sampler"] = options["sampler"]
    out["seed"] = _whole(options["seed"], "seed", -SEED_LIMIT, SEED_LIMIT)
    return out


def check_test(options: Mapping[str, Any]) -> dict[str, Any]:
    _only(options, set())
    return {}


PICTURE_RESULTS = (Slot("picture", "png", 64 * MIB), Slot("record", "json", 256 * KIB))

# The ids are the picture maker's own (viewer/image_api.py ENGINES). Qwen is not here yet:
# its research licence and its edits come in a later slice.
ENGINES: dict[str, HelperEngine] = {engine.id: engine for engine in (
    HelperEngine("flux", "FLUX.2 [klein] 4B", check_picture, results=PICTURE_RESULTS),
    HelperEngine("flux-light", "FLUX.2 [klein] 4B Light", check_picture, results=PICTURE_RESULTS),
    # "Test" on the Setup page: a small file there and back, through the same doors a real job uses
    HelperEngine("test", "Test", check_test, inputs=(Slot("file", "bytes", MIB),),
                 results=(Slot("file", "bytes", MIB),)),
)}


def engine_named(engine_id: Any, allowed: set[str] | None = None) -> HelperEngine:
    """The engine, or ValueError. `allowed` is this computer's own list of what it will run."""
    if not isinstance(engine_id, str) or engine_id not in ENGINES:
        raise ValueError("unknown engine")
    if allowed is not None and engine_id not in allowed:
        raise ValueError(f"{ENGINES[engine_id].label} is not allowed on this computer")
    return ENGINES[engine_id]


def check_inputs(engine: HelperEngine, inputs: Any) -> dict[str, dict[str, Any]]:
    """The input files a job names: exactly the engine's own slots, each with a size inside
    the slot's limit and a SHA-256. A slot the engine does not have is refused."""
    if not isinstance(inputs, Mapping) or set(inputs) != {slot.name for slot in engine.inputs}:
        raise ValueError(f"{engine.label} takes exactly these files: "
                         f"{', '.join(s.name for s in engine.inputs) or 'none'}")
    out = {}
    for slot in engine.inputs:
        claim = inputs[slot.name]
        if not isinstance(claim, Mapping) or set(claim) != {"size", "sha256"}:
            raise ValueError(f"{slot.name}: a file is named by its size and SHA-256 only")
        size = _whole(claim["size"], f"{slot.name} size", 0, slot.max_bytes)
        if not isinstance(claim["sha256"], str) or not SHA256.fullmatch(claim["sha256"]):
            raise ValueError(f"{slot.name}: not a SHA-256")
        out[slot.name] = {"size": size, "sha256": claim["sha256"]}
    return out


def check_job(job: Any, allowed: set[str] | None = None) -> dict[str, Any]:
    """A whole job offer, as it crosses the Wi-Fi: {"id", "engine", "options", "inputs"}.
    Returns it rebuilt from checked values only."""
    if not isinstance(job, Mapping) or set(job) != {"id", "engine", "options", "inputs"}:
        raise ValueError("a job is an id, an engine, options and inputs, and nothing else")
    if not isinstance(job["id"], str) or not JOB_ID.fullmatch(job["id"]):
        raise ValueError("not a job id")
    engine = engine_named(job["engine"], allowed)
    return {"id": job["id"], "engine": engine.id, "options": engine.check(job["options"]),
            "inputs": check_inputs(engine, job["inputs"])}


def check_content(slot: Slot, data: bytes) -> None:
    """What came back must be what the slot says it is: a PNG must decode, a record must be
    a JSON object. Called after the size and the SHA-256 have been checked."""
    if len(data) > slot.max_bytes:
        raise ValueError(f"{slot.name} is larger than {slot.max_bytes} bytes")
    if slot.kind == "png":
        from PIL import Image

        try:
            with Image.open(io.BytesIO(data)) as picture:
                if picture.format != "PNG":
                    raise ValueError(f"{slot.name} is not a PNG")
                if max(picture.size) > PICTURE_MAX_SIDE:
                    raise ValueError(f"{slot.name} is larger than {PICTURE_MAX_SIDE} pixels on a side")
                picture.load()
        except ValueError:
            raise
        except Exception as exc:        # Pillow raises many kinds for a broken or crafted file
            raise ValueError(f"{slot.name} is not a picture that opens") from exc
    elif slot.kind == "json":
        try:
            value = json.loads(data.decode("utf-8"))
        except ValueError as exc:
            raise ValueError(f"{slot.name} is not a readable record") from exc
        if not isinstance(value, dict):
            raise ValueError(f"{slot.name} is not a record")


def plain_name(value: Any, fallback: str = "helper") -> str:
    """A name the other computer gave itself, made safe to show: printable, short, one line.
    It is only ever shown, never used as a path or a file name."""
    text = "".join(c for c in str(value or "") if c.isprintable() and c not in "<>&\"'`\\/")
    return " ".join(text.split())[:NAME_LIMIT] or fallback


def one_of(value: Any, choices: tuple[str, ...]) -> str:
    return value if isinstance(value, str) and value in choices else "other"
