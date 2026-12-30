#!/usr/bin/env python3
"""Install Copy a video: Meta ActionMesh V2, which makes a 3D model copy the movement in a video.

Nothing happens until you say yes:

    python scripts/bootstrap_actionmesh.py            # says what it wants, then asks
    python scripts/bootstrap_actionmesh.py --yes      # for the studio and for agents
    python scripts/bootstrap_actionmesh.py --check    # exit 0 if installed, 1 if not
    python scripts/bootstrap_actionmesh.py --verify   # ...and every big file is the one we pinned

It needs three things, and skips whichever is already here:

1. Its own Python environment, `vendor/actionmesh/.venv`: MLX and what the port imports, each
   pinned to one version. Nothing with a GPL licence is in it, and that is checked. The port's
   own list also names `imageio-ffmpeg`, which ships a GPL ffmpeg: it is left out. The studio
   reads the video itself and hands the engine a folder of pictures.
2. The code, `vanch007/mlx-actionmesh-v2`: a pure-MLX port of Meta's ActionMesh V2 for Apple
   Silicon, cloned to `vendor/actionmesh/mlx-actionmesh-v2` at one commit. It is **never
   copied into this repository** and not installed as a package: the runner puts the clone on
   its path. The port labels itself MIT, but it is a port of Meta's code, whose licence covers
   derivative works, so we treat it as Meta's licence too.
3. The weights, 5.35 GB, in the Hugging Face cache at one pinned revision: the motion model
   (Meta's licence), the video reader DINOv2-large (Apache-2.0) and the TripoSG shape reader
   (MIT). Each large file is checked against its SHA-256. Not gated: no sign-in is needed.
   Only what animating a mesh loads is fetched; the repository's other 3 GB are not.

**The licence limits what it makes, not only running it.** Meta's FAIR Noncommercial Research
License: research and learning use only, never for money. You may not sell what it makes, or
use it in a game you make money from. Every file made with it is recorded research-only.

`AGENTS.md`: a download path must name the backend, name the route, state the size, and
require an affirmative answer. This prints all of that and stops, unless `--yes` is given
for non-interactive use. Defaulting to yes is not allowed, so it does not.

Apple Silicon only: the port runs on MLX. Meta's own code needs an NVIDIA card and is not
set up here.
"""

from __future__ import annotations

import argparse
import dataclasses
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer"), str(REPO / "scripts")]

import actionmesh_api
import bootstrap_moves as shared  # the checks every pinned environment shares
import moves_api

from image_to_3dlab import host
from image_to_3dlab.provenance import ACTIONMESH_OUTPUT_LIMIT, sha256_file

ENGINE = actionmesh_api.ACTIONMESH
NAME = actionmesh_api.NAME
PYTHON_VERSION = "3.11"
# The port's own list, less imageio-ffmpeg, and everything those pull in, each at the newest
# version PyPI listed on 2026-12-30 (read from its JSON, nothing downloaded), except Hugging Face's
# library and what it pulls in: those are the versions the move maker already runs on
# (bootstrap_moves.PACKAGES), not one published the same day. NOT YET INSTALLED ANYWHERE: the
# first real install is the test of this list, and `--verify` names anything uv added that is
# not pinned here.
PACKAGES = [
    "mlx==0.33.0", "mlx-metal==0.33.0", "numpy==2.4.6", "scipy==1.17.1", "pillow==13.0.0", "trimesh==5.2.6",
    "safetensors==0.8.0", "huggingface-hub==1.33.0", "hf-xet==1.8.2", "tqdm==4.70.1", "imageio==2.39.0",
    "scikit-image==0.26.0", "psutil==7.2.2", "fast-simplification==0.2.0", "networkx==3.6.1",
    "tifffile==2026.3.3", "lazy-loader==0.6", "packaging==26.4", "filelock==4.5.1", "fsspec==2026.9.0",
    "pyyaml==6.0.4", "typing-extensions==4.16.0", "httpx==0.29.0", "httpcore==1.0.9", "certifi==2026.11.20",
    "h11==0.16.0", "anyio==4.16.0", "idna==3.22", "click==8.5.1",
]
PACKAGES_SIZE = "about 0.4 GB"          # an estimate from the wheels' listed sizes: not measured yet
CODE_SIZE = "under 1 MB"                # measured: 464 KB as a full clone; this fetches one commit
# Never in this environment. imageio-ffmpeg ships a GPL ffmpeg binary. The others are what Meta's
# own code runs on (PyTorch and friends) or a background remover: the port needs none of them,
# and the studio clears backgrounds itself. The port is run from its clone, never installed.
LEFT_OUT = ("imageio-ffmpeg", "av", "torch", "torchvision", "transformers", "diffusers", "opencv-python",
            "opencv-python-headless", "rembg", "mlx-actionmesh-v2", "gsplat", "diso")

# Every file fetched, per part, with the bytes Hugging Face lists. A large file carries its
# SHA-256 and is checked; a small one is fixed by the revision itself.
FILES: dict[str, list[tuple[str, int, str | None]]] = {
    "motion": [
        ("LICENSE.txt", 11_471, None),
        ("config.json", 58, None),
        ("motion_diffusion_model/config.json", 194, None),
        ("motion_diffusion_model/model.safetensors", 3_243_446_826,
         "df5ceeb1f5288eb8bff8a6ff9a51f0331d5501e7c0de29bd1beab86a8966cc5d"),
        ("mesh/decoupler/config.json", 44, None),
        ("mesh/decoupler/model.safetensors", 1_008_889_024,
         "063d583862a00cf0cd89ad8db7f5d716b9d991f65dad7d86a2ffb3af29450035"),
    ],
    "video-reader": [
        ("dinov2-large/config.json", 549, None),
        ("dinov2-large/preprocessor_config.json", 436, None),
        ("dinov2-large/model.safetensors", 608_785_904,
         "4f2b6e9b17e43e584954b13eddb052abd9956c58174dee46b7f8a87c69f13659"),
    ],
    "shape-reader": [
        ("triposg/model_index.json", 525, None),
        ("triposg/vae/config.json", 335, None),
        ("triposg/vae/diffusion_pytorch_model.safetensors", 485_361_818,
         "95326ad4440756427c76715cc684235bf8fe66055ea08006e37d8e896726a4ee"),
    ],
}
# In the same repository and never fetched: nothing that animates a mesh reads them.
NOT_FETCHED = ("mesh/coupler/", "gaussians/")

USE = (
    f"  {actionmesh_api.USE_LIMIT}\n"
    "  That covers what it makes, not only running it. The licence, clause 1.b.i:\n"
    "  \"You will not use the Research Materials or any outputs or results of the Research\n"
    "  Materials in connection with any commercial uses or for any uses other than\n"
    "  Noncommercial Research Uses\".\n"
    "  So every model animated with it is recorded research-only, and so is anything made\n"
    "  from that file: saved as FBX or USDZ, put together with other models, added to a kit."
)
assert "any outputs or results of the Research Materials" in ACTIONMESH_OUTPUT_LIMIT   # the record quotes it too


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
    return actionmesh_api.is_installed(ENGINE)


# ----------------------------------------------------------------------------- the environment

def packages_to_install(have: dict[str, dict[str, str]]) -> list[str]:
    """The pinned packages that are not here at their pinned version. Empty: nothing to fetch."""
    return [spec for spec in PACKAGES
            if have.get(shared.canonical(spec.split("==")[0]), {}).get("version") != spec.split("==")[1]]


def unwanted_packages(have: dict[str, dict[str, str]]) -> list[str]:
    """Installed packages that must never be in this environment (`LEFT_OUT`)."""
    return sorted(name for name in have if name in LEFT_OUT)


def unpinned_packages(have: dict[str, dict[str, str]]) -> list[str]:
    """Installed packages this file does not pin: something a pinned one pulled in. Not a fault
    by itself, but the list above should name it, so `--verify` says so."""
    pinned = {shared.canonical(spec.split("==")[0]) for spec in PACKAGES}
    return sorted(f"{name}=={facts['version']}" for name, facts in have.items()
                  if name not in pinned and name not in {"pip", "setuptools", "wheel"})


def check_environment(root: Path | None = None) -> None:
    """Stop when something that must not be in the environment is in it."""
    have = shared.installed_packages(shared.site_packages(root or ENGINE.environment))
    if shared.gpl_packages(have):
        raise SystemExit(f"A GPL package is in the environment of {NAME}: " + ", ".join(shared.gpl_packages(have)))
    if unwanted_packages(have):
        raise SystemExit(f"A package {NAME} must not have is in its environment: "
                         + ", ".join(unwanted_packages(have)))


def install_environment(runner: Callable[..., object] = subprocess.check_call, root: Path | None = None) -> None:
    """The engine's own venv and every pinned package. The port itself is never installed into
    it. A venv that already holds every pin is left alone."""
    root = root or ENGINE.environment
    python = host.venv_python(root)
    wanted = packages_to_install(shared.installed_packages(shared.site_packages(root)))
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


def install_code(runner: Callable[..., object] = subprocess.check_call, root: Path | None = None,
                 repo: str | None = None) -> None:
    """The port's code at the pinned commit, as a clone under vendor/ (git-ignored: it never
    enters this repository). One commit, no history. A clone already there is left alone."""
    root = root or ENGINE.environment
    engine = dataclasses.replace(ENGINE, environment=root)
    if not actionmesh_api.code_missing(engine):
        print("  The code that runs it is already here.", flush=True)
        return
    clone = engine.code
    if not (clone / ".git").exists():
        clone.mkdir(parents=True, exist_ok=True)
        runner(["git", "-C", str(clone), "init", "--quiet"])
        runner(["git", "-C", str(clone), "remote", "add", "origin", repo or ENGINE.code_repo])
    runner(["git", "-C", str(clone), "fetch", "--quiet", "--depth", "1", "origin", ENGINE.code_commit])
    runner(["git", "-C", str(clone), "checkout", "--quiet", "--detach", ENGINE.code_commit])


# ----------------------------------------------------------------------------- the weights

def fetch_weights(download: Callable[..., str], hub: Path | None = None) -> None:
    """Each file at the pinned revision; the large ones checked against their SHA-256. A file
    already on this disk is not asked for again, but is still checked. Only the files named in
    `FILES` are ever asked for: never the whole repository."""
    for part in ENGINE.parts:
        folder = moves_api.part_folder(part, hub)
        for name, size, expected in part_files(part):
            path = folder / name
            if path.exists():
                if expected:
                    print(f"\nAlready here: {name} ({size / 1e9:.2f} GB), the {part.label}. Checking it...", flush=True)
            else:
                if expected:
                    print(f"\nFetching {name} ({size / 1e9:.2f} GB), the {part.label}, from {part.repo}...",
                          flush=True)
                path = Path(download(repo_id=part.repo, filename=name, revision=part.revision))
            if expected:
                shared.check_file(name, path, expected)


def install_weights() -> None:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise SystemExit("huggingface_hub is not installed. uv sync") from exc
    fetch_weights(hf_hub_download)


def verify(hub: Path | None = None, root: Path | None = None) -> list[str]:
    """What is wrong with what is already on this disk: files missing, large files that are not
    the ones we pinned, code at another commit, a package that should not be there or that is
    not pinned. Reads only; fetches nothing. Empty when all is well."""
    wrong = []
    for part in ENGINE.parts:
        folder = moves_api.part_folder(part, hub)
        for name, _, expected in part_files(part):
            path = folder / name
            if not path.exists():
                wrong.append(f"{part.label}: {name} is missing")
            elif expected and sha256_file(path) != expected:
                wrong.append(f"{part.label}: {name} is not the file we pinned")
    engine = ENGINE if root is None else dataclasses.replace(ENGINE, environment=root)
    wrong += [f"{item} (expected commit {ENGINE.code_commit[:12]})" if "version" in item else f"{item} is missing"
              for item in actionmesh_api.code_missing(engine)]
    have = shared.installed_packages(shared.site_packages(engine.environment))
    if not have:
        wrong.append("its own Python environment is missing")
    else:
        wrong += [f"{spec} is not installed at that version" for spec in packages_to_install(have)]
        wrong += [f"a GPL package is installed: {name}" for name in shared.gpl_packages(have)]
        wrong += [f"a package it must not have is installed: {name}" for name in unwanted_packages(have)]
        wrong += [f"{name} is installed and not pinned in this file" for name in unpinned_packages(have)]
    return wrong


# ----------------------------------------------------------------------------- what it says

def announcement(hub: Path | None = None) -> str:
    """Exactly what is about to be fetched, before anything is. Says what is already here."""
    have_environment = ENGINE.python.exists() and not packages_to_install(
        shared.installed_packages(shared.site_packages(ENGINE.environment)))
    have_code = not actionmesh_api.code_missing(ENGINE)
    to_fetch = sum(part_bytes(part) for part in ENGINE.parts if not here(part, hub))

    def note(there: bool) -> str:
        return "   (already here)" if there else ""

    lines = ["", "About to install:", "",
             f"  backend:  {NAME}: {ENGINE.label} (a video and a 3D model to that model moving)",
             f"  route:    {ENGINE.route}, Apple Silicon only",
             f"  packages: {PACKAGES_SIZE} of Python packages -> vendor/actionmesh/.venv/{note(have_environment)}",
             f"              MLX and {len(PACKAGES) - 1} more, each pinned to one version. No GPL package:",
             "              imageio-ffmpeg (a GPL ffmpeg) is left out. The studio reads the video itself.",
             f"  code:     {CODE_SIZE} -> vendor/actionmesh/mlx-actionmesh-v2/{note(have_code)}",
             f"              {ENGINE.code_repo} at commit {ENGINE.code_commit[:12]}.",
             "              A port of Meta's code: cloned here, never copied into AssetFurnace, and",
             "              treated as under Meta's licence, whatever label the port carries.",
             f"  weights:  {total_bytes() / 1e9:.2f} GB total -> Hugging Face cache"
             + ("" if to_fetch == total_bytes() else "   (all already here)" if not to_fetch
                else f"   ({to_fetch / 1e9:.2f} GB still to fetch)")]
    for part in ENGINE.parts:
        lines.append(f"              {part_bytes(part) / 1e9:>5.2f} GB  {part.label}: {part.does} "
                     f"{part.licence}.{note(here(part, hub))}")
    lines += [f"              all from {ENGINE.repo} at revision {ENGINE.revision[:12]}. Not gated.",
              "",
              f"  licence: {ENGINE.licence.license_name}", USE,
              f"  {ENGINE.licence.license_url}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true",
                        help="Skip the confirmation. For the studio and for scripts.")
    parser.add_argument("--check", action="store_true",
                        help="Say whether it is installed, and download nothing.")
    parser.add_argument("--verify", action="store_true",
                        help="Check what is on this disk against what we pinned. Downloads nothing.")
    args = parser.parse_args(argv)
    if args.verify:
        wrong = verify()
        print(f"{NAME}: everything on this disk is what we pinned." if not wrong
              else f"{NAME}: " + "; ".join(wrong) + ".")
        return 1 if wrong else 0
    if args.check:
        absent = actionmesh_api.missing(ENGINE)
        print(f"{NAME} is installed." if not absent
              else f"{NAME} is not installed. Missing: " + ", ".join(absent))
        return 1 if absent else 0
    if host.host_platform() != host.APPLE:
        print(f"{actionmesh_api.APPLE_ONLY} Nothing downloaded.")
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
    install_environment()
    install_code()
    install_weights()
    print(f"\nDone. In the studio, open a finished model and press {NAME}.\n{actionmesh_api.USE_LIMIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
