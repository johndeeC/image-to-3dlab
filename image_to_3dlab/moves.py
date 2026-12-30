"""Your moves: clips you bring, kept beside the ready-made ones, each with its own licence record.

A *move* is a short clip of a body moving, written for the 77-joint SOMA skeleton that NVIDIA's
Kimodo uses. The ready-made moves ship in `image_to_3dlab/motions/`; yours live in the library:

    output/moves/<name>__<stamp>/move.npz                the clip, packed (scripts/pack_kimodo_clip.py)
    output/moves/<name>__<stamp>/move.provenance.json    what it is, where it came from, its licence

The folder name is the move's id. It always carries a dash (in the stamp) and a ready-made id
never does, so one can never stand in for the other.

A clip comes in through `import_move`: checked (`read_clip`), packed, and saved with the licence
**you state** and, optionally, where it is from. Nothing stated is "Not checked", and so is a
Creative Commons choice with no link to check it against. The words and the records are the ones
a sound file you bring gets (`viewer/sound_layers_api.py`).

When a move is played on a character, the character's record carries the record of the move that
was used (`character_record`). A ready-made move names no licence class and is listed beside the
model's licence, as it always was. A move of yours names one, so the repo's rule for anything
built from several sources applies (`provenance.write_derived_sidecar`): the same class stays,
two different classes or an unknown one make the character unverified.

Nothing here runs a model or downloads anything. A move maker only has to call `write_move`.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np

from image_to_3dlab.provenance import limit_words, mixed_class, write_provenance

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

MOVE_FILE = "move.npz"
SIDECAR_FILE = "move.provenance.json"
LIST_NAME = "yours"                # which list a library move is in; the shipped ones are "ready-made"
SKELETON = "SOMA77"
JOINTS = 77
# The retarget plays one frame of a clip per frame at 30 a second (scripts/kimodo_retarget.py),
# and Kimodo writes 30, so a clip at any other rate would play at the wrong speed.
FPS = 30.0
MIN_FRAMES = 8                     # the shortest cycle the retarget will keep
MAX_SECONDS = 60.0
UPLOAD_LIMIT = 64 * 1024 * 1024    # a raw Kimodo clip is about 1 MB for 5 seconds
MAX_ARRAY_BYTES = 256 * 1024 * 1024   # what the arrays we read may unpack to; refused before unpacking
MAX_NAME = 40
MAX_LABEL = 80
MAX_DESCRIPTION = 300
MAX_LINK = 500

# <name>__<stamp>: lowercase letters, digits and single dashes, then the time it was saved.
MOVE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*__\d{8}-\d{6}(?:-\d+)?")

PACKED_KEYS = ("quats", "joints0", "hips")
KIMODO_KEYS = ("global_rot_mats", "posed_joints")

# What "Licence" offers for a clip you bring. Same choices and labels as a sound file you bring.
LICENCES = (
    {"id": "not-checked", "label": "Not checked", "needs_link": False,
     "hint": "You are not sure. A character given this move is marked not checked too."},
    {"id": "mine", "label": "Mine", "needs_link": False,
     "hint": "You animated or captured it yourself."},
    {"id": "cc0", "label": "CC0", "needs_link": True,
     "hint": "Given away freely by its maker: any use, no credit needed. Say where it's from."},
    {"id": "cc-by", "label": "CC-BY (credit needed)", "needs_link": True,
     "hint": "Any use, as long as you credit its maker. Say where it's from."},
)
DEFAULT_LICENCE = "not-checked"
_STATED = {
    "mine": {"name": "Your own work", "url": None, "classification": "commercial-clear",
             "conditions": ["You said this clip is your own work."]},
    "cc0": {"name": "CC0", "url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "classification": "commercial-clear",
            "conditions": ["You said this clip is CC0. Check it at the link it came from."]},
    "cc-by": {"name": "CC-BY", "url": "https://creativecommons.org/licenses/by/4.0/",
              "classification": "commercial-conditional",
              "conditions": ["Credit the maker of this clip, as CC-BY asks. Check it at the link it came from."]},
}
NOT_CHECKED = {"name": "Not checked", "url": None, "classification": "unverified", "verified": False,
               "conditions": ["Check this clip's licence before you use the move."]}
_UNKNOWN = {"name": "Unverified — source licence unavailable", "verified": False,
            "classification": "unverified", "conditions": ["Verify the source's licence before use."]}


# ----------------------------------------------------------------------------- licences

def stated_licence(choice: Any, link: str | None) -> dict[str, Any]:
    """The licence record for a clip someone brought: what they said, never more. A Creative
    Commons choice with no link cannot be checked by anyone, so it is recorded as not checked."""
    choice = str(choice or DEFAULT_LICENCE).strip().lower()
    known = {item["id"]: item for item in LICENCES}
    if choice not in known:
        raise ValueError("the licence is one of: " + ", ".join(item["label"] for item in LICENCES))
    if choice == "not-checked":
        return {**copy.deepcopy(NOT_CHECKED), "stated": choice, "stated_by": "you"}
    if known[choice]["needs_link"] and not link:
        return {**copy.deepcopy(NOT_CHECKED),
                "name": f"Not checked ({known[choice]['label']} stated, no link given)",
                "stated": choice, "stated_by": "you"}
    return {**copy.deepcopy(_STATED[choice]), "stated": choice, "stated_by": "you",
            "attribution": link if choice == "cc-by" else None}


def clean_link(value: Any) -> str | None:
    """"Where it's from": a web address, or nothing. Anything else is refused."""
    link = " ".join(str(value or "").split())
    if not link:
        return None
    parsed = urlparse(link)
    if len(link) > MAX_LINK or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("where it's from is a web address, starting with https://")
    return link


def combined_licence(licences: Any) -> dict[str, Any]:
    """One licence for a move from every licence its record lists, by the rule sounds use
    (`sound_api.combined_licence`): one keeps its own; several join their names with " + " and
    pool their conditions; and when they are not all the same class, or any names none, the
    result is unverified (research-only anywhere keeps the whole research-only:
    `provenance.mixed_class`). A move with no licence listed is unverified too."""
    listed = [item if isinstance(item, dict) else _UNKNOWN
              for item in (licences if isinstance(licences, list) else [])] or [_UNKNOWN]
    if len(listed) == 1:
        merged = copy.deepcopy(listed[0])
        classification = merged.get("classification") or "unverified"
    else:
        conditions: list[str] = []
        for item in listed:
            for term in item.get("conditions", []):
                if term not in conditions:
                    conditions.append(term)
        merged = {"name": " + ".join(str(item.get("name", "Unverified")) for item in listed),
                  "conditions": conditions}
        classification = mixed_class(item.get("classification") for item in listed)
        words = limit_words(listed, classification)
        if words:
            merged["use_limit"] = words
    merged["classification"] = classification
    if classification == "unverified":
        merged["verified"] = False
    return merged


def shipped_licence(preset: dict[str, Any], index: dict[str, Any]) -> dict[str, Any]:
    """A ready-made move's own licence record: `presets.json` lists one per maker under
    `licences`, and each move names its maker in `made_with`. A move with no record there is
    not checked, never assumed."""
    records = index.get("licences") if isinstance(index, dict) else None
    record = records.get(str(preset.get("made_with"))) if isinstance(records, dict) else None
    return copy.deepcopy(record) if isinstance(record, dict) and record.get("name") else copy.deepcopy(NOT_CHECKED)


def character_record(record: dict[str, Any] | None, move_licence: dict[str, Any]) -> dict[str, Any]:
    """A rigged character's record once a move under `move_licence` is played on it.

    A move whose licence names no class (the ready-made ones) changes nothing here: it is listed
    beside the model's licence, as before. One that names a class is mixed in by the repo's rule:
    the same class as the model stays, anything else is unverified and the licence says so
    (research-only on either side stays research-only: `provenance.mixed_class`).
    """
    out = copy.deepcopy(record) if isinstance(record, dict) else {}
    move_class = move_licence.get("classification") if isinstance(move_licence, dict) else "unverified"
    if not move_class:
        return out
    out["classification"] = mixed_class([out.get("classification"), move_class])
    if out["classification"] == "unverified":
        licence = out.get("license")
        if isinstance(licence, dict):
            out["license"] = {**licence, "verified": False}
        else:
            out["license"] = {"name": licence or _UNKNOWN["name"], "verified": False}
    return out


def options_payload() -> dict[str, Any]:
    """What the "Add your own move" form needs to draw itself."""
    return {"licences": [dict(item) for item in LICENCES], "default_licence": DEFAULT_LICENCE,
            "upload_mb": UPLOAD_LIMIT // (1024 * 1024), "max_seconds": int(MAX_SECONDS), "fps": int(FPS)}


# ----------------------------------------------------------------------------- the clip

def pack_clip(global_rot_mats: np.ndarray, posed_joints: np.ndarray, fps: float = FPS) -> dict[str, np.ndarray]:
    """Kimodo's arrays as the four small ones the retarget reads (`pack_kimodo_clip.pack`)."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from pack_kimodo_clip import pack
    return pack(global_rot_mats, posed_joints, fps)


def _numbers(name: str, array: np.ndarray) -> np.ndarray:
    if array.dtype.kind != "f":
        raise ValueError(f"this is not a move: {name} must hold numbers with a decimal point")
    if not np.isfinite(array).all():
        raise ValueError(f"this move has a value that is not a number (in {name})")
    return array


def _joints(count: int) -> None:
    if count != JOINTS:
        raise ValueError(f"this move has {count} joints; moves here use the {JOINTS}-joint SOMA skeleton")


def _fits(ok: bool, name: str) -> None:
    if not ok:
        raise ValueError(f"this is not a move: {name} does not fit the rest of the clip")


def read_clip(data: bytes) -> tuple[dict[str, np.ndarray], str]:
    """A clip file's bytes as the packed arrays, and what it was ("kimodo" or "packed").

    Refused with a plain reason (ValueError) unless it is a SOMA clip the retarget can play: the
    right arrays, 77 joints, every value a real number, turns that are turns, 30 frames a second
    and a sane length. Nothing in the file is ever run: object arrays are not unpickled.
    """
    if not data:
        raise ValueError("that file is empty")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            sizes = {info.filename.removesuffix(".npy"): info.file_size for info in archive.infolist()}
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ValueError("that is not a move file (.npz)") from exc
    if all(key in sizes for key in PACKED_KEYS):
        was, keys = "packed", PACKED_KEYS
    elif all(key in sizes for key in KIMODO_KEYS):
        was, keys = "kimodo", KIMODO_KEYS
    else:
        raise ValueError("this is not a Kimodo move: it needs global_rot_mats and posed_joints "
                         "(or, already packed, quats, joints0 and hips)")
    keys = (*keys, "fps") if "fps" in sizes else keys
    if sum(sizes[key] for key in keys) > MAX_ARRAY_BYTES:
        raise ValueError(f"that move is longer than {MAX_SECONDS:g} seconds")
    try:
        with np.load(io.BytesIO(data), allow_pickle=False) as archive:
            arrays = {key: np.asarray(archive[key]) for key in keys}
    except (ValueError, OSError, EOFError, zipfile.BadZipFile, KeyError) as exc:
        raise ValueError("that is not a move file (.npz)") from exc

    fps = arrays.get("fps", np.float32(FPS))
    if fps.size != 1 or fps.dtype.kind not in "fiu" or not np.isfinite(float(fps.reshape(-1)[0])) \
            or abs(float(fps.reshape(-1)[0]) - FPS) > 0.01:
        raise ValueError(f"moves here play at {FPS:g} frames a second; save this clip at {FPS:g} first")

    if was == "kimodo":
        turns, joints = arrays["global_rot_mats"], arrays["posed_joints"]
        if turns.ndim == 5 and joints.ndim == 4 and len(turns) and len(joints):   # several takes: the first
            turns, joints = turns[0], joints[0]
        _fits(turns.ndim == 4 and turns.shape[2:] == (3, 3), "global_rot_mats")
        _joints(turns.shape[1])
        _fits(joints.shape == (turns.shape[0], JOINTS, 3), "posed_joints")
        _numbers("global_rot_mats", turns)
        _numbers("posed_joints", joints)
        frames = turns.shape[0]
        if frames:
            square = np.einsum("...ji,...jk->...ik", turns.astype(np.float64), turns.astype(np.float64))
            if np.abs(square - np.eye(3)).max() > 0.05:
                raise ValueError("this is not a move: the values in global_rot_mats are not turns")
    else:
        quats, joints0, hips = arrays["quats"], arrays["joints0"], arrays["hips"]
        _fits(quats.ndim == 3 and quats.shape[2:] == (4,), "quats")
        _joints(quats.shape[1])
        _fits(joints0.shape == (JOINTS, 3), "joints0")
        _fits(hips.shape == (quats.shape[0], 3), "hips")
        for name in PACKED_KEYS:
            _numbers(name, arrays[name])
        frames = quats.shape[0]
        if frames and abs(np.linalg.norm(quats.astype(np.float64), axis=-1) - 1).max() > 0.05:
            raise ValueError("this is not a move: the values in quats are not turns")

    if frames < MIN_FRAMES:
        raise ValueError(f"that move is too short: {frames} frames, and a move needs at least {MIN_FRAMES}")
    if frames > MAX_SECONDS * FPS:
        raise ValueError(f"that move is longer than {MAX_SECONDS:g} seconds")
    if was == "kimodo":
        return pack_clip(turns, joints, FPS), was
    return {"quats": quats.astype(np.float16), "joints0": joints0.astype(np.float32),
            "hips": hips.astype(np.float32), "fps": np.float32(FPS)}, was


# ----------------------------------------------------------------------------- the library

def safe_name(value: Any, fallback: str = "move") -> str:
    """The folder-safe part of an id from whatever was typed: lowercase letters, digits and
    single dashes. No underscore, so the `__` before the stamp is the only one."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return cleaned[:MAX_NAME].strip("-") or fallback


def is_move_id(value: Any) -> bool:
    """Whether this could be a library move's id. A ready-made id never is: it has no dash."""
    return isinstance(value, str) and bool(MOVE_ID.fullmatch(value)) \
        and len(value.split("__", 1)[0]) <= MAX_NAME


def move_folder(root: Path, move_id: Any) -> Path:
    """The folder of library move `move_id` under `root` (output/moves), or LookupError. An id
    is a folder name and nothing else: no slashes, no dots, so it cannot point outside."""
    if not is_move_id(move_id):
        raise LookupError("there is no move with that id in your moves")
    folder = Path(root) / move_id
    if folder.is_symlink() or not (folder / MOVE_FILE).is_file() or (folder / MOVE_FILE).is_symlink() \
            or folder.resolve().parent != Path(root).resolve():
        raise LookupError("there is no move with that id in your moves")
    return folder


def read_move(root: Path, move_id: Any) -> dict[str, Any]:
    """A library move's own record, or LookupError: a clip with no record of its own, or with
    another move's, is not a move."""
    folder = move_folder(root, move_id)
    try:
        record = json.loads((folder / SIDECAR_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LookupError("that move has no record beside it; import the clip again") from exc
    if not isinstance(record, dict) or record.get("kind") != "move" or record.get("id") != folder.name:
        raise LookupError("that move has no record beside it; import the clip again")
    return record


def describe(record: dict[str, Any]) -> dict[str, Any]:
    """A library move as the picker and agents see it."""
    licence = combined_licence(record.get("licences"))
    origin = record.get("imported_from") if isinstance(record.get("imported_from"), dict) else {}
    return {"id": record["id"], "label": record.get("label") or record["id"].split("__", 1)[0],
            "description": record.get("description") or "", "seconds": record.get("seconds"),
            "frames": record.get("frames"), "fps": record.get("fps"),
            "loop": bool(record.get("loop")), "in_place": bool(record.get("in_place")), "list": LIST_NAME,
            "licence": licence.get("name"), "checked": licence["classification"] != "unverified",
            "where": origin.get("link"), "source": record.get("source"), "made_at": record.get("made_at")}


def list_moves(root: Path) -> list[dict[str, Any]]:
    """Your moves, newest first. Only whole ones: a clip and its own record."""
    root = Path(root)
    found = []
    for folder in (root.iterdir() if root.is_dir() else ()):
        try:
            found.append(describe(read_move(root, folder.name)))
        except LookupError:
            continue
    return sorted(found, key=lambda move: (str(move.get("made_at") or ""), move["id"]), reverse=True)


def move_to_play(root: Path, move_id: Any) -> dict[str, Any]:
    """What playing a library move needs: its clip, its record and its one licence. LookupError
    when the clip is no longer the one the record describes, since the record would then vouch
    for something else."""
    record = read_move(root, move_id)
    clip = move_folder(root, move_id) / MOVE_FILE
    if hashlib.sha256(clip.read_bytes()).hexdigest() != record.get("clip_sha256"):
        raise LookupError("that move's clip has changed since it was saved; import it again")
    return {"clip": clip, "record": record, "license": combined_licence(record.get("licences")),
            "entry": describe(record)}


def _flag(value: Any, word: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str("" if value is None else value).strip().lower()
    if text in {"", "false", "0", "no", "off"}:
        return False
    if text in {"true", "1", "yes", "on"}:
        return True
    raise ValueError(f"{word} is true or false")


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit].strip()


def clean_engine(engine: Any) -> dict[str, Any] | None:
    """What made the clip, as the record keeps it: five named facts, or nothing for a clip that
    was brought in."""
    if not isinstance(engine, dict):
        return None
    return {key: engine.get(key) for key in ("label", "route", "repo", "revision", "code_commit")}


def write_move(root: Path, packed: dict[str, np.ndarray], *, label: str, licences: list[dict[str, Any]],
               source: str, tool: str, description: str = "", loop: bool = False, in_place: bool = False,
               seed: int | None = None, engine: dict[str, Any] | None = None,
               extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Save a packed clip as a library move with its record, and answer it as the picker sees it.

    The one way a move joins the library, for a clip brought in today and one made here later.
    The folder is built hidden and renamed when whole, so the picker never sees half a move.
    """
    root = Path(root)
    name = safe_name(label)
    label = _text(label, MAX_LABEL) or name
    frames = int(np.asarray(packed["quats"]).shape[0])
    fps = float(packed["fps"])
    root.mkdir(parents=True, exist_ok=True)
    making = root / f".making-{uuid.uuid4().hex}"
    making.mkdir()
    try:
        np.savez_compressed(making / MOVE_FILE, **{key: packed[key] for key in (*PACKED_KEYS, "fps")})
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
        target = root / f"{name}__{stamp}"
        while target.exists():
            n += 1
            target = root / f"{name}__{stamp}-{n}"
        record = {
            "schema_version": 1, "kind": "move", "id": target.name,
            "label": label, "description": _text(description, MAX_DESCRIPTION),
            "seconds": round(frames / fps, 3), "fps": fps, "frames": frames,
            "seed": seed, "skeleton": SKELETON, "loop": bool(loop), "in_place": bool(in_place),
            "engine": clean_engine(engine), "licences": copy.deepcopy(licences), "source": source,
            "clip_sha256": hashlib.sha256((making / MOVE_FILE).read_bytes()).hexdigest(),
            "made_at": datetime.now(UTC).isoformat(timespec="seconds"), "tool": tool,
            **(extra or {}),
        }
        write_provenance(making / SIDECAR_FILE, record, atomic=True)
        os.rename(making, target)
    except BaseException:
        shutil.rmtree(making, ignore_errors=True)
        raise
    return describe(record)


def import_move(root: Path, filename: Any, data: bytes, *, name: Any = None, licence: Any = None,
                link: Any = None, description: Any = "", loop: Any = False, in_place: Any = False,
                tool: str = "image_to_3dlab.moves.import_move") -> dict[str, Any]:
    """Bring a Kimodo SOMA clip (`.npz`, as Kimodo wrote it or already packed) into your moves.

    Recorded: the file's name and the hash of it as you gave it, the licence you stated and where
    you said it is from. Anything wrong with the clip, the name or the link is refused (ValueError)
    before anything is written.
    """
    given = Path(str(filename or "")).name
    if Path(given).suffix.lower() != ".npz":
        raise ValueError("bring a move file (its name ends in .npz)")
    if len(data) > UPLOAD_LIMIT:
        raise ValueError(f"that file is larger than {UPLOAD_LIMIT // (1024 * 1024)} MB")
    where = clean_link(link)
    stated = stated_licence(licence, where)
    repeats, stays = _flag(loop, "repeats"), _flag(in_place, "in place")
    packed, was = read_clip(data)
    label = _text(name, MAX_LABEL) or _text(Path(given).stem, MAX_LABEL)
    slug = safe_name(label)
    for have in list_moves(root):
        if have["id"].split("__", 1)[0] == slug:
            raise ValueError(f'you already have a move called "{have["label"]}". Give this one another name.')
    kept = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(given).stem).strip("-_")[:80] or "clip"
    origin = {"filename": f"{kept}.npz", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
              "format": was, "link": where}
    return write_move(root, packed, label=label, description=_text(description, MAX_DESCRIPTION),
                      loop=repeats, in_place=stays, licences=[stated], source="imported", tool=tool,
                      extra={"imported_from": origin})
