"""Take this machine's folders out of the licence records already in an output folder.

A record travels with its file, and records written before 2026-12-12 hold full paths:
the folder the file sat in, and the user's name in it. New records name a file from the
output folder instead (`provenance.portable_path`). This rewrites the old ones the same
way, with the same rule, and changes nothing else: licences, checksums, prompts and
settings stay as they are, and each file keeps its own layout.

    python scripts/clean_record_paths.py                  # dry run on output/: counts and examples
    python scripts/clean_record_paths.py --apply          # save a backup, then rewrite
    python scripts/clean_record_paths.py --output DIR     # another output folder

It is a dry run unless you say `--apply`. Before the first write, every record about to
change goes into one zip, whose path is printed; unzip it over the folder to undo. Run
it twice and the second run finds nothing to do.

What counts as a record: `*.provenance.json`, `*.retopo-repaint.json`, any other `.json`
that carries a licence, and a run's own `<name>.json` beside its model. The studio's own
notes (files whose name starts with a dot) and its working files are not records and are
left alone; working files that hold a full path are counted, so you know. A record that cannot be
read, or whose checksum another record holds, is left alone and named.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from image_to_3dlab.provenance import (  # noqa: E402, RUF100
    NOT_FILE_NAMES,
    OUTPUT_ROOT,
    is_full_path,
    portable_record,
)

# What tells an output folder from any other: the studio's own notes at its top, or the
# folders runs are sorted into.
STUDIO_NOTES = (".activity.jsonl", ".assets-index.json", ".assets-meta.json", ".graphs.json", ".kits.json", ".usage.json", ".setup")
RUN_FOLDERS = ("commercial", "conditional", "images", "finish", "animate", "sounds", "moves", "exports", "tools", "props")
PROJECT_MARKS = (".git", "pyproject.toml")           # a project folder holds an output folder; it is not one
# A run's own `<name>.json` is a record when one of these sits beside it under the same name.
MADE_FILES = (".glb", ".gltf", ".fbx", ".obj", ".usdz", ".png", ".jpg", ".jpeg", ".webp", ".wav")
CHECKSUM = re.compile(rb'"([0-9a-f]{64})"')
BACKUP_NAME = ".record-paths-backup-{stamp}.zip"


@dataclass
class Change:
    path: Path
    before: bytes
    after: bytes
    names: list[tuple[str, str]]          # (full path, what it becomes)


@dataclass
class Plan:
    root: Path
    read: int = 0
    changes: list[Change] = field(default_factory=list)
    left_alone: list[tuple[Path, str]] = field(default_factory=list)      # (record, why)
    not_records: Counter = field(default_factory=Counter)                 # file name -> how many hold a full path

    @property
    def names(self) -> list[tuple[str, str]]:
        return [pair for change in self.changes for pair in change.names]

    def folders(self) -> Counter:
        """The folders the full paths start with, and how many file names each is in."""
        return Counter(_folder_of(full, named) for full, named in self.names)


def is_output_folder(folder: Path) -> bool:
    """An AssetFurnace output folder: the studio's notes or run folders are at its top, and
    it is not a project folder (the repo holds `output/`; it is not `output/`)."""
    if not folder.is_dir() or any((folder / mark).exists() for mark in PROJECT_MARKS):
        return False
    return any((folder / note).exists() for note in STUDIO_NOTES) or any((folder / name).is_dir() for name in RUN_FOLDERS)


def _json_files(root: Path) -> list[Path]:
    """Every `.json` under `root` that is not the studio's own note (a name starting with a
    dot), and not a link to a file elsewhere."""
    found = []
    for folder, folders, files in os.walk(root):
        folders.sort()
        found += [Path(folder) / name for name in sorted(files) if name.endswith(".json") and not name.startswith(".")]
    return [path for path in found if not path.is_symlink()]


def _read(path: Path) -> Any:
    """The file's bytes and what they hold; the second is ValueError when it is not JSON."""
    data = path.read_bytes()
    try:
        return data, json.loads(data.decode("utf-8"))
    except ValueError as error:
        return data, error


def is_record(path: Path, record: Any) -> bool:
    if path.name.endswith((".provenance.json", ".retopo-repaint.json")):
        return True
    if isinstance(record, dict) and any(key in record for key in ("license", "licence")):
        return True
    return any(path.with_suffix(ending).is_file() for ending in MADE_FILES)


def find_records(root: Path) -> list[Path]:
    return [path for path in _json_files(root) if is_record(path, _read(path)[1])]


def _full_paths(record: Any, key: str | None = None) -> list[str]:
    """Every full path in a record, as `portable_record` would find them."""
    if key in NOT_FILE_NAMES:
        return []
    if isinstance(record, dict):
        return [found for name, value in record.items() for found in _full_paths(value, name)]
    if isinstance(record, list):
        return [found for value in record for found in _full_paths(value, key)]
    return [record] if is_full_path(record) else []


def _folder_of(full: str, named: str) -> str:
    """The folder a full path gave away: what is left when the name it keeps is cut off."""
    plain = full.replace("\\", "/").rstrip("/")
    return plain[:-len(named)].rstrip("/") if plain.endswith("/" + named) else plain


def _swap(data: bytes, names: list[tuple[str, str]]) -> bytes:
    """`data` with each full path's text swapped for its new name, and not a byte else moved:
    key order, indents and line ends stay the writer's own."""
    text = data.decode("utf-8")
    for full, named in dict(names).items():
        for ascii_only in (True, False):
            text = text.replace(json.dumps(full, ensure_ascii=ascii_only), json.dumps(named, ensure_ascii=ascii_only))
    return text.encode("utf-8")


def plan(root: Path) -> Plan:
    """Read every record under `root` and work out what would change. Writes nothing."""
    made = Plan(root)
    held = set()             # every checksum any JSON file here holds, the studio's notes included
    for folder, _folders, files in os.walk(root):
        for name in files:
            if name.endswith((".json", ".jsonl")):
                try:
                    held.update(match.decode() for match in CHECKSUM.findall((Path(folder) / name).read_bytes()))
                except OSError:
                    pass
    for path in _json_files(root):
        data, record = _read(path)
        if not is_record(path, record):
            if not isinstance(record, ValueError) and _full_paths(record):
                made.not_records[path.name] += 1
            continue
        if isinstance(record, ValueError) or not isinstance(record, dict):
            made.left_alone.append((path, "could not be read as a record"))
            continue
        made.read += 1
        clean = portable_record(record, root, find_moved=True)
        if clean == record:
            continue
        names = list(zip(_full_paths(record), _full_paths_after(record, clean), strict=True))
        after = _swap(data, names)
        if hashlib.sha256(data).hexdigest() in held:
            made.left_alone.append((path, "another record holds this file's checksum, which a rewrite would break"))
        elif _loads(after) != clean:
            made.left_alone.append((path, "a file name in it could not be swapped without touching something else"))
        else:
            made.changes.append(Change(path, data, after, names))
    return made


def _full_paths_after(record: Any, clean: Any, key: str | None = None) -> list[str]:
    """What each full path in `record` became in `clean`, in the order `_full_paths` lists them."""
    if key in NOT_FILE_NAMES:
        return []
    if isinstance(record, dict):
        return [found for name, value in record.items() for found in _full_paths_after(value, clean[name], name)]
    if isinstance(record, list):
        return [found for value, new in zip(record, clean, strict=True) for found in _full_paths_after(value, new, key)]
    return [clean] if is_full_path(record) else []


def _loads(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError:
        return None


def save_backup(made: Plan, target: Path) -> Path:
    """Every record about to change, as it is now, in one zip named from the output folder."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for change in made.changes:
            archive.writestr(change.path.relative_to(made.root).as_posix(), change.before)
    return target


def apply(made: Plan) -> None:
    """Rewrite each record in place: beside it first, then swapped in, its dates kept."""
    for change in made.changes:
        stat = change.path.stat()
        partial = change.path.with_name(f".{change.path.name}.cleaning")
        try:
            partial.write_bytes(change.after)
            os.chmod(partial, stat.st_mode)
            os.utime(partial, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            partial.replace(change.path)
        finally:
            partial.unlink(missing_ok=True)


def report(made: Plan, *, applied: bool, backup: Path | None, examples: int) -> str:
    def shown(path: Path) -> str:
        return path.relative_to(made.root).as_posix()

    lines = [f"Read {made.read} records in {made.root}."]
    count = f"{len(made.changes)} {'changed' if applied else 'would change'} ({len(made.names)} file names"
    if not made.changes:
        lines.append("Nothing to change: no record here holds a full path.")
    else:
        folders = made.folders()
        lines.append(f"{count}, in {len(folders)} different folder{'' if len(folders) == 1 else 's'}).")
        lines += [f"  {folder}  ({number} name{'' if number == 1 else 's'})" for folder, number in folders.most_common(examples)]
        if len(folders) > examples:
            lines.append(f"  and {len(folders) - examples} more")
        lines.append("For example:")
        for change in made.changes[:examples]:
            full, named = change.names[0]
            lines += [f"  {shown(change.path)}", f"    {full}", f"    -> {named}"]
    for path, why in made.left_alone:
        lines.append(f"Left alone: {shown(path)}: {why}.")
    if made.not_records:
        listed = ", ".join(f"{name} ({number})" for name, number in sorted(made.not_records.items()))
        lines.append(f"Not records, so left alone, though they hold a full path: {listed}.")
    if backup is not None:
        lines.append(f"The records as they were: {backup}")
        lines.append(f"To undo: unzip -o '{backup}' -d '{made.root}'")
    elif made.changes and not applied:
        lines.append("Nothing was written. Run again with --apply to rewrite them; a backup is saved first.")
    return "\n".join(lines)


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    made.add_argument("--output", type=Path, default=OUTPUT_ROOT, metavar="DIR",
                      help="the output folder to clean (default: this repo's output/)")
    made.add_argument("--apply", action="store_true", help="rewrite the records (without this, nothing is written)")
    made.add_argument("--examples", type=int, default=3, metavar="N", help="how many examples to print (default 3)")
    return made


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    root = args.output.absolute()
    if not is_output_folder(root):
        print(f"{root} is not an AssetFurnace output folder, so nothing was read or changed.\n"
              "Point --output at the folder the studio writes to (the one holding images/, finish/ and its "
              ".activity.jsonl).", file=sys.stderr)
        return 2
    made = plan(root)
    backup = None
    if args.apply and made.changes:
        backup = save_backup(made, root / BACKUP_NAME.format(stamp=time.strftime("%Y%m%d-%H%M%S")))   # before any write
        apply(made)
    print(report(made, applied=args.apply, backup=backup, examples=max(0, args.examples)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
