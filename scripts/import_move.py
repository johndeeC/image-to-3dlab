#!/usr/bin/env python3
"""Bring a Kimodo SOMA clip into your moves, with the licence you state, so Animate can play it.

    python scripts/import_move.py spin.npz --name "Victory spin" --licence mine
    python scripts/import_move.py wave.npz --licence cc-by --from https://example.org/clips/7 --repeats
    python scripts/import_move.py --list

The clip is a `.npz` as Kimodo wrote it, or one already packed by `pack_kimodo_clip.py`. It is
checked (77 joints, real numbers, 30 frames a second, up to 60 seconds), packed and saved as

    output/moves/<name>__<stamp>/move.npz
    output/moves/<name>__<stamp>/move.provenance.json

and then shows under "Your moves" in the studio's Animate step. No model runs and nothing is
downloaded. The work is `image_to_3dlab.moves.import_move`, the same code the studio uses.

**The licence is yours to state.** `--licence` is one of `not-checked`, `mine`, `cc0`, `cc-by`;
`--from` is the page the clip came from. Leave `--licence` out and the move is recorded as not
checked, and so is every character it is played on. A Creative Commons clip with no `--from`
is not checked either: nobody could check it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from image_to_3dlab import moves

LIBRARY = REPO / "output" / "moves"
TOOL = "scripts/import_move.py"


def line(move: dict) -> str:
    """One move as a line of the list."""
    checked = "" if move["checked"] else "  (licence not checked)"
    return f"{move['id']}  {move['label']}  {move['seconds']:g} s  {move['licence']}{checked}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("clip", type=Path, nargs="?", help="the Kimodo .npz to bring in")
    parser.add_argument("--name", help="what to call the move (default: the file's name)")
    parser.add_argument("--licence", choices=[item["id"] for item in moves.LICENCES],
                        help="what you say the clip's licence is (default: not-checked)")
    parser.add_argument("--from", dest="link", help="the web page the clip came from")
    parser.add_argument("--description", default="", help="a line about what the move is")
    parser.add_argument("--repeats", action="store_true",
                        help="a cycle such as a walk: Animate trims it to one clean loop")
    parser.add_argument("--in-place", action="store_true",
                        help="plays on the spot unless Animate is told otherwise")
    parser.add_argument("--library", type=Path, default=LIBRARY, help="the moves folder (default: output/moves)")
    parser.add_argument("--list", action="store_true", help="list your moves and stop")
    args = parser.parse_args(argv)
    if args.list:
        for move in moves.list_moves(args.library):
            print(line(move))
        return 0
    if args.clip is None:
        parser.error("give the clip to bring in, or --list")
    try:
        data = args.clip.read_bytes()
    except OSError as exc:
        print(f"could not read {args.clip}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    try:
        made = moves.import_move(args.library, args.clip.name, data, name=args.name, licence=args.licence,
                                 link=args.link, description=args.description, loop=args.repeats,
                                 in_place=args.in_place, tool=TOOL)
    except ValueError as exc:
        print(f"not imported: {exc}", file=sys.stderr)
        return 1
    print(f"{args.library / made['id']}: {made['label']}, {made['seconds']:g} s, licence: {made['licence']}")
    if not made["checked"]:
        print("The licence is not checked, so characters given this move are marked not checked too. "
              "State it with --licence (and --from for a Creative Commons clip).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
