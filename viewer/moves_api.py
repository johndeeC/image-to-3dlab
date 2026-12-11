"""The move maker: describe a move in words, get a move. "Describe a move" in the Animate step.

One engine, NVIDIA **Kimodo** (Kimodo-SOMA-RP v1.2), run by its makers' own code from an
environment of its own (`vendor/moves/.venv` and the clone `vendor/moves/kimodo`), started as
`scripts/moves_generate.py`. This module never imports it. What it really does on a Mac (code
at commit `e1c219c9`, run 2026-12-11):

- A description ("a person waves with the right hand"), a length from 1 to 10 seconds and a
  seed go in. A move for the 77-joint SOMA skeleton comes out, at 30 frames a second: the same
  clip "Add your own move" takes, so it lands in **Your moves** (`image_to_3dlab/moves.py`).
- Four downloads (`PARTS`): the move model, the text reader (Meta Llama 3, **gated**: Meta has
  to grant the Hugging Face account access) and two small add-ons that turn Llama 3 into a
  reader. 17.5 GB in all. Loading takes about 20 s and a move then about 4 s. Memory peaked at
  about 23 GB while loading on a 64 GB Mac (the reader is read in, then handed to Metal);
  smaller Macs are untested.
- Kimodo's own package does not install on Apple chips (its foot-slide fixer is x86-only C++),
  so nothing is installed: the clone is put on the path and the fixer is left off. Our own
  retarget plants the feet when the move is played.

Every try is saved straight into Your moves with its own record: the description, the seed,
what made it and the licence of every part. The licence class is the engine's reviewed one
(`provenance.LICENSES["kimodo-soma-rp"]`), so a move made here is never "Not checked".

Limits refuse and never clip, as everywhere else. One seed per batch: try n uses seed + n - 1.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from image_to_3dlab import moves, weight_gate
from image_to_3dlab.host import venv_python
from image_to_3dlab.provenance import LICENSES

RUNNER = REPO / "scripts" / "moves_generate.py"
NAME = "Move maker"                # what the studio, Setup and agents call it
SOURCE = "made here"               # a move's `source`: made on this machine, not brought in
MAX_PROMPT = moves.MAX_DESCRIPTION
# A try's name is the description's first words: short enough for a chip in the picker.
LABEL_WORDS = 32
# "A person waves" names the move "Waves": Kimodo's descriptions all start that way.
SUBJECT = re.compile(r"^(?:an?|the)\s+(?:person|character|human|man|woman|figure)\s+", re.IGNORECASE)
DEVICES = ("auto", "mps", "cpu")
NO_METAL = ("Metal, the Mac's graphics path, is not available here, so this runs on the processor. "
            "It works, but it is slower.")


@dataclass(frozen=True)
class Part:
    """One download: where it comes from, what it does in plain words, its size and licence."""

    key: str
    label: str
    does: str
    repo: str
    revision: str             # the commit we pinned
    size: int                 # bytes of the files fetched, as Hugging Face lists them
    licence: str
    licence_url: str
    classification: str       # the class this part would have alone (provenance.py has the reasons)
    needs: tuple[str, ...]    # files a whole download has
    gated: bool = False       # the maker must grant the Hugging Face account access first

    @property
    def gb(self) -> float:
        return round(self.size / 1e9, 2)


LLAMA = "meta-llama/Meta-Llama-3-8B-Instruct"
PARTS = (
    Part("move-model", "move model", "Makes the move.",
         "nvidia/Kimodo-SOMA-RP-v1.2", "0e3c89024d896064b6851201373f7834784a386b", 1_133_195_364,
         "NVIDIA Open Model License",
         "https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/",
         "commercial-clear",
         ("config.yaml", "model.safetensors", "LICENSE",
          "stats/motion/body/mean.npy", "stats/motion/body/std.npy",
          "stats/motion/local_root/mean.npy", "stats/motion/local_root/std.npy",
          "stats/motion/global_root/mean.npy", "stats/motion/global_root/std.npy")),
    Part("text-reader", "text reader (Meta Llama 3)", "Reads your description.",
         LLAMA, "8afb486c1db24fe5011ec46dfbe5b5dccdb575c2", 16_060_593_664,
         "Meta Llama 3 Community License", f"https://huggingface.co/{LLAMA}/blob/main/LICENSE",
         "commercial-conditional",
         ("config.json", "generation_config.json", "model.safetensors.index.json",
          "model-00001-of-00004.safetensors", "model-00002-of-00004.safetensors",
          "model-00003-of-00004.safetensors", "model-00004-of-00004.safetensors",
          "LICENSE", "USE_POLICY.md"), gated=True),
    Part("reader-add-on-1", "reader add-on 1", "Lets Llama 3 take in a whole sentence at once.",
         "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp", "31474e395ada192e8ed1586db6be79fb3b70c9c0",
         176_968_175, "MIT", "https://huggingface.co/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp",
         "commercial-clear",
         ("adapter_config.json", "adapter_model.safetensors", "config.json", "tokenizer.json",
          "tokenizer_config.json", "special_tokens_map.json")),
    Part("reader-add-on-2", "reader add-on 2", "Teaches it to tell one description from another.",
         "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised",
         "baa8ebf04a1c2500e61288e7dad65e8ae42601a7", 167_830_346, "MIT",
         "https://huggingface.co/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised",
         "commercial-clear", ("adapter_config.json", "adapter_model.safetensors")),
)


@dataclass(frozen=True)
class MoveEngine:
    """The model that makes moves: where it lives, its limits and its licence."""

    id: str
    label: str
    setup_id: str                 # its card on Setup (viewer/backend_catalog.py)
    licence_key: str              # its reviewed profile in provenance.LICENSES
    model_name: str               # what Kimodo's own loader calls it
    route: str
    size: str
    environment: Path             # the folder holding its own .venv, the clone and the weights view
    code_repo: str
    code_commit: str              # the commit the runner was written and run against
    code_licence: str
    parts: tuple[Part, ...]
    fps: float
    min_seconds: float
    max_seconds: float
    default_seconds: float
    steps: int
    min_steps: int
    max_steps: int
    tries: int                    # what "Make move" makes
    max_tries: int

    @property
    def licence(self):
        return LICENSES[self.licence_key]

    @property
    def python(self) -> Path:
        return venv_python(self.environment)

    @property
    def code(self) -> Path:
        return self.environment / "kimodo"

    @property
    def repo(self) -> str:
        return self.parts[0].repo

    @property
    def revision(self) -> str:
        return self.parts[0].revision

    @property
    def max_seed(self) -> int:
        return 2**31 - 1 - self.max_tries


KIMODO = MoveEngine(
    id="kimodo", label="NVIDIA Kimodo (Kimodo-SOMA-RP v1.2)", setup_id="move-maker",
    licence_key="kimodo-soma-rp", model_name="Kimodo-SOMA-RP-v1.2",
    route="PyTorch on Metal, through NVIDIA's own kimodo code", size="17.5 GB",
    environment=REPO / "vendor" / "moves",
    code_repo="https://github.com/nv-tlabs/kimodo",
    code_commit="e1c219c99b4b94ba48be1fb6a1cbc64ecee4c954",
    code_licence="Apache-2.0 (the LLM2Vec code inside it is MIT)",
    parts=PARTS,
    # The model card's own limit is 10 s (300 frames). One second is our floor: shorter is a twitch.
    fps=moves.FPS, min_seconds=1.0, max_seconds=10.0, default_seconds=4.0,
    # 100 steps is what Kimodo's own demo uses and what we measured: about 4 s a move on Metal.
    steps=100, min_steps=10, max_steps=200,
    # Every try lands in Your moves, so one is the default: nobody wants four walks by accident.
    tries=1, max_tries=4,
)

ENGINES = {engine.id: engine for engine in (KIMODO,)}


class MissingMoveMaker(RuntimeError):
    """The move maker is not installed. Names what is absent; never fetches it."""

    def __init__(self, missing: list[str], engine: MoveEngine = KIMODO):
        self.missing = missing
        super().__init__("The move maker is not set up yet. Missing: " + ", ".join(missing)
                         + f". Open Setup to download it ({engine.size} in all).")


def pick_engine(requested: str | None = None) -> MoveEngine:
    if requested and requested not in ENGINES:
        raise ValueError(f"no move engine {requested!r}; choose {' or '.join(ENGINES)}")
    return ENGINES[requested] if requested else KIMODO


# ----------------------------------------------------------------------------- what is on disk

def part_folder(part: Part, hub: Path | None = None) -> Path:
    """Where `part`'s files sit in the Hugging Face cache, at the revision we pinned. Another
    revision of the same model is another folder, and is not looked at."""
    return (weight_gate.hub_dir(hub) / f"models--{part.repo.replace('/', '--')}" / "snapshots"
            / part.revision)


def part_missing(part: Part, hub: Path | None = None) -> list[str]:
    """What `part` still needs, in plain words. Looks; never downloads."""
    folder = part_folder(part, hub)
    if not folder.is_dir():
        return [f"the {part.label} ({part.gb:.2f} GB)"]
    return [f"{part.label}: {name}" for name in part.needs if not (folder / name).exists()]


def clone_commit(clone: Path) -> str | None:
    """The commit a git clone is at, read from its own files (no git needed). None when it is
    not a clone, or cannot be told."""
    try:
        head = (clone / ".git" / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head or None
        ref = head.split(":", 1)[1].strip()
        loose = clone / ".git" / ref
        if loose.is_file():
            return loose.read_text(encoding="utf-8").strip() or None
        for line in (clone / ".git" / "packed-refs").read_text(encoding="utf-8").splitlines():
            commit, _, name = line.partition(" ")
            if name.strip() == ref:
                return commit
    except OSError:
        pass
    return None


def code_missing(engine: MoveEngine = KIMODO) -> list[str]:
    """What is wrong with the clone of Kimodo's code. Empty when it is the one we tested."""
    if not (engine.code / "kimodo" / "model" / "load_model.py").is_file():
        return ["NVIDIA's kimodo code"]
    if clone_commit(engine.code) != engine.code_commit:
        return ["NVIDIA's kimodo code is not the version we tested"]
    return []


def missing(engine: MoveEngine = KIMODO, hub: Path | None = None) -> list[str]:
    """What the move maker still needs before it can run, in plain words. Empty when ready."""
    absent = [] if engine.python.exists() else ["its own Python environment"]
    absent += code_missing(engine)
    for part in engine.parts:
        absent += part_missing(part, hub)
    return absent


def check_ready(engine: MoveEngine = KIMODO, hub: Path | None = None) -> None:
    absent = missing(engine, hub)
    if absent:
        raise MissingMoveMaker(absent, engine)


def is_installed(engine: MoveEngine = KIMODO, hub: Path | None = None) -> bool:
    return not missing(engine, hub)


# ----------------------------------------------------------------------------- what was asked

def _number(raw: dict[str, Any], key: str, default: float, kind: type, what: str) -> Any:
    value = raw.get(key)
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError(f"{what} must be a number")
    try:
        number = kind(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if kind is int and isinstance(value, float) and value != number:
        raise ValueError(f"{what} must be a whole number")
    return number


def _flag(raw: dict[str, Any], key: str, what: str) -> bool:
    value = raw.get(key)
    if value is None or value == "":
        return False
    if not isinstance(value, bool):
        raise ValueError(f"{what} is on or off (true or false)")
    return value


def frames_for(seconds: float, fps: float = moves.FPS) -> int:
    """How many frames a move of `seconds` has."""
    return int(round(float(seconds) * fps))


def label_from(description: str) -> str:
    """A move's name from its description: "a person waves hello with the right hand" is
    "Waves hello with the right hand", cut at a word once it is long enough for a chip."""
    words = SUBJECT.sub("", description.strip()).rstrip(".!?, ") or description.strip()
    if len(words) > LABEL_WORDS:
        words = words[:LABEL_WORDS + 1].rsplit(" ", 1)[0][:LABEL_WORDS].rstrip(",;: ")
    return words[:1].upper() + words[1:]


def try_labels(label: str, tries: int, taken: Any = ()) -> list[str]:
    """A name for each try, none shared with each other or with a move you already have
    (`taken`: the names in use, as folder-safe names). The first free one keeps the plain name;
    the rest count up: "Wave", "Wave 2", "Wave 3"."""
    used = {str(name) for name in taken}
    room = moves.MAX_NAME - 4                  # room for " 999" once it is a folder name
    base = label.strip() or "Move"
    while len(moves.safe_name(base)) > room and len(base) > 1:
        base = base[:-1].rstrip()
    labels: list[str] = []
    number = 1
    while len(labels) < tries:
        candidate = base if number == 1 else f"{base} {number}"
        number += 1
        if moves.safe_name(candidate) in used:
            continue
        used.add(moves.safe_name(candidate))
        labels.append(candidate)
    return labels


def try_seed(seed: int, number: int) -> int:
    """The seed for try `number` (1, 2, 3...) of a batch that started from `seed`."""
    return seed + number - 1


def clean_request(raw: dict[str, Any], engine: MoveEngine = KIMODO) -> dict[str, Any]:
    """What to make, checked. Outside the limits is refused with the limit named (ValueError),
    never quietly pulled inside it."""
    if not isinstance(raw, dict):
        raise ValueError("expected a description of the move")
    prompt = " ".join(str(raw.get("description") or raw.get("prompt") or "").split())
    if not prompt:
        raise ValueError('describe the move first: who does what, such as "a person waves with the right hand"')
    if len(prompt) > MAX_PROMPT:
        raise ValueError(f"the description is longer than {MAX_PROMPT} characters")
    seconds = _number(raw, "seconds", engine.default_seconds, float, "the length")
    if not engine.min_seconds <= seconds <= engine.max_seconds:      # also refuses not-a-number
        raise ValueError(f"the move maker makes moves from {engine.min_seconds:g} to "
                         f"{engine.max_seconds:g} seconds long")
    seconds = round(seconds, 1)
    tries = _number(raw, "tries", engine.tries, int, "how many tries")
    if not 1 <= tries <= engine.max_tries:
        raise ValueError(f"make between 1 and {engine.max_tries} tries at a time")
    steps = _number(raw, "steps", engine.steps, int, "the steps")
    if not engine.min_steps <= steps <= engine.max_steps:
        raise ValueError(f"the steps must be between {engine.min_steps} and {engine.max_steps}")
    seed = raw.get("seed")
    if seed is None or seed == "":
        seed = secrets.randbelow(engine.max_seed + 1)
    else:
        seed = _number(raw, "seed", 0, int, "the seed")
        if not 0 <= seed <= engine.max_seed:
            raise ValueError(f"the seed must be between 0 and {engine.max_seed}")
    label = " ".join(str(raw.get("name") or "").split())[:moves.MAX_LABEL].strip() or label_from(prompt)
    return {
        "kind": "move", "engine": engine.id, "prompt": prompt, "seconds": seconds,
        "frames": frames_for(seconds, engine.fps), "tries": tries, "seed": seed, "steps": steps,
        "repeats": _flag(raw, "repeats", "repeats"), "in_place": _flag(raw, "in_place", "in place"),
        "label": label,
    }


def pick_device(metal: bool, asked: str | None = "auto") -> tuple[str, str | None]:
    """Where the models run, and what to tell the person when it is not where they would hope.
    Metal when the Mac has it; the processor when it does not, or when asked."""
    asked = asked or "auto"
    if asked not in DEVICES:
        raise ValueError(f"run it on one of: {', '.join(DEVICES)}")
    if asked == "cpu":
        return "cpu", None
    return ("mps", None) if metal else ("cpu", NO_METAL)


def route_on(engine: MoveEngine, device: str) -> str:
    """The route a move's record names: what really ran it."""
    return engine.route if device == "mps" else engine.route.replace("on Metal", "on the processor")


# ----------------------------------------------------------------------------- the record

def move_licence(engine: MoveEngine = KIMODO) -> dict[str, Any]:
    """The one licence a move made here carries: the engine's reviewed profile, whole."""
    profile = engine.licence
    return {"name": profile.license_name, "url": profile.license_url,
            "classification": profile.classification, "conditions": list(profile.conditions)}


def parts_used(engine: MoveEngine = KIMODO) -> list[dict[str, Any]]:
    """Everything a move ran through, each with its own licence: the move model, the text
    reader, the reader's two add-ons and the code."""
    used = [{"part": part.label, "does": part.does, "model": part.repo, "revision": part.revision,
             "licence": part.licence, "licence_url": part.licence_url,
             "classification": part.classification} for part in engine.parts]
    used.append({"part": "code", "does": "Runs the models.", "model": engine.code_repo,
                 "revision": engine.code_commit, "licence": engine.code_licence,
                 "licence_url": f"{engine.code_repo}/blob/{engine.code_commit}/LICENSE",
                 "classification": "commercial-clear"})
    return used


def engine_block(engine: MoveEngine = KIMODO, device: str = "mps") -> dict[str, Any]:
    """What made the move, as `moves.write_move` keeps it."""
    return {"label": engine.label, "route": route_on(engine, device), "repo": engine.repo,
            "revision": engine.revision, "code_commit": engine.code_commit}


def record_extra(engine: MoveEngine, request: dict[str, Any], number: int, device: str,
                 elapsed: float | None = None) -> dict[str, Any]:
    """What a made move's record holds beyond the clip's own facts."""
    extra: dict[str, Any] = {
        "made_from": "words only",
        # `made_with` is the app's own stamp on every record (provenance.stamp_provenance)
        "making": {"engine": engine.id, "device": device, "steps": request["steps"],
                   "seconds_asked": request["seconds"], "batch_seed": request["seed"],
                   "try": number, "of": request["tries"],
                   # Kimodo's own foot-slide fixer does not build on Apple chips, so it is off
                   "foot_slide_fixer": False},
        "parts": parts_used(engine),
    }
    if elapsed is not None:
        extra["elapsed_seconds"] = round(elapsed, 1)
    return extra


# ----------------------------------------------------------------------------- the studio

NOT_INSTALLED = ("The move maker is not installed. Setup has it: {size} in all, and its text reader "
                 "(Meta Llama 3, {reader:.1f} GB) needs Meta's go-ahead on your Hugging Face account first.")
REPEATS_HINT = "Loops round and round, like a walk. Leave off for a one-off like a jump."
IN_PLACE_HINT = "Stays on the spot instead of moving forward."


def not_installed_words(engine: MoveEngine = KIMODO) -> str:
    reader = next(part for part in engine.parts if part.gated)
    return NOT_INSTALLED.format(size=engine.size, reader=reader.size / 1e9)


def defaults_payload(engine: MoveEngine = KIMODO) -> dict[str, Any]:
    """What "Describe a move" needs to draw itself. `GET /api/moves/defaults`."""
    absent = missing(engine)
    profile = engine.licence
    return {
        "engine": engine.id, "name": NAME, "label": engine.label, "installed": not absent,
        "missing": absent, "setup_id": engine.setup_id, "download_size": engine.size,
        "not_installed": not_installed_words(engine),
        "limits": {"min_seconds": engine.min_seconds, "max_seconds": engine.max_seconds,
                   "default_seconds": engine.default_seconds, "max_prompt": MAX_PROMPT,
                   "tries": engine.tries, "max_tries": engine.max_tries, "steps": engine.steps,
                   "min_steps": engine.min_steps, "max_steps": engine.max_steps},
        "repeats": {"default": False, "label": "Repeats", "hint": REPEATS_HINT},
        "in_place": {"default": False, "label": "In place", "hint": IN_PLACE_HINT},
        "parts": [{"label": part.label, "does": part.does, "gb": part.gb, "licence": part.licence,
                   "gated": part.gated} for part in engine.parts],
        "license": {"name": profile.license_name, "url": profile.license_url,
                    "classification": profile.classification},
    }


# ----------------------------------------------------------------------------- the job
#
# Making a move is an Animate job (`autorig_api.ANIMATE_JOBS`): the same one-at-a-time rule as a
# rig or a retarget, and the same status, events and cancel (`/api/animate/<id>/...`). Only what
# it runs differs. `autorig_api` is imported inside these functions, never at the top: the
# runner imports this module from the engine's own environment, which has none of the studio's.

JOB_KIND = "make-move"
JOBS_FOLDER = ".jobs"              # output/moves/.jobs/<id>/: a job's log and pid file; never a move
LOAD_SECONDS = 20.0                # measured: the text reader and the move model, from disk
TRY_SECONDS = 5.0                  # ...and one 4 second move at 100 steps on Metal
LOADED_PCT = 10                    # how far along the bar is once the models are in
STUDIO_TOOL, AGENT_TOOL = "studio: Describe a move", "agent: make_move"


def build_command(request: dict[str, Any], out: Path, engine: MoveEngine = KIMODO,
                  tool: str = STUDIO_TOOL) -> list[str]:
    """The runner's argument list, as a pure function so a test can read it without a model."""
    command = [str(engine.python), str(RUNNER), "--engine", engine.id,
               "--description", request["prompt"], "--seconds", str(request["seconds"]),
               "--tries", str(request["tries"]), "--seed", str(request["seed"]),
               "--steps", str(request["steps"]), "--name", request["label"],
               "--out", str(out), "--tool", tool]
    if request["repeats"]:
        command.append("--repeats")
    if request["in_place"]:
        command.append("--in-place")
    return command


def read_event(line: str) -> dict[str, Any] | None:
    """One line the runner printed, as an event; None for ordinary chatter."""
    text = line.strip()
    if not text.startswith("{"):
        return None
    try:
        event = json.loads(text)
    except ValueError:
        return None
    return event if isinstance(event, dict) and isinstance(event.get("event"), str) else None


def progress_of(event: dict[str, Any], tries: int) -> dict[str, Any] | None:
    """What a runner event means for the progress card: how far along, and a line to show.
    None for an event that changes neither."""
    kind, number = event.get("event"), int(event.get("number") or 1)
    which = f"try {number} of {tries}" if tries > 1 else "the move"
    if kind == "loading":
        return {"phase": "loading", "overall_pct": 2, "message": "Loading the move maker"}
    if kind == "note":
        return {"phase": "loading", "overall_pct": 2, "message": str(event.get("note") or "")}
    if kind == "step":
        share = (number - 1 + int(event.get("step") or 0) / max(1, int(event.get("total") or 1))) / max(1, tries)
        return {"phase": "making", "overall_pct": round(LOADED_PCT + (99 - LOADED_PCT) * min(1.0, share), 1),
                "message": f"Making {which}"}
    if kind == "move":
        return {"phase": "saved", "overall_pct": round(LOADED_PCT + (99 - LOADED_PCT) * min(1.0, number / tries), 1),
                "message": f"Saved: {event.get('label')}"}
    if kind == "problem":
        return {"phase": "problem", "message": str(event.get("error") or "")}
    return None


def made_words(made: list[dict[str, Any]]) -> str:
    """The line a finished job ends on."""
    if len(made) == 1:
        return f'Made "{made[0].get("label")}". It is in Your moves.'
    return f"Made {len(made)} moves. They are in Your moves."


def create_job(raw: dict[str, Any], engine: MoveEngine = KIMODO, *, manager: Any = None,
               by_agent: bool = False) -> Any:
    """Check the request and claim the Animate queue for it. ValueError: refused as asked;
    RuntimeError: an Animate job is already running. Nothing is started yet."""
    import autorig_api

    manager = manager or autorig_api.ANIMATE_JOBS
    request = clean_request(raw, engine)
    with manager.lock:
        if manager.busy():
            raise RuntimeError("an Animate job is already running")
        job_id = uuid.uuid4().hex
        jobs = manager.moves_root / JOBS_FOLDER
        # logs of jobs before this one: gone, so they never pile up. Nothing is running.
        for old in (jobs.iterdir() if jobs.is_dir() else ()):
            shutil.rmtree(old, ignore_errors=True)
        directory = jobs / job_id
        directory.mkdir(parents=True)
        tool = AGENT_TOOL if by_agent else STUDIO_TOOL
        job = autorig_api.AnimateJob(
            job_id, JOB_KIND, directory, directory / "make-move.log",
            [(build_command(request, manager.moves_root, engine, tool), REPO)],
            LOAD_SECONDS + TRY_SECONDS * request["tries"], {"name": request["label"], "request": dict(request)})
        job.request, job.engine, job.moves = request, engine, []
        return manager._claim(job)


def status_payload(job: Any) -> dict[str, Any]:
    """A make-move job's status: the Animate one, plus what was asked and each move as it lands."""
    request = job.request
    return {"status": job.status, "kind": job.kind, "log_tail": "\n".join(job.log_lines)[-4000:],
            "last_event": job.events[-1] if job.events else None,
            "description": request["prompt"], "seconds": request["seconds"], "seed": request["seed"],
            "tries": request["tries"], "repeats": request["repeats"], "in_place": request["in_place"],
            "moves": [dict(move) for move in job.moves]}


def run_job(job: Any, manager: Any = None, command: list[str] | None = None) -> None:
    """Drive one make-move job to its end, passing on progress and each move as it lands."""
    import autorig_api

    from image_to_3dlab import processes

    manager = manager or autorig_api.ANIMATE_JOBS
    problem = None
    try:
        job.status = "running"
        job.emit({"phase": "queued", "overall_pct": 0, "message": "Starting the move maker"})
        if command is None:
            check_ready(job.engine)
            command = job.commands[0][0]
        job.process = subprocess.Popen(
            command, cwd=str(REPO), env=processes.child_env(), stdout=subprocess.PIPE,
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
            if event["event"] == "move":
                job.moves.append({key: event.get(key) for key in ("number", "seed", "id", "label", "seconds",
                                                                    "frames", "licence", "checked", "took")})
            elif event["event"] == "problem":
                problem = str(event.get("error") or "")
                job.append_log(problem)
            shown = progress_of(event, job.request["tries"])
            if shown:
                job.emit(shown)
        code = job.process.wait()
        if job.cancel_requested:
            job.status = "cancelled"
            job.emit({"phase": "error", "message": "Cancelled", "moves": list(job.moves)})
        elif code != 0 or not job.moves:
            reason = problem or next((line for line in reversed(job.log_lines) if line.strip()), None) \
                or f"the move maker stopped with code {code}"
            job.status = "error"
            job.emit({"phase": "error", "message": reason, "log_tail": "\n".join(job.log_lines)[-6000:]})
        else:
            # the done event goes out before the status flips: whoever polls the status reads the last event
            job.emit({"phase": "done", "overall_pct": 100, "message": made_words(job.moves), "kind": job.kind,
                      "moves": list(job.moves), **({"note": problem} if problem else {})})
            job.status = "done"
    except MissingMoveMaker as exc:
        job.status = "error"
        job.emit({"phase": "error", "message": str(exc), "needs_setup": True, "setup_id": job.engine.setup_id})
    except Exception as exc:
        job.status = "error"
        job.emit({"phase": "error", "message": f"{type(exc).__name__}: {exc}"})
    finally:
        job.directory.joinpath("pid").unlink(missing_ok=True)
        if job.process is not None and job.process.poll() is None:
            try:
                processes.terminate_group(job.process.pid)
                job.process.wait(timeout=30)
            except Exception as cleanup_exc:
                job.append_log(f"cleanup warning: {cleanup_exc}")
        manager.finish(job)


def start(raw: dict[str, Any], engine: MoveEngine = KIMODO, *, manager: Any = None,
          by_agent: bool = False) -> Any:
    """Check the request, then make it in the background. ValueError: refused as asked;
    RuntimeError: an Animate job is already running."""
    job = create_job(raw, engine, manager=manager, by_agent=by_agent)
    threading.Thread(target=run_job, args=(job, manager), daemon=True, name=f"make-move-{job.id[:8]}").start()
    return job
