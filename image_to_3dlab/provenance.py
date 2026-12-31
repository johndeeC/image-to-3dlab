from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from image_to_3dlab import __version__
from image_to_3dlab.matte import matte_model

# Who made the file. `made_with` sits beside the licence, never inside it: it says which
# app produced the asset, and must never read as if AssetFurnace licenses the model.
MADE_WITH_NAME = "AssetFurnace"
MADE_WITH_URL = "https://assetfurnace.com"

GLB_MAGIC = 0x46546C67
GLB_JSON_CHUNK = 0x4E4F534A


def made_with() -> dict[str, str]:
    """The app and version that produced a file, read from the package version."""
    return {"name": MADE_WITH_NAME, "version": __version__, "url": MADE_WITH_URL}


def stamp_provenance(record: dict[str, Any]) -> dict[str, Any]:
    """Add who made the file to a record. Licence fields are left exactly as they are."""
    record["made_with"] = made_with()
    return record


# ---------------------------------------------------------------- naming a file in a record
# A record travels with the file, so it must not carry this machine's folders (the user's
# name is in them). One rule, here, for every writer and reader:
#   a file in the output folder is named from that folder, with forward slashes
#       exports/knight__export__20261212-101500/knight.fbx
#   a file anywhere else (an upload, a temp file, a weights cache) by its name alone.
# Records written before this rule hold full paths; `resolve_path` still finds their files.
OUTPUT_ROOT = Path(__file__).resolve().parents[1] / "output"     # the studio's output folder

_FULL_PATH = re.compile(r"^(?:/(?!/)|~[\\/]|[A-Za-z]:[\\/]|\\\\[^\\/])")
_WINDOWS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")
# What a person typed, and what a licence says: never a file's name, even with a slash in front.
NOT_FILE_NAMES = frozenset({
    "prompt", "prompt_sent", "negative_prompt", "lyrics", "text", "direction", "description",
    "instruction", "label", "name", "title", "note", "change", "leave_out", "link", "url",
    "conditions", "license", "licence", "licences",
})


def is_full_path(value: Any) -> bool:
    """Is this a full path on some machine: this one, or the one that wrote the record?"""
    return isinstance(value, str) and "\n" not in value and bool(_FULL_PATH.match(value))


def _from_another_system(text: str) -> bool:
    return os.name != "nt" and bool(_WINDOWS_PATH.match(text))


def _parts(text: str) -> list[str]:
    return [part for part in re.split(r"[\\/]+", text) if part and part != "."]


def _inside(path: str, root: str) -> str | None:
    """`path` as named from `root`, if it is in it: as written first, then with links followed."""
    for view in (os.path.abspath, os.path.realpath):
        here, top = view(path), view(root)
        try:
            shared = os.path.commonpath([here, top])
        except ValueError:      # two drives
            continue
        if os.path.normcase(shared) == os.path.normcase(top):
            return Path(os.path.relpath(here, top)).as_posix()
    return None


def portable_path(path: str | os.PathLike[str], output_root: str | os.PathLike[str] | None = None) -> str:
    """How a record names a file: from the output folder if it is in it, else its name alone.

    A name that is not a full path is already portable and comes back as it is, so the rule
    can run twice. `output_root` is the studio's own folder when left out."""
    text = os.fspath(path)
    if not is_full_path(text):
        return text
    if not _from_another_system(text):
        inside = _inside(os.path.expanduser(text), os.fspath(output_root or OUTPUT_ROOT))
        if inside is not None:
            return inside
    return (_parts(text) or [""])[-1]


def resolve_path(value: str | os.PathLike[str], output_root: str | os.PathLike[str] | None = None, *,
                 beside: str | os.PathLike[str] | None = None) -> Path:
    """Where a file named in a record is, on this machine: the reverse of `portable_path`.

    A new record names it from the output folder. An old one holds a full path, maybe from
    another machine or from before the folder was moved: if that is not here, the longest
    end of it found in the output folder is. `beside` is the record's own folder, tried for
    a bare name. Nothing found: the place it was named, so the caller's own check says no."""
    root = Path(output_root or OUTPUT_ROOT)
    text = os.fspath(value)
    parts = _parts(text)
    if is_full_path(text):
        named = Path(os.path.expanduser(text))
        if not _from_another_system(text) and named.exists():
            return named
    else:
        if ".." in parts:        # a record never climbs out of the output folder
            parts = parts[-1:]
        named = root.joinpath(*parts)
        if named.exists():
            return named
    for start in range(1, len(parts)):
        tail = root.joinpath(*parts[start:])
        if ".." not in parts[start:] and tail.exists():
            return tail
    if beside is not None and parts and (Path(beside) / parts[-1]).exists():
        return Path(beside) / parts[-1]
    return named


def portable_record(record: Any, output_root: str | os.PathLike[str] | None = None, *,
                    find_moved: bool = False) -> Any:
    """A copy of a record with every full path in it named by `portable_path`.

    Every string that is a full path is renamed, whatever its key, so a new field cannot
    leak a folder. Licences, checksums, prompts and settings are left as they are.
    `find_moved` is for records already on disk: a path from another machine or an older
    layout keeps its place in the output folder when the file is found here."""
    def walk(value: Any, key: str | None = None) -> Any:
        if key in NOT_FILE_NAMES:
            return value
        if isinstance(value, dict):
            return {name: walk(item, name) for name, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [walk(item, key) for item in value]
        if is_full_path(value):
            return portable_path(resolve_path(value, output_root) if find_moved else value, output_root)
        return value
    return walk(record)


def _full(path: str | os.PathLike[str]) -> str:
    """A file's full path, for a writer to hand to the rule: a path named from where the
    command ran would otherwise be taken for one that is already portable."""
    return os.path.abspath(os.fspath(path))


def record_text(record: Any) -> str:
    """A record as its file holds it: the layout every `.provenance.json` has."""
    return json.dumps(record, indent=2, sort_keys=True) + "\n"


def write_run_record(path: Path, record: dict[str, Any], *,
                     output_root: str | os.PathLike[str] | None = None) -> Path:
    """The one way to write a run's own record beside its model (`<run>.json`): what it was
    given and how long it took. It is not the licence record and gains no `made_with`, but it
    travels with the model too, so its files are named by `portable_path` all the same."""
    path = Path(path)
    path.write_text(record_text(portable_record(record, output_root)), encoding="utf-8")
    return path


def copy_record(source: Path, target: Path, *, output_root: str | os.PathLike[str] | None = None) -> Path:
    """Copy a record to another place, portable on the way (the one copied may be an old one).
    Nothing is added to it. One with no full path in it, and a file that is not a record,
    are copied byte for byte."""
    source, target = Path(source), Path(target)
    data = source.read_bytes()
    try:
        record = json.loads(data.decode("utf-8"))
    except ValueError:
        record = None
    clean = portable_record(record, output_root)
    if isinstance(record, dict) and clean != record:
        target.write_text(record_text(clean), encoding="utf-8")   # a copy: stamped when it was made, so not stamped again
    else:
        target.write_bytes(data)
    return target


def write_provenance(path: Path, record: dict[str, Any], *, atomic: bool = False,
                     output_root: str | os.PathLike[str] | None = None) -> Path:
    """The one way to write a `.provenance.json`.

    Stamps `made_with` first, so a writer cannot forget it, then writes the record with
    its files named by `portable_path`, so no writer can leak this machine's folders.
    `output_root` is the output folder the files are named from: the studio's own when left
    out. Old records without `made_with`, or with full paths, still load. `atomic` writes
    beside the file and replaces it, so a crash never leaves half a record for a model
    that exists.
    """
    path = Path(path)
    stamp_provenance(record)
    text = record_text(portable_record(record, output_root))
    if not atomic:
        path.write_text(text, encoding="utf-8")
        return path
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


# What a helper machine's own record must agree with this Mac's on, for the licence to stand.
HELPER_MUST_MATCH = (("model", "id"), ("model", "weights"), ("license", "name"), ("license", "url"),
                     ("license", "classification"), ("prompt",), ("settings",))


def with_helper(record: dict[str, Any], theirs: Any, *, helper: str, platform: str, system: str,
                seconds: float | None = None) -> dict[str, Any]:
    """Finish the record of something a helper machine made (docs/helper.md).

    `record` is this Mac's own: its licence text comes from `LICENSES` here, never from the
    other computer. `theirs` is the record the helper's runner wrote. Where the two disagree
    on the model, its files, the licence or what was asked for, we cannot say what made the
    file, so its class becomes "unverified" and the record says what differed. `ran_on`
    names the helper either way."""
    ran_on: dict[str, Any] = {"helper": helper, "platform": platform, "system": system}
    if seconds is not None:
        ran_on["engine_seconds"] = round(float(seconds), 1)
    differs = []
    for path in HELPER_MUST_MATCH:
        mine, other = record, theirs
        for key in path:
            mine = mine.get(key) if isinstance(mine, dict) else None
            other = other.get(key) if isinstance(other, dict) else None
        if mine != other:
            differs.append(".".join(path))
    if differs:
        ran_on["differs"] = differs
        ran_on["note"] = ("The helper's own record did not match this Mac's, so the licence is not verified. "
                          "Check what is installed on the helper.")
        record["license"] = {**record.get("license", {}), "classification": "unverified", "verified": False}
    record["ran_on"] = ran_on
    return record


def glb_generator() -> str:
    return f"{MADE_WITH_NAME} {__version__}"


def set_glb_generator(path: Path, generator: str | None = None) -> Path:
    """Set `asset.generator` in a GLB and change nothing else.

    Done on the final file, after the last export (Blender writes its own value on the way
    through). The JSON chunk is re-padded to 4 bytes and the total length updated; the
    binary chunk is left untouched.
    """
    path = Path(path)
    data = path.read_bytes()
    if len(data) < 12:
        raise ValueError(f"not a GLB version 2 file: {path}")
    magic, gl_version, _ = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or gl_version != 2:
        raise ValueError(f"not a GLB version 2 file: {path}")
    offset = 12
    while offset + 8 <= len(data):
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        if chunk_type == GLB_JSON_CHUNK:
            start = offset + 8
            document = json.loads(data[start:start + chunk_length])
            asset = document.setdefault("asset", {})
            asset["generator"] = generator or glb_generator()
            payload = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
            payload += b" " * ((4 - len(payload) % 4) % 4)
            body = (data[:offset] + struct.pack("<II", len(payload), chunk_type) + payload
                    + data[start + chunk_length:])
            body = body[:8] + struct.pack("<I", len(body)) + body[12:]
            path.write_bytes(body)
            return path
        offset += 8 + chunk_length
    raise ValueError(f"no JSON chunk in {path}")


@dataclass(frozen=True)
class LicenseProfile:
    classification: str
    folder: str
    license_name: str
    license_url: str
    conditions: tuple[str, ...]
    models: tuple[str, ...]


# The strictest class: the model may only be used for non-commercial research, and so may what it
# makes. Nothing made from such a file is ever recorded under a softer class (`mixed_class`).
RESEARCH_ONLY = "research-only"
USE_LIMIT = ("Research and learning use only, never for money. {whose} licence does not let you sell this, "
             "or use it in a game you make money from.")


def use_limit(classification: Any, whose: str = "Its") -> str | None:
    """What a person is told about a file of this class, in plain words. None when the class
    sets no such limit. The studio, the agent tools and the command line all say this."""
    return USE_LIMIT.format(whose=whose) if classification == RESEARCH_ONLY else None


def mixed_class(classes: Any) -> str:
    """The class of something made from several sources. Research-only anywhere makes the whole
    research-only: a limit on what a model makes does not wash out by mixing. Otherwise the rule
    there always was: all the same class keeps it, anything else (or nothing known) is unverified."""
    found = {item or "unverified" for item in classes}
    if RESEARCH_ONLY in found:
        return RESEARCH_ONLY
    return found.pop() if len(found) == 1 else "unverified"


def limit_words(licences: Any, classification: Any) -> str | None:
    """The use limit a joined licence carries: the first source's own words, else the class's."""
    if classification != RESEARCH_ONLY:
        return None
    own = next((item["use_limit"] for item in licences if isinstance(item, dict) and item.get("use_limit")), None)
    return own or use_limit(classification)


# Qwen confirmed on 2026-09-21 that outputs are not part of the licensed Materials, so the
# pictures belong to whoever made them. The model runs on the user's own machine and its
# weights are never redistributed by us. The statement is cited so the record stands alone.
QWEN_OUTPUT_STATEMENT = "https://x.com/QwenDevs/status/2101917379785838660"
QWEN_OUTPUT_RIGHTS = (
    "The pictures you generate are yours: Qwen confirmed that outputs are not part of the "
    f"licensed Materials ({QWEN_OUTPUT_STATEMENT}, 21 Sept 2026). The model runs on your own "
    "machine; its weights are not redistributed."
)
FLUX_OUTPUT_RIGHTS = (
    "The pictures you generate are yours, for any use including commercial: FLUX.2 [klein] 4B "
    "and its Qwen3-4B text encoder are both Apache-2.0."
)


# The model, its MLX conversion and every part inside it (DiT, VAE, text encoder) are
# Apache-2.0, checked on both Hugging Face cards 2026-11-20. What the model was trained on
# is not published: that is said here so the record does not read as more than it is.
MOSS_OUTPUT_RIGHTS = (
    "The sounds you generate are yours, for any use including commercial: MOSS-SoundEffect "
    "v2.0 and its MLX conversion are Apache-2.0. The model's training data is not published."
)


# Voice lines. Both models, their MLX conversions and mlx-audio (MIT), which runs them, were
# checked on their Hugging Face cards 2026-11-20. The voices are the preset ones each model
# ships with: nothing here copies a person's voice, and the record says so.
KOKORO_OUTPUT_RIGHTS = (
    "The lines you generate are yours, for any use including commercial: Kokoro-82M, its MLX "
    "conversion and its preset voices are Apache-2.0. Its maker says it was trained only on "
    "audio that is free to use; we have not checked that."
)
QWEN_TTS_OUTPUT_RIGHTS = (
    "The lines you generate are yours, for any use including commercial: Qwen3-TTS and its MLX "
    "conversion are Apache-2.0, with no region limits. The model's training data is not published."
)
VOICE_PRESET_RULE = (
    "The voice is a preset one shipped with the model. No person's voice was copied to make this line."
)


# Music. The weights (ACE-Step/Ace-Step1.5: music model, song planner, text reader, sound
# decoder) and the ace-step package that runs them are MIT, checked on the Hugging Face card
# and the GitHub repository 2026-11-20. The card's own words on training data are repeated as
# its makers' statement, not as something we checked.
ACE_STEP_OUTPUT_RIGHTS = (
    "The music you generate is yours, for any use including commercial: ACE-Step 1.5 and the "
    "code that runs it are MIT, and its model card says the music may be used commercially."
)
ACE_STEP_TRAINING_STATEMENT = (
    "Its makers say it was trained on licensed music, royalty-free and public-domain music, and "
    "audio made from MIDI; we have not checked that. They also warn that a tune can come out "
    "sounding like an existing one by chance: listen before you ship."
)
MUSIC_WORDS_ONLY_RULE = (
    "Made from words alone. No recording was given to the model to copy or restyle."
)



# The move maker: NVIDIA Kimodo makes the move, and Meta Llama 3 reads the description for it.
# Each LICENSE file was read in its Hugging Face snapshot on 2026-12-11.
#   nvidia/Kimodo-SOMA-RP-v1.2: NVIDIA Open Model License (dated 24 Oct 2025). Commercially
#     usable, no revenue limit and no product credit (its "Built on NVIDIA Cosmos" line is for
#     Cosmos models only). Alone it would be commercial-clear, as DINOv3 is.
#   meta-llama/Meta-Llama-3-8B-Instruct: Meta Llama 3 Community License. A product credit, a
#     limit of 700 million monthly users and an acceptable-use policy: a credit and a threshold,
#     which is what makes SF3D and Qwen-Image conditional.
#   The two LLM2Vec add-ons (McGill NLP): MIT on their cards. They change Llama 3 and do nothing
#     without it. The Kimodo code is Apache-2.0 and the LLM2Vec code inside it MIT.
# No move is made without the reader, so the strictest part sets the class.
KIMODO_OUTPUT_RIGHTS = (
    "The moves you make are yours: NVIDIA says the move model is ready for commercial use and "
    "claims no ownership of what it makes (NVIDIA Open Model License)."
)
KIMODO_USE_TERMS = (
    "Use of the move model must follow NVIDIA's Trustworthy AI terms "
    "(https://www.nvidia.com/en-us/agreements/trustworthy-ai/terms/) and export and sanctions rules."
)
KIMODO_TRAINING_STATEMENT = (
    "NVIDIA says the move model was trained on Bones Rigplay, a motion-capture set it does not "
    "publish; we have not checked that."
)
LLAMA3_LICENSE_URL = "https://huggingface.co/meta-llama/Meta-Llama-3-8B-Instruct/blob/main/LICENSE"
LLAMA3_CREDIT = (
    "Your description is read by Meta Llama 3. Its licence asks a product or service that uses "
    "Llama 3 to show \"Built with Meta Llama 3\" and to follow Meta's Acceptable Use Policy "
    f"({LLAMA3_LICENSE_URL}). Whether a game that only ships the move counts is for you to check."
)
LLAMA3_THRESHOLD = (
    "A company with more than 700 million monthly users needs its own licence from Meta."
)
LLAMA3_NO_OTHER_MODEL = (
    "Llama 3 and what it produces must not be used to improve another large language model."
)

# Whichever remover this machine runs (image_to_3dlab/matte.py picks it); both are MIT.
MATTE_LICENSES = {
    "birefnet-lite-lean": "MIT (BiRefNet)",
    "birefnet-general-lite": "MIT (BiRefNet)",
    "u2net": "MIT code / Apache-2.0 U-2-Net",
}

# What the DINOv3 License asks (text dated 19 Aug 2025, read 2026-11-06). It has no commercial
# limit, revenue threshold or product credit, so it does not make a model conditional. Its use
# bans still bind, so every record that carries the encoder names them.
DINOV3_TERMS = (
    ("The DINOv3 License allows commercial use, with no revenue limit. Credit is only required "
     "in published research."),
    ("The DINOv3 License bans military, nuclear, espionage, gun and illegal-weapon uses, and "
     "use that breaks sanctions or export rules."),
    "Anyone who hands out the encoder weights must include the DINOv3 License.",
)

# ActionMesh V2 (Meta) makes a 3D model copy the movement in a video. Its weights, and the code
# that runs them, are under the FAIR Noncommercial Research License v1 (text dated 18 Aug 2025,
# read 2026-12-30 at facebookresearch/ActionMeshV2 commit faa3d3c). Unlike every other model
# here, the licence limits what the model MAKES, not only running it (clause 1.b.i), so a
# character animated with it is research-only too, and so is anything made from that file.
# The Apple port we run (vanch007/mlx-actionmesh-v2) labels its code MIT, but it is a port of
# Meta's code, and clause 1.b.ii puts derivative works under the same licence: we treat the code
# as FAIR too, never copy it into this repository, and clone it at install.
ACTIONMESH_LICENSE_URL = ("https://github.com/facebookresearch/ActionMeshV2/blob/"
                          "faa3d3c092b989f65af71afe911b18751c54abd8/LICENSE.txt")
ACTIONMESH_USE_LIMIT = USE_LIMIT.format(whose="Meta's")
ACTIONMESH_OUTPUT_LIMIT = (
    "The limit covers what the model makes, not only running it. Clause 1.b.i: \"You will not use the "
    "Research Materials or any outputs or results of the Research Materials in connection with any "
    "commercial uses or for any uses other than Noncommercial Research Uses\"."
)
ACTIONMESH_DERIVED_RULE = (
    "Anything made from the moving model (saved as another file type, put together with other "
    "models, added to a kit) carries the same limit."
)
ACTIONMESH_OTHER_TERMS = (
    "Research you publish that used it must say so (clause 1.b.iii).",
    ("The weights and the code may only be passed on under this same licence, with a copy of it "
     "(clause 1.b.ii)."),
    "Meta's FAIR Acceptable Use Policy applies (clause 1.b.iv).",
)
ACTIONMESH_BUNDLED = (
    "The download also holds two models with freer licences of their own, which change nothing "
    "above: DINOv2-large (Meta, Apache-2.0) reads the video and the TripoSG shape reader "
    "(VAST-AI, MIT) reads the model."
)

LICENSES = {
    "sf3d": LicenseProfile(
        classification="commercial-conditional",
        folder="conditional",
        license_name="Stability AI Community License",
        license_url="https://huggingface.co/stabilityai/stable-fast-3d/blob/main/LICENSE.md",
        conditions=(
            "Commercial registration required.",
            "Enterprise license required at or above the applicable annual-revenue threshold.",
        ),
        models=("stabilityai/stable-fast-3d",),
    ),
    "hunyuan-comfyui": LicenseProfile(
        classification="territory-restricted",
        folder="conditional",
        license_name="Tencent Hunyuan 3D 2.1 Community License",
        license_url="https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1/blob/main/LICENSE",
        conditions=(
            "Use and outputs are not licensed in the EU, UK, or South Korea.",
            "Additional distribution, attribution, and commercial conditions apply.",
        ),
        models=("tencent/Hunyuan3D-2.1",),
    ),
    "trellis2": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="MIT (TRELLIS.2) + DINOv3 License",
        license_url="https://huggingface.co/microsoft/TRELLIS.2-4B",
        conditions=(
            "TRELLIS.2 model code and weights are MIT licensed.",
            "The DINOv3 image encoder is governed by the separate DINOv3 License.",
            *DINOV3_TERMS,
            "BRIA RMBG-2.0 is disabled and must not be loaded in commercial runs.",
        ),
        models=("microsoft/TRELLIS.2-4B",),
    ),
    # Same two licences as TRELLIS.2, so the same class: an MIT model with a DINOv3 encoder.
    "pixal3d": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="MIT (code + flow weights); DINOv3 License (bundled encoder)",
        license_url="https://huggingface.co/raven38/pixal3d-sv-q8_0-v1",
        conditions=(
            "Pixal3D code and flow weights are MIT licensed.",
            "The bundled DINOv3 image encoder is governed by the separate DINOv3 License.",
            *DINOV3_TERMS,
        ),
        models=("raven38/pixal3d-sv-q8_0-v1",),
    ),
    "qwen-image-2.1": LicenseProfile(
        # Qwen confirmed the outputs are the user's, and the model runs on their own machine;
        # the one condition left is the credit, so it sits with the other conditional models.
        classification="commercial-conditional",
        folder="conditional",
        license_name="Qwen Research License Agreement",
        license_url="https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE",
        conditions=(
            QWEN_OUTPUT_RIGHTS,
            "Attribution: say 'Built with Qwen'.",
        ),
        models=("Qwen/Qwen-Image-2.1",),
    ),
    # Apache-2.0 all the way down: the model (BFL's card: "open weights available for
    # commercial use"), its GGUF quantisation, the VAE shipped in the same repo, and the
    # Qwen3-4B text encoder (Apache-2.0, unlike Qwen-Image's research licence). Checked
    # on each Hugging Face card 2026-10-30.
    "flux2-klein-4b": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="Apache-2.0",
        license_url="https://huggingface.co/black-forest-labs/FLUX.2-klein-4B",
        conditions=(FLUX_OUTPUT_RIGHTS,),
        models=("black-forest-labs/FLUX.2-klein-4B", "Qwen/Qwen3-4B"),
    ),
    # Text to sound effect, run through the moss-sfx-mlx port (also Apache-2.0).
    "moss-soundeffect-v2": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="Apache-2.0",
        license_url="https://huggingface.co/OpenMOSS-Team/MOSS-SoundEffect-v2.0",
        conditions=(MOSS_OUTPUT_RIGHTS,),
        models=("OpenMOSS-Team/MOSS-SoundEffect-v2.0", "mlx-community/MOSS-SoundEffect-v2.0-4bit"),
    ),
    # Text to a spoken line, both run through mlx-audio (MIT).
    "kokoro-82m": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="Apache-2.0",
        license_url="https://huggingface.co/hexgrad/Kokoro-82M",
        conditions=(KOKORO_OUTPUT_RIGHTS, VOICE_PRESET_RULE),
        models=("hexgrad/Kokoro-82M", "mlx-community/Kokoro-82M-bf16"),
    ),
    "qwen3-tts-customvoice": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="Apache-2.0",
        license_url="https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        conditions=(QWEN_TTS_OUTPUT_RIGHTS, VOICE_PRESET_RULE),
        models=("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit"),
    ),
    # Text to music, run by its makers' own ace-step package (MIT).
    "ace-step-1.5": LicenseProfile(
        classification="commercial-clear",
        folder="commercial",
        license_name="MIT",
        license_url="https://huggingface.co/ACE-Step/Ace-Step1.5",
        conditions=(ACE_STEP_OUTPUT_RIGHTS, ACE_STEP_TRAINING_STATEMENT, MUSIC_WORDS_ONLY_RULE),
        models=("ACE-Step/Ace-Step1.5",),
    ),
    # Words to a move: NVIDIA Kimodo, with Meta Llama 3 reading the words (see the notes above).
    "kimodo-soma-rp": LicenseProfile(
        classification="commercial-conditional",
        folder="conditional",
        license_name="NVIDIA Open Model License (move model) + Meta Llama 3 Community License (text reader)",
        license_url="https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/",
        conditions=(KIMODO_OUTPUT_RIGHTS, KIMODO_USE_TERMS, LLAMA3_CREDIT, LLAMA3_THRESHOLD,
                    LLAMA3_NO_OTHER_MODEL, KIMODO_TRAINING_STATEMENT),
        models=("nvidia/Kimodo-SOMA-RP-v1.2", "meta-llama/Meta-Llama-3-8B-Instruct",
                "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp",
                "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised"),
    ),
    # A video and a 3D model to that model moving: Meta ActionMesh V2, run by its Apple port.
    "actionmesh-v2": LicenseProfile(
        classification=RESEARCH_ONLY,
        folder="research_only",
        license_name="FAIR Noncommercial Research License v1 (Meta)",
        license_url=ACTIONMESH_LICENSE_URL,
        conditions=(ACTIONMESH_USE_LIMIT, ACTIONMESH_OUTPUT_LIMIT, ACTIONMESH_DERIVED_RULE,
                    *ACTIONMESH_OTHER_TERMS, ACTIONMESH_BUNDLED),
        models=("facebook/ActionMeshV2", "vanch007/ActionMeshV2-MLX-bf16"),
    ),
}


def load_run_manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read run manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("run manifest must be an object with schema_version 1")
    return data


def validate_run_policy(
    backend: str,
    use_case: str,
    distribution: str,
    allow_conditional: bool,
    model_identity: str | None = None,
    allow_unverified: bool = False,
    commercial_intent: bool = False,
    allow_research_only: bool = True,
) -> LicenseProfile:
    if use_case not in {"showcase", "game"}:
        raise ValueError("use_case must be 'showcase' or 'game'")
    if distribution not in {"private", "public", "worldwide"}:
        raise ValueError("distribution must be 'private', 'public', or 'worldwide'")
    try:
        profile = LICENSES[backend]
    except KeyError as exc:
        raise ValueError(
            f"backend {backend!r} has no reviewed license profile"
        ) from exc
    if profile.classification != "commercial-clear" and not allow_conditional:
        raise ValueError(
            f"{backend} is {profile.classification}; manifest disallows conditional models"
        )
    if commercial_intent and profile.classification != "commercial-clear":
        raise ValueError(
            f"{backend} is {profile.classification}; commercial_intent does not allow it"
        )
    # research-only is stricter than conditional and is not covered by allow_conditional.
    # A non-commercial model is refused for anything but a private showcase, whatever the
    # manifest says. The limit is on what it makes as well as on running it (ActionMesh V2's
    # licence, clause 1.b.i, says so in terms): the record carries it, and `mixed_class`
    # keeps it on everything made from that file.
    if profile.classification == RESEARCH_ONLY and not allow_research_only:
        raise ValueError(
            f"{backend} is research-only; license_policy.allow_research_only is false"
        )
    if profile.classification == RESEARCH_ONLY and not (
        use_case == "showcase" and distribution == "private"
    ):
        raise ValueError(
            f"{backend} is research-only (non-commercial); it is permitted only for a "
            f"private showcase, not for use_case={use_case!r} distribution={distribution!r}"
        )
    if (
        use_case == "game"
        and distribution == "worldwide"
        and backend == "hunyuan-comfyui"
    ):
        raise ValueError(
            "Hunyuan outputs are not cleared for worldwide game distribution"
        )
    if not allow_unverified and (
        model_identity is None or model_identity not in profile.models
    ):
        if model_identity is None:
            raise ValueError(
                f"{backend} has no reviewed model identity; declare it in a run manifest "
                "with license_policy.allow_unverified: true if you have verified the "
                "licence yourself"
            )
        raise ValueError(
            f"model identity {model_identity!r} is not in the reviewed licence profile for "
            f"{backend}; declare it in a run manifest with license_policy.allow_unverified: true "
            f"if you have verified the licence yourself"
        )
    return profile


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# The in-repo MLX port is MIT. The weights it loads are not.
HUNYUAN_MLX_CODE_COMPONENT = {
    "component": "ZimengXiong/hunyuan3d-mlx (in-repo shape+paint port)",
    "purpose": "MLX generation code tracked in this repository",
    "license": "MIT",
    "license_url": "hunyuan_mlx/LICENSE",
    "commercial_status": "commercial-clear",
}


def _hunyuan_weight_component(component: str, purpose: str, weights: str | None) -> dict[str, Any]:
    """One Tencent weight entry. `weights` is the file or repo this run actually loaded."""
    profile = LICENSES["hunyuan-comfyui"]
    record: dict[str, Any] = {
        "component": component,
        "purpose": purpose,
        "license": profile.license_name,
        "license_url": profile.license_url,
        "commercial_status": "territory-restricted",
        "conditions": list(profile.conditions),
    }
    if weights is not None:
        record["weights"] = weights
    return record


def write_hunyuan_sidecar(
    output: Path,
    image: Path,
    *,
    backend: str,
    parameters: dict[str, Any] | None = None,
    shape: bool = False,
    paint: bool = False,
    shape_weights: str | None = None,
    paint_weights: str | None = None,
    include_code: bool = False,
    output_root: str | os.PathLike[str] | None = None,
) -> Path:
    """Write a schema-1 licence sidecar beside a Hunyuan export.

    A shape-only export passes `shape` and leaves `paint` false, so the record
    does not claim a paint model. A paint export names the weights it loaded.
    """
    if not shape and not paint:
        raise ValueError("a Hunyuan export must name the shape or paint weights it loaded")
    output = Path(output)
    image = Path(image)
    profile = LICENSES["hunyuan-comfyui"]
    components: list[dict[str, Any]] = []
    if include_code:
        components.append(dict(HUNYUAN_MLX_CODE_COMPONENT))
    if shape:
        components.append(_hunyuan_weight_component(
            "Tencent Hunyuan3D-2/2.1 shape weights",
            "shape-stage diffusion model",
            shape_weights,
        ))
    if paint:
        components.append(_hunyuan_weight_component(
            "Tencent Hunyuan3D-2/2.1 paint weights (MLX-ready conversion)",
            "paint-stage texture generation model",
            paint_weights,
        ))
    record = {
        "schema_version": 1,
        "backend": backend,
        "input": {
            "path": _full(image),
            "sha256": sha256_file(image),
            "source": "user-provided",
        },
        "output": {
            "path": _full(output),
            "sha256": sha256_file(output),
            "classification": profile.classification,
        },
        "model": {
            "backend": backend,
            "parameters": parameters or {},
        },
        "license": {
            "name": profile.license_name,
            "url": profile.license_url,
            "conditions": list(profile.conditions),
        },
        "components": components,
    }
    return write_provenance(output.with_suffix(".provenance.json"), record, output_root=output_root)


def hunyuan_paint_run_dir(outputs_root: Path, stem: str) -> Path:
    """A folder this process owns. Two runs do not share textured_mesh_pbr.glb."""
    safe = stem.replace("/", "_").replace("\\", "_") or "paint"
    return Path(outputs_root) / f"{safe}-{os.getpid()}"


def _git_revision(repo: Path) -> str | None:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _pipeline_revision() -> dict[str, Any] | None:
    """This repository's commit, and whether the tree was dirty when the run started.

    Distinct from `backend_revision`, which is the vendored backend checkout. The
    patches in `scripts/patch_trellis_*.py` change what the backend *does* while living
    here, so the backend SHA alone does not identify the code that produced an asset.

    Without this, runs are only comparable by parameters -- and parameters can lie. The
    pangolin generated on 2026-08-02 declares `bake_target_faces: 200000`, but the fix
    that made that value take effect on Metal landed five days later, so the number in
    its sidecar was never what ran.

    `dirty` matters as much as the commit: uncommitted changes mean the SHA does not
    pin the code, and a benchmark built on such a run is not reproducible.
    """
    repo = Path(__file__).resolve().parents[1]
    commit = _git_revision(repo)
    if commit is None:
        return None
    try:
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return {"commit": commit, "dirty": None}
    return {"commit": commit, "dirty": bool(status)}


def _package_versions() -> dict[str, str]:
    result = {}
    for package in ("torch", "torchvision", "rembg", "transformers", "trimesh"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            pass
    return result


def finalize_output(
    generated: Path,
    image: Path,
    output_root: Path,
    backend: str,
    profile: LicenseProfile,
    intent: dict[str, Any],
    parameters: dict[str, Any],
    source_manifest: Path | None,
    backend_repo: Path | None = None,
    model_identity: str | None = None,
) -> tuple[Path, Path]:
    run_id = uuid.uuid4().hex[:12]
    verified = model_identity is not None and model_identity in profile.models
    classification = profile.classification if verified else "unverified"
    destination_dir = output_root.resolve() / profile.folder
    destination_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{image.stem}__{backend}__{classification}__{run_id}"
    destination = destination_dir / f"{stem}{generated.suffix.lower()}"
    generated.replace(destination)
    if destination.suffix.lower() == ".glb":
        set_glb_generator(destination)   # after the move, so the file that travels carries it

    if verified:
        license_record: dict[str, Any] = {
            "name": profile.license_name,
            "url": profile.license_url,
            "conditions": list(profile.conditions),
        }
    else:
        license_record = {
            "name": "Unverified — user-declared model",
            "verified": False,
            "conditions": [
                "Verify this model's licence yourself; this run used an identity not in the reviewed profile."
            ],
        }

    model_record: dict[str, Any] = {"backend": backend, "parameters": parameters}
    if model_identity is not None:
        model_record["identity"] = model_identity

    record = {
        "schema_version": 1,
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "intent": intent,
        "input": {
            "path": _full(image),
            "sha256": sha256_file(image),
            "source": "user-provided",
        },
        "output": {
            "path": _full(destination),
            "sha256": sha256_file(destination),
            "classification": classification,
        },
        "model": model_record,
        "license": license_record,
        "components": (
            [
                {
                    "component": f"rembg/{matte_model()}",
                    "purpose": "background removal",
                    "license": MATTE_LICENSES[matte_model()],
                    "commercial_status": "commercial-clear",
                }
            ]
            if backend in {"sf3d", "trellis2"}
            else []
        )
        + (
            [
                {
                    "component": "facebook/dinov3-vitl16-pretrain-lvd1689m",
                    "purpose": "image conditioning",
                    "license": "DINOv3 License",
                    "commercial_status": "commercial-clear",
                    "license_url": "https://ai.meta.com/resources/models-and-libraries/dinov3-license/",
                },
                {
                    "component": "BRIA RMBG-2.0",
                    "purpose": "background removal",
                    "loaded": False,
                    "commercial_status": "blocked",
                    "note": "Explicitly disabled by repository patch.",
                },
            ]
            if backend == "trellis2"
            else []
        ),
        "software": {
            "packages": _package_versions(),
            "backend_revision": _git_revision(backend_repo) if backend_repo else None,
            "pipeline_revision": _pipeline_revision(),
        },
        "source_manifest": {
            "path": str(source_manifest.resolve()),
            "sha256": sha256_file(source_manifest),
        }
        if source_manifest
        else None,
    }
    # In the studio's output folder the files are named from it, as every other record there
    # is (the studio hands this a job's own folder). Anywhere else, from the folder given.
    in_studio = _inside(str(destination), str(OUTPUT_ROOT)) is not None
    sidecar = write_provenance(destination.with_suffix(".provenance.json"), record,
                               output_root=None if in_studio else output_root)
    return destination, sidecar


def read_run_record(glb: Path) -> dict[str, Any] | None:
    """The run's own record beside a model: `.provenance.json`, or `.json` on older runs."""
    for suffix in (".provenance.json", ".json"):
        try:
            record = json.loads(glb.with_suffix(suffix).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            return record
    return None


def read_model_record(glb: Path) -> dict[str, Any] | None:
    """Read a licence-bearing record beside a model, including older run records."""
    for suffix in (".provenance.json", ".json", ".retopo-repaint.json"):
        try:
            record = json.loads(glb.with_suffix(suffix).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("license"):
            return record
    return None


def _output_class(record: dict[str, Any]) -> str | None:
    """A record's output classification, wherever its schema keeps it (models: output.classification;
    pictures keep `output` as a path and the class beside it)."""
    output = record.get("output")
    return (output.get("classification") if isinstance(output, dict) else None) or record.get("classification")


def record_use_limit(record: Any) -> str | None:
    """What to tell a person about the file a record sits beside: the record's own words when its
    licence has them, else the words for its class. None when there is no limit to tell."""
    if not isinstance(record, dict):
        return None
    licence = record.get("license")
    own = licence.get("use_limit") if isinstance(licence, dict) else None
    return own or use_limit(_output_class(record))


def write_derived_sidecar(
    source: Path, output: Path, *, operation: str,
    source_record: dict[str, Any] | None = None,
    component_records: Sequence[dict[str, Any]] = (),
    output_root: str | os.PathLike[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    """Keep the full licence ancestry while recording this derived file's identity. `extra` is
    whatever else is worth knowing about how it was made; it never replaces what is recorded here."""
    import copy

    source_record = source_record if source_record is not None else read_model_record(source)
    unknown = {"name": "Unverified — source licence unavailable", "verified": False,
               "conditions": ["Verify the source model's licence before use."]}
    origin = source_record or {}
    licence = copy.deepcopy(origin.get("license") or unknown)
    # a picture's record keeps its output as a plain path: only a structured one carries a class
    classification = _output_class(origin) or "unverified"
    records = [origin, *component_records]
    unchecked = False
    if component_records:
        licences = [r.get("license") or unknown for r in records]
        conditions = []
        for item in licences:
            for term in item.get("conditions", []) if isinstance(item, dict) else []:
                if term not in conditions:
                    conditions.append(term)
        licence = {"name": " + ".join(str(item.get("name", "Unverified")) if isinstance(item, dict)
                                       else str(item) for item in licences), "conditions": conditions}
        classes = {_output_class(r) or "unverified" for r in records}
        classification = mixed_class(classes)
        words = limit_words(licences, classification)
        if words:
            licence["use_limit"] = words
        unchecked = "unverified" in classes
    if classification == "unverified" or unchecked:
        licence = {**licence, "verified": False} if isinstance(licence, dict) else {"name": licence, "verified": False}
    record = {
        "schema_version": 1, "operation": operation,
        "input": {"path": _full(source), "sha256": sha256_file(source)},
        "output": {"path": _full(output), "sha256": sha256_file(output), "classification": classification},
        "model": copy.deepcopy(origin.get("model", {})), "license": licence,
        "components": [copy.deepcopy(c) for r in records for c in r.get("components", [])],
        "source_record": source_record, "component_records": list(component_records),
    }
    record = {**(extra or {}), **record}
    return write_provenance(output.with_suffix(".provenance.json"), record, atomic=True, output_root=output_root)
