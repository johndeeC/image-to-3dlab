#!/usr/bin/env python3
"""Install the move maker: NVIDIA Kimodo, which makes a move from a description.

Nothing happens until you say yes:

    python scripts/bootstrap_moves.py            # says what it wants, then asks
    python scripts/bootstrap_moves.py --yes      # for the studio and for agents
    python scripts/bootstrap_moves.py --check    # exit 0 if installed, 1 if not
    python scripts/bootstrap_moves.py --verify   # ...and every big file is the one we tested

It needs three things, and skips whichever is already here:

1. Its own Python environment, `vendor/moves/.venv`: PyTorch and what Kimodo imports, each
   pinned to one version. Nothing with a GPL licence is in it, and that is checked.
2. NVIDIA's kimodo code (Apache-2.0), cloned to `vendor/moves/kimodo` at one commit. It is
   **not installed** as a package: its foot-slide fixer is C++ written for Intel chips and does
   not build on Apple ones. The runner puts the clone on its path and leaves the fixer off.
3. The weights, 17.5 GB, in the Hugging Face cache, each at one pinned revision:
   the move model (NVIDIA Open Model License), the text reader (Meta Llama 3, Meta's own
   licence) and the reader's two add-ons (MIT). Each large file is checked against its SHA-256.

**The text reader is gated.** Meta has to give your Hugging Face account access to Llama 3
before it can be fetched: ask on the model's page, wait for the email, sign in here. This
asks for the reader's smallest file first, before anything else is fetched, and says what to
do if the answer is no.

`AGENTS.md`: a download path must name the backend, name the route, state the size, and
require an affirmative answer. This prints all of that and stops, unless `--yes` is given
for non-interactive use. Defaulting to yes is not allowed, so it does not.

Apple Silicon only for now: that is the only machine this route has been run on.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import moves_api

from image_to_3dlab import host
from image_to_3dlab.provenance import sha256_file

ENGINE = moves_api.KIMODO
PYTHON_VERSION = "3.11"
# Everything in the environment, at the versions real moves were made with on 2026-12-11
# (`uv pip freeze`). transformers is the one version Kimodo itself asks for.
PACKAGES = [
    "torch==2.15.0", "transformers==5.1.0", "tokenizers==0.22.2", "peft==0.22.0", "accelerate==1.16.0",
    "safetensors==0.8.0", "huggingface-hub==1.33.0", "hf-xet==1.8.2", "numpy==2.4.6", "scipy==1.17.1",
    "hydra-core==1.3.8", "omegaconf==2.3.1", "antlr4-python3-runtime==4.9.3", "einops==0.8.2",
    "tqdm==4.70.1", "packaging==26.4", "pydantic==2.14.4", "pydantic-core==2.50.5",
    "annotated-types==0.8.0", "annotated-doc==0.0.7", "typing-inspection==0.4.5",
    "typing-extensions==4.16.0", "filelock==4.5.1", "fsspec==2026.9.0", "trimesh==5.2.4",
    "pillow==13.0.0", "bvhio==1.5.4", "spatial-transform==1.3.3", "pyglm==2.8.2", "psutil==7.2.2",
    "pyyaml==6.0.4", "regex==2026.12.10", "jinja2==3.1.6", "markupsafe==3.0.4", "sympy==1.14.0",
    "mpmath==1.3.0", "networkx==3.6.1", "httpx==0.29.0", "httpcore==1.0.9", "h11==0.16.0",
    "anyio==4.16.0", "certifi==2026.11.20", "idna==3.22", "click==8.5.1", "typer==0.29.3",
    "typer-slim==0.24.0", "rich==15.0.0", "markdown-it-py==4.3.0", "mdurl==0.1.2",
    "pygments==2.21.0", "shellingham==1.5.4", "setuptools==84.2.1",
]
PACKAGES_SIZE = "about 0.8 GB"          # measured: 838 MB on disk
CODE_SIZE = "about 0.1 GB"              # measured: 121 MB as a full clone; this fetches one commit
# What Kimodo's own package list also names. None of it is imported to make a move: a web
# page, a cloud client, viewers and video encoders (PyAV wraps FFmpeg, parts of which are GPL).
LEFT_OUT = ("gradio", "gradio-client", "boto3", "scenepic", "av", "viser", "py-soma-x", "kimodo")
# A licence that says GPL and is not the Lesser one. Read from each installed package's own record.
GPL = re.compile(r"(?<![A-Za-z])A?GPL", re.IGNORECASE)

# Every file fetched, per part, with the bytes Hugging Face lists. A large file carries its
# SHA-256 and is checked; a small one is fixed by the revision itself.
FILES: dict[str, list[tuple[str, int, str | None]]] = {
    "move-model": [
        ("model.safetensors", 1_133_177_724, "fdcef624140a12c0a4840192ce0b75cafb4e73228a893da3864b4a990d3e919e"),
        ("config.yaml", 675, None),
        ("LICENSE", 10_229, None),
        # small, but read by numpy: checked like the big ones
        ("stats/motion/body/mean.npy", 3_040, "d42f35f8bb7ef52fdec66ae29c5cf590bd038f4f1aabd2d560d1d0f78663ed6f"),
        ("stats/motion/body/std.npy", 3_040, "965bbad497726ef4e6c46b519827e2cbcb29f974214b25718d20a725b82279ed"),
        ("stats/motion/local_root/mean.npy", 160,
         "4c36e8e33d6d51e6c8206ac796a52b7b3a4da7f0dc49ebdbb4f130178e3e9d31"),
        ("stats/motion/local_root/std.npy", 160, "5f57b41f51ced7832cffa81702f6e04d8694e16475c184baec6c8be0e98c8dba"),
        ("stats/motion/global_root/mean.npy", 168,
         "6c110980f9a0386e57a8c186f8eac7f55dc05bade92f44c4b391450ada598da1"),
        ("stats/motion/global_root/std.npy", 168,
         "fb15aeed7143f5f0754611f0acf5fa5f55d1f6492a49c23e490fc62f7bf11fb0"),
    ],
    # Meta's repository also has an `original/` folder: the same weights again in another
    # format, 16 GB. Nothing here reads it, so it is not fetched.
    "text-reader": [
        ("config.json", 654, None),          # first: the smallest file, so a refusal costs nothing
        ("model-00001-of-00004.safetensors", 4_976_698_672,
         "d8cf9c4d0dd972e1a2131bfe656235ee98221679711a3beef6d46dadf0f20b5c"),
        ("model-00002-of-00004.safetensors", 4_999_802_720,
         "8d4782b4a69ef03845159ce1a15e272aadaaf134dc138d68f616098e8531729c"),
        ("model-00003-of-00004.safetensors", 4_915_916_176,
         "3acdd690e65c24f42a24581b8467af98bd3ca357444580f8012aacd2bd607921"),
        ("model-00004-of-00004.safetensors", 1_168_138_808,
         "67e9ad31c8c32abf3a55ee7fc7217b3ecb35fd3c74d98a5bd233e0e4d6964f46"),
        ("model.safetensors.index.json", 23_950, None),
        ("generation_config.json", 187, None),
        ("LICENSE", 7_801, None),
        ("USE_POLICY.md", 4_696, None),
    ],
    # The add-ons' repositories also hold two small Python files. They are not fetched: the
    # reader is built by Kimodo's own code, never by code that came with the weights.
    "reader-add-on-1": [
        ("adapter_model.safetensors", 167_829_552, "de9c8736618a13173c6a1623cdef1b75e86c69317f1073ae82cd516ac36a632d"),
        ("tokenizer.json", 9_085_671, "52b583ee1699c6ca4468f70885bd5f96dd1f7517292362a67581038afc04f4d8"),
        ("adapter_config.json", 794, None),
        ("config.json", 781, None),
        ("tokenizer_config.json", 51_042, None),
        ("special_tokens_map.json", 335, None),
    ],
    "reader-add-on-2": [
        ("adapter_model.safetensors", 167_829_552, "53f8f94ebdf396667ba99dd96e78203edae27bbcdbd1cf5f12b611e1d916b225"),
        ("adapter_config.json", 794, None),
    ],
}

USE = (
    "  What you make is yours: NVIDIA says the move model is ready for commercial use and\n"
    "  claims no ownership of what it makes.\n"
    "  The text reader is Meta Llama 3, under Meta's own licence: a product or service that\n"
    "  uses Llama 3 must show \"Built with Meta Llama 3\" and follow Meta's Acceptable Use\n"
    "  Policy, and a company with more than 700 million monthly users needs Meta's own licence.\n"
    "  Because of the reader, every move made here is recorded as commercial-conditional.\n"
    "  NVIDIA says the model was trained on a motion-capture set it does not publish. We have\n"
    "  not checked that."
)


def gated_help(repo: str) -> str:
    """What to do when Hugging Face will not hand a gated model over."""
    return (f"\nHugging Face refused {repo}: it is gated.\n"
            "Its maker has not given this Hugging Face account access yet, or nobody is signed in here.\n"
            f"  1. Open https://huggingface.co/{repo}, sign in, fill in the form and agree to the licence.\n"
            "  2. Wait for the email that says yes. It can take from minutes to a day.\n"
            "  3. Sign in on this computer: Setup, \"Hugging Face sign-in\" (or `hf auth login` in a terminal).\n"
            "  4. Run this again. It carries on from where it stopped.")


class Refused(Exception):
    """Hugging Face would not hand a gated model over."""


def part_files(part: moves_api.Part) -> list[tuple[str, int, str | None]]:
    return FILES[part.key]


def part_bytes(part: moves_api.Part) -> int:
    return sum(size for _, size, _ in part_files(part))


def total_bytes() -> int:
    return sum(part_bytes(part) for part in ENGINE.parts)


def here(part: moves_api.Part, hub: Path | None = None) -> bool:
    """Whether every file of `part` is already on this disk, at the pinned revision."""
    return not moves_api.part_missing(part, hub)


def installed() -> bool:
    return moves_api.is_installed(ENGINE)


# ----------------------------------------------------------------------------- the environment

def site_packages(root: Path) -> Path | None:
    """The environment's package folder, or None when there is no environment yet."""
    found = sorted((root / ".venv").glob("lib/python*/site-packages")) or \
        sorted((root / ".venv").glob("Lib/site-packages"))
    return found[0] if found else None


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def installed_packages(site: Path | None) -> dict[str, dict[str, str]]:
    """Each package installed in `site`, by its own record: its version and the licence it states."""
    found: dict[str, dict[str, str]] = {}
    for record in sorted(site.glob("*.dist-info/METADATA")) if site else ():
        name = version = ""
        licence: list[str] = []
        try:
            lines = record.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                break                                   # the headers end at the first blank line
            key, _, value = line.partition(":")
            value = value.strip()
            if key == "Name":
                name = value
            elif key == "Version":
                version = value
            elif key in {"License", "License-Expression"} or (key == "Classifier" and value.startswith("License")):
                licence.append(value)
        if name:
            found[canonical(name)] = {"version": version, "licence": "; ".join(licence)}
    return found


def packages_to_install(have: dict[str, dict[str, str]]) -> list[str]:
    """The pinned packages that are not here at their pinned version. Empty: nothing to fetch."""
    return [spec for spec in PACKAGES
            if have.get(canonical(spec.split("==")[0]), {}).get("version") != spec.split("==")[1]]


def gpl_packages(have: dict[str, dict[str, str]]) -> list[str]:
    """Installed packages whose own record says GPL (not the Lesser one). Must be empty. A
    licence "WITH" an exception is left out: that is how compiler runtime libraries are shared."""
    return sorted(f"{name} ({facts['licence']})" for name, facts in have.items()
                  if GPL.search(re.sub(r"\S+\s+WITH\s+\S+", "", facts["licence"])))


def unwanted_packages(have: dict[str, dict[str, str]]) -> list[str]:
    """Installed packages Kimodo's own list names and making a move never uses."""
    return sorted(name for name in have if name in LEFT_OUT)


def install_environment(runner: Callable[..., object] = subprocess.check_call, root: Path | None = None) -> None:
    """The engine's own venv and every pinned package. Kimodo itself is never installed into it.
    A venv that already holds every pin is left alone."""
    root = root or ENGINE.environment
    python = host.venv_python(root)
    wanted = packages_to_install(installed_packages(site_packages(root)))
    if python.exists() and not wanted:
        print("  Its Python environment is already here.", flush=True)
    else:
        uv = host.find_uv()
        if uv is None:
            raise SystemExit("uv is not installed. See https://docs.astral.sh/uv/ and run this again.")
        root.mkdir(parents=True, exist_ok=True)
        if not python.exists():
            runner([uv, "venv", str(root / ".venv"), "--python", PYTHON_VERSION])
        runner([uv, "pip", "install", "--python", str(python), *PACKAGES])
    check_environment(root)


def check_environment(root: Path | None = None) -> None:
    """Stop when something that must not be in the environment is in it."""
    have = installed_packages(site_packages(root or ENGINE.environment))
    if gpl_packages(have):
        raise SystemExit("A GPL package is in the move maker's environment: " + ", ".join(gpl_packages(have)))
    if unwanted_packages(have):
        raise SystemExit("A package the move maker does not use is in its environment: "
                         + ", ".join(unwanted_packages(have)))


def install_code(runner: Callable[..., object] = subprocess.check_call, root: Path | None = None,
                 repo: str | None = None) -> None:
    """NVIDIA's kimodo code at the pinned commit, as a clone. One commit, no history. A clone
    already at that commit is left alone."""
    root = root or ENGINE.environment
    clone = root / "kimodo"
    if moves_api.clone_commit(clone) == ENGINE.code_commit and (clone / "kimodo" / "model" / "load_model.py").is_file():
        print("  NVIDIA's kimodo code is already here.", flush=True)
        return
    if not (clone / ".git").exists():
        clone.mkdir(parents=True, exist_ok=True)
        runner(["git", "-C", str(clone), "init", "--quiet"])
        runner(["git", "-C", str(clone), "remote", "add", "origin", repo or ENGINE.code_repo])
    runner(["git", "-C", str(clone), "fetch", "--quiet", "--depth", "1", "origin", ENGINE.code_commit])
    runner(["git", "-C", str(clone), "checkout", "--quiet", "--detach", ENGINE.code_commit])


# ----------------------------------------------------------------------------- the weights

def is_refusal(exc: BaseException) -> bool:
    """Whether a download failed because Hugging Face would not hand the model over (a gated
    model with no access, or nobody signed in), as against a dropped connection."""
    if any(kind.__name__ in {"GatedRepoError", "RepositoryNotFoundError"} for kind in type(exc).__mro__):
        return True
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return status in {401, 403}


def check_file(name: str, path: Path, expected: str) -> None:
    """A cached copy that does not match is never deleted (another tool may share the cache);
    the user is told instead."""
    actual = sha256_file(path)
    if actual != expected:
        raise SystemExit(f"{name} at {path} is not the file we tested (SHA-256 {actual}, "
                         f"expected {expected}). Delete it and run setup again.")


def check_access(download: Callable[..., str], hub: Path | None = None) -> None:
    """Find out, before anything else is fetched, whether this account may have each gated part:
    ask for its first file, a few hundred bytes. That is the real question (may I download it?)
    and it works with every version of huggingface_hub. A part already on this disk is not asked
    about. Raises Refused, naming the model."""
    for part in ENGINE.parts:
        folder = moves_api.part_folder(part, hub)
        absent = [name for name, _, _ in part_files(part) if not (folder / name).exists()]
        if not part.gated or not absent:
            continue
        try:
            download(repo_id=part.repo, filename=absent[0], revision=part.revision)
        except Exception as exc:
            if is_refusal(exc):
                raise Refused(part.repo) from exc
            raise


def fetch_weights(download: Callable[..., str], hub: Path | None = None) -> None:
    """Each file at its pinned revision; the large ones checked against their SHA-256. A file
    already on this disk is not asked for again, but is still checked."""
    for part in ENGINE.parts:
        folder = moves_api.part_folder(part, hub)
        for name, size, expected in part_files(part):
            path = folder / name
            if path.exists():
                if expected and size > 1_000_000:
                    print(f"\nAlready here: {name} ({size / 1e9:.2f} GB), the {part.label}. Checking it...",
                          flush=True)
            else:
                if expected and size > 1_000_000:
                    print(f"\nFetching {name} ({size / 1e9:.2f} GB), the {part.label}, from {part.repo}...",
                          flush=True)
                try:
                    path = Path(download(repo_id=part.repo, filename=name, revision=part.revision))
                except Exception as exc:
                    if is_refusal(exc):
                        raise Refused(part.repo) from exc
                    raise
            if expected:
                check_file(name, path, expected)


def install_weights() -> None:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise SystemExit("huggingface_hub is not installed. uv sync") from exc
    fetch_weights(hf_hub_download)


def ask_hugging_face() -> None:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise SystemExit("huggingface_hub is not installed. uv sync") from exc
    try:
        check_access(hf_hub_download)
    except Refused:
        raise
    except Exception as exc:
        raise SystemExit(f"Could not ask Hugging Face for the text reader ({type(exc).__name__}: {exc}). "
                         "Check the connection and run this again. Nothing else was downloaded.") from exc


def verify(hub: Path | None = None, root: Path | None = None) -> list[str]:
    """What is wrong with what is already on this disk: files missing, large files that are not
    the ones we tested, code at another commit, a package that should not be there. Reads only;
    fetches nothing. Empty when all is well."""
    wrong = []
    for part in ENGINE.parts:
        folder = moves_api.part_folder(part, hub)
        if not folder.is_dir():
            wrong.append(f"the {part.label} ({part.gb:.2f} GB) is missing")
            continue
        for name, _, expected in part_files(part):
            path = folder / name
            if not path.exists():
                wrong.append(f"{part.label}: {name} is missing")
            elif expected and sha256_file(path) != expected:
                wrong.append(f"{part.label}: {name} is not the file we tested")
    engine = ENGINE if root is None else dataclasses.replace(ENGINE, environment=root)
    wrong += [f"{item} (expected commit {ENGINE.code_commit[:12]})" if "version" in item else f"{item} is missing"
              for item in moves_api.code_missing(engine)]
    have = installed_packages(site_packages(engine.environment))
    if not have:
        wrong.append("its own Python environment is missing")
    else:
        wrong += [f"{spec} is not installed at that version" for spec in packages_to_install(have)]
        wrong += [f"a GPL package is installed: {name}" for name in gpl_packages(have)]
        wrong += [f"a package it does not use is installed: {name}" for name in unwanted_packages(have)]
    return wrong


# ----------------------------------------------------------------------------- what it says

def announcement(hub: Path | None = None) -> str:
    """Exactly what is about to be fetched, before anything is. Says what is already here."""
    have_environment = ENGINE.python.exists() and not packages_to_install(
        installed_packages(site_packages(ENGINE.environment)))
    have_code = not moves_api.code_missing(ENGINE)
    to_fetch = sum(part_bytes(part) for part in ENGINE.parts if not here(part, hub))

    def note(there: bool) -> str:
        return "   (already here)" if there else ""

    lines = ["", "About to install:", "",
             f"  backend:  {moves_api.NAME}: {ENGINE.label} (a description to a move)",
             f"  route:    {ENGINE.route}, Apple Silicon only",
             f"  packages: {PACKAGES_SIZE} of Python packages -> vendor/moves/.venv/{note(have_environment)}",
             f"              PyTorch and {len(PACKAGES) - 1} more, each pinned to one version. No GPL package.",
             f"  code:     {CODE_SIZE} -> vendor/moves/kimodo/{note(have_code)}",
             f"              {ENGINE.code_repo} at commit {ENGINE.code_commit[:12]}, Apache-2.0.",
             "              Cloned, not installed: its foot-slide fixer does not build on Apple chips,",
             "              so it is left off. Animate plants the feet itself.",
             f"  weights:  {total_bytes() / 1e9:.1f} GB total -> Hugging Face cache"
             + ("" if to_fetch == total_bytes() else "   (all already here)" if not to_fetch
                else f"   ({to_fetch / 1e9:.1f} GB still to fetch)")]
    for part in ENGINE.parts:
        lines.append(f"              {part_bytes(part) / 1e9:>5.2f} GB  {part.label}: {part.does} "
                     f"{part.licence}.{note(here(part, hub))}")
        lines.append(f"                        {part.repo} at revision {part.revision[:12]}")
    gated = next(part for part in ENGINE.parts if part.gated)
    lines += ["",
              "  The text reader is gated: Meta has to give your Hugging Face account access first.",
              f"  Ask at https://huggingface.co/{gated.repo} and sign in here before you say yes.",
              "  This asks for the reader first. If access is missing it stops there, before anything",
              "  else is fetched, and says what to do.",
              "",
              f"  licence: {ENGINE.licence.license_name}", USE,
              f"  {ENGINE.licence.license_url}",
              f"  {gated.licence_url}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true",
                        help="Skip the confirmation. For the studio and for scripts.")
    parser.add_argument("--check", action="store_true",
                        help="Say whether it is installed, and download nothing.")
    parser.add_argument("--verify", action="store_true",
                        help="Check what is on this disk against what we tested. Downloads nothing.")
    args = parser.parse_args(argv)
    if args.verify:
        wrong = verify()
        print(f"{moves_api.NAME}: everything on this disk is what we tested." if not wrong
              else f"{moves_api.NAME}: " + "; ".join(wrong) + ".")
        return 1 if wrong else 0
    if args.check:
        absent = moves_api.missing(ENGINE)
        print(f"{moves_api.NAME} is installed." if not absent
              else f"{moves_api.NAME} is not installed. Missing: " + ", ".join(absent))
        return 1 if absent else 0
    if host.host_platform() != host.APPLE:
        print(f"The {moves_api.NAME.lower()} has only been run on an Apple Silicon Mac so far. Nothing downloaded.")
        return 1
    print(announcement())
    if not args.yes:
        # Non-interactive without --yes must not silently proceed, and must not hang
        # waiting on a stdin nobody is attached to.
        if not sys.stdin or not sys.stdin.isatty():
            print("Refusing to download without --yes when there is nobody to ask.")
            return 1
        if input("Continue? [y/N] ").strip().lower() not in {"y", "yes"}:
            print("Nothing downloaded.")
            return 1
    try:
        ask_hugging_face()          # the gated part first: a no costs seconds, not gigabytes
        install_environment()
        install_code()
        install_weights()
    except Refused as exc:
        print(gated_help(str(exc)))
        return 1
    print("\nDone. In the studio, open a rigged character, go to Animate and press Describe a move.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
