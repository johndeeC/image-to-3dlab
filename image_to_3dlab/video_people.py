"""When a video shows more than one person: find them, let one be picked, follow that one.

"Copy a video" (`viewer/actionmesh_api.py`) copies one subject. The studio's background remover
keeps everybody in the picture as one shape, so with two people the engine would copy one and
leave the other standing frozen. This module is what stops that:

1. `find_people` asks macOS' own Vision framework who is in each picture. It is run through
   `osascript` (`video_people.js`, beside this file), so there is no package to install and
   nothing to download, and nothing leaves the Mac. Where it cannot run (not a Mac, an older
   macOS, any failure) it answers None, and Copy a video carries on as it did before.
2. `people_in` keeps the people big enough to matter and numbers them **left to right, from 1**.
   `describe` says where each one is and makes a small picture of each, for the form.
3. `follow` follows the picked person through every frame. Vision's own numbering changes from
   frame to frame, and where two people touch it often hands back one merged shape, so this
   goes by where each person was a moment ago and by the colours each one wears, learnt from
   the frames where they stand apart. A merged shape is split again (`split`, OpenCV GrabCut,
   seeded from the frames before and after). A person lost, or merged for longer than
   `SPELL` seconds, is refused in words (`VideoProblem`) with the time it happens.
4. `cut_person` joins the two: the remover's clean edge, kept only where it is that person.

Only the person is kept. **A thing held in the hand (a sword, a ball) is cut away**, in every
frame alike, apart from a stub a few pixels long where it meets the hand.

Every function below `run_finder` is plain arithmetic on pictures and is tested without a Mac.
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_to_3dlab.video_frames import VideoProblem, into_the_part

SCRIPT = Path(__file__).with_name("video_people.js")
FINDER = "Apple Vision (VNGeneratePersonInstanceMaskRequest), on this Mac"
MOST = 4                      # Vision finds at most this many people in a picture
MIN_SHARE = 0.003             # a person covers at least this much of the picture...
MIN_OF_LARGEST = 0.10         # ...and this much of what the biggest person covers: far-off people are left out
SPELL = 0.5                   # seconds the person may be lost, or stuck to someone else, before it is refused
STAYS = 0.25                  # seconds somebody new must be there to count as having walked in
REACH = 0.008                 # how far past the person's shape the remover's edge may run, as a share of the longer side
THUMB = 112                   # the longer side of a person's small picture, in pixels
TOUCHING = 0.35               # a shape that covers this much of two people at once is both of them, merged
MOSTLY = 0.5                  # a second shape is the person's too when this much of it lies where they just were
WORN = 0.002                  # a colour the person wears: this share of them is that colour, or more
STICK = 0.02                  # thinner than this (half its width, against the person's size)...
LONG = 0.12                   # ...and longer than this is a stick or a blade, not a part of the person
THICK = 0.03                  # a missed limb is at least this thick (half its width), against the person's size
BINS = 16                     # colour is counted in 16 steps a channel
WHERE = {1: ("in the middle",), 2: ("on the left", "on the right"),
         3: ("on the left", "in the middle", "on the right"),
         4: ("far left", "left of the middle", "right of the middle", "far right")}

Finder = Callable[[list[Path], Path], Any]


# ----------------------------------------------------------------------------- asking the Mac

def available() -> bool:
    """Whether this machine has the people finder at all: a Mac with `osascript`. Setting
    `I3D_NO_PEOPLE_FINDER` turns it off (the test suite does)."""
    if os.environ.get("I3D_NO_PEOPLE_FINDER"):
        return False
    return sys.platform == "darwin" and shutil.which("osascript") is not None and SCRIPT.is_file()


def run_finder(pictures: list[Path], folder: Path) -> Any:
    """Run Vision over `pictures`, writing one grey mask per person into `folder`. Returns what
    the script printed: [{file, masks: [path, ...]}, ...]. The only code here that needs a Mac."""
    done = subprocess.run(["osascript", "-l", "JavaScript", str(SCRIPT), str(folder), *map(str, pictures)],
                          capture_output=True, text=True, timeout=60 + 2 * len(pictures), check=True)
    return json.loads(done.stdout)


def find_people(frames: list[Any], run: Finder | None = None) -> list[list[Any]] | None:
    """Who is in each picture: for every frame, one mask per person (numbers 0 to 1, the
    picture's own size), in no order that means anything. None when the finder is not there or
    fails in any way: the caller then works as if nobody had looked."""
    import numpy as np
    from PIL import Image

    if run is None:
        if not available():
            return None
        run = run_finder
    if not frames:
        return []
    try:
        with tempfile.TemporaryDirectory(prefix="people-") as folder:
            root = Path(folder)
            (root / "masks").mkdir()
            pictures = []
            for number, frame in enumerate(frames):
                pictures.append(root / f"{number:04d}.png")
                frame.convert("RGB").save(pictures[-1], "PNG", compress_level=1)
            told = run(pictures, root / "masks")
            if not isinstance(told, list) or len(told) != len(frames):
                return None
            found = []
            for frame, one in zip(frames, told):
                if not isinstance(one, dict) or "masks" not in one:
                    return None
                masks = []
                for path in one["masks"][:MOST]:
                    mask = Image.open(path).convert("L")
                    if mask.size != frame.size:
                        mask = mask.resize(frame.size, Image.BILINEAR)
                    masks.append(np.asarray(mask, dtype=np.float32) / 255.0)
                found.append(masks)
            return found
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


# ----------------------------------------------------------------------------- who is there

def shapes_of(masks: list[Any]) -> list[Any]:
    """Each mask as a yes-or-no shape. A pixel two masks both claim goes to the stronger claim,
    so no two shapes share a pixel."""
    import numpy as np

    if not masks:
        return []
    values = np.stack([np.asarray(mask, dtype=np.float32) for mask in masks])
    strongest = values.argmax(axis=0)
    return [(values[number] > 0.5) & (strongest == number) for number in range(len(masks))]


def settle(shapes: list[Any], near: int = 6, speck: int = 40) -> list[Any]:
    """Each shape with its stray pieces dealt with. The finder now and then gives one person's
    leg to somebody else, or leaves crumbs on a sword. A piece beside its owner's main piece
    stays; a piece beside somebody else's main piece and not its owner's goes to them; a piece
    beside nobody stays only when it is big (a person cut in two by something in front); specks go."""
    import cv2
    import numpy as np

    mains, strays = [], []
    for owner, shape in enumerate(shapes):
        count, labels, stats, _ = cv2.connectedComponentsWithStats(shape.astype(np.uint8), connectivity=8)
        if count < 2:
            mains.append(np.zeros(shape.shape, bool))
            continue
        biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        mains.append(labels == biggest)
        strays += [(owner, labels == label, int(stats[label, cv2.CC_STAT_AREA]))
                   for label in range(1, count) if label != biggest and stats[label, cv2.CC_STAT_AREA] >= speck]
    if not strays:
        return mains
    around = [_grown(main, near) for main in mains]
    settled = [main.copy() for main in mains]
    for owner, piece, size in strays:
        beside = [number for number in range(len(mains)) if (around[number] & piece).any()]
        if owner in beside or (not beside and size >= 0.15 * mains[owner].sum()):
            settled[owner] |= piece
        elif beside:
            settled[beside[0]] |= piece
    return settled


def people_in(masks: list[Any]) -> list[Any]:
    """The people in one picture worth following, as yes-or-no shapes, **left to right**. Specks
    and small far-off people are left out: each must cover `MIN_SHARE` of the picture and
    `MIN_OF_LARGEST` of what the biggest one covers."""
    import numpy as np

    shapes = settle(shapes_of(masks))
    sizes = [int(shape.sum()) for shape in shapes]
    if not sizes or max(sizes) == 0:
        return []
    floor = max(MIN_SHARE * shapes[0].size, MIN_OF_LARGEST * max(sizes))
    kept = [shape for shape, size in zip(shapes, sizes) if size >= floor]
    return sorted(kept, key=lambda shape: float(np.nonzero(shape.any(axis=0))[0].mean()))


def joined_at(found: list[list[Any]], fps: float) -> int | None:
    """The first frame where somebody new walks in on a person who started alone, or None when
    nobody does. They must stay `STAYS` seconds: for a frame or two the finder now and then takes
    one person for two. None too when the first frame shows nobody, or already more than one."""
    if not found or len(people_in(found[0])) != 1:
        return None
    need, run = max(2, round(STAYS * float(fps))), 0
    for number, masks in enumerate(found):
        run = run + 1 if len(people_in(masks)) > 1 else 0
        if run == need:
            return number - need + 1
    return None


def box_of(shape: Any) -> tuple[int, int, int, int]:
    """The smallest box around a shape, in pixels: (left, top, right, bottom), the far edges not included."""
    import numpy as np

    columns, rows = np.nonzero(shape.any(axis=0))[0], np.nonzero(shape.any(axis=1))[0]
    return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


def small_picture(frame: Any, shape: Any, longest: int = THUMB) -> str:
    """One person, small, as a picture a page can show (a `data:` address). The rest of the
    frame is faded, so it is plain who is meant."""
    import numpy as np
    from PIL import Image

    height, width = shape.shape
    left, top, right, bottom = box_of(shape)
    pad = max(4, int(0.08 * max(right - left, bottom - top)))
    left, top, right, bottom = max(0, left - pad), max(0, top - pad), min(width, right + pad), min(height, bottom + pad)
    pixels = np.asarray(frame.convert("RGB"), dtype=np.float32)[top:bottom, left:right]
    theirs = shape[top:bottom, left:right, None]
    faded = np.where(theirs, pixels, 0.3 * pixels + 0.7 * 128.0).astype(np.uint8)
    picture = Image.fromarray(faded)
    scale = longest / max(picture.size)
    if scale < 1.0:
        picture = picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))), Image.LANCZOS)
    held = io.BytesIO()
    picture.save(held, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(held.getvalue()).decode("ascii")


def describe(frame: Any, people: list[Any]) -> list[dict[str, Any]]:
    """What the form and an agent are told about each person: {number (from 1, left to right),
    where ("on the left"), box (left, top, right, bottom as shares of the picture), picture}."""
    words = WHERE.get(len(people), ())
    told = []
    for number, shape in enumerate(people, start=1):
        height, width = shape.shape
        left, top, right, bottom = box_of(shape)
        told.append({"number": number, "where": words[number - 1] if words else f"number {number} from the left",
                     "box": [round(left / width, 4), round(top / height, 4), round(right / width, 4), round(bottom / height, 4)],
                     "picture": small_picture(frame, shape)})
    return told


def who_words(people: list[dict[str, Any]]) -> str:
    """Who is in the picture, as a sentence: "There are 2 people in the picture: 1 on the left,
    2 on the right." """
    listed = ", ".join(f"{one['number']} {one['where']}" for one in people)
    return f"There are {len(people)} people in the picture: {listed}."


def pick(people: list[Any] | list[dict[str, Any]], person: int | None) -> int | None:
    """Check a pick against who was found. Returns the number to follow, or None when there is
    nothing to choose (nobody picked, and one person or none in the picture). Refuses in words
    (`VideoProblem`) when a pick is needed, or names nobody."""
    count = len(people)
    if person is None:
        if count < 2:
            return None
        said = who_words(people) if isinstance(people[0], dict) else f"There are {count} people in the picture."
        raise VideoProblem(f"{said} Pick which one to copy: it can only follow one.")
    if count == 0:
        raise VideoProblem("No person was found in the first frame of that part, so there is nobody to pick. "
                           "Leave the pick out to copy the whole subject.")
    if not 1 <= person <= count:
        raise VideoProblem(f"Person {person} was picked, but the first frame of that part shows "
                           f"{count} {'person' if count == 1 else 'people'}. Pick 1"
                           + ({1: "", 2: " or 2"}.get(count, f" to {count}")) + ", counting from the left.")
    return person


def no_finder_words() -> str:
    return ("Picking one person needs the Mac's own people finder (macOS 14 or newer), and it did not answer here. "
            "Leave the pick out to copy everything in the picture.")


# ----------------------------------------------------------------------------- colours

class Colours:
    """The colours one person wears and the colours everyone else wears, counted from the
    frames where they stand apart. `lean` then says, for every pixel of a picture, whose colour
    it is: above 0 the person's, below 0 somebody else's."""

    def __init__(self) -> None:
        import numpy as np

        self.mine = np.zeros(BINS ** 3, dtype=np.float64)
        self.theirs = np.zeros(BINS ** 3, dtype=np.float64)
        self.trust = 0.0          # 0: both wear the same; 1: their colours never mix

    @staticmethod
    def keys(pixels: Any) -> Any:
        import numpy as np

        small = (np.asarray(pixels, dtype=np.uint8) // (256 // BINS)).astype(np.int32)
        return small[..., 0] * BINS * BINS + small[..., 1] * BINS + small[..., 2]

    def learn(self, keys: Any, mine: Any, theirs: Any) -> None:
        import numpy as np

        for counts, shape in ((self.mine, mine), (self.theirs, theirs)):
            seen = keys[shape]
            if seen.size:
                counts *= 0.9
                counts += np.bincount(seen, minlength=BINS ** 3) / seen.size
        if self.mine.sum() and self.theirs.sum():
            a, b = self.mine / self.mine.sum(), self.theirs / self.theirs.sum()
            self.trust = float(1.0 - np.minimum(a, b).sum())

    def worn(self, keys: Any) -> Any:
        """True where a pixel is a colour the person wears a fair amount of."""
        import numpy as np

        if not self.mine.sum():
            return np.zeros(keys.shape, dtype=bool)
        return (self.mine / self.mine.sum() >= WORN)[keys]

    def lean(self, keys: Any) -> Any:
        import numpy as np

        if not (self.mine.sum() and self.theirs.sum()):
            return np.zeros(keys.shape, dtype=np.float32)
        a, b = self.mine / self.mine.sum(), self.theirs / self.theirs.sum()
        table = np.log((a + 1e-4) / (b + 1e-4)).astype(np.float32)
        return table[keys]


# ----------------------------------------------------------------------------- following one

def _area(shape: Any) -> int:
    return int(shape.sum())


def _core(shape: Any, by: int) -> Any:
    import cv2
    import numpy as np

    return cv2.erode(shape.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(1, by)) > 0


def _grown(shape: Any, by: int) -> Any:
    import cv2
    import numpy as np

    return cv2.dilate(shape.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(1, by)) > 0


def main_piece(shape: Any, near: int = 12, speck: int = 40) -> Any:
    """A shape without its strays: the biggest piece, any piece close to it that is big enough
    to be a hand or a foot, and any piece big enough to be half of someone cut in two."""
    import cv2
    import numpy as np

    count, labels, stats, _ = cv2.connectedComponentsWithStats(shape.astype(np.uint8), connectivity=8)
    if count <= 2:
        return shape.copy()
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    around = _grown(labels == biggest, near)
    keep = labels == biggest
    for label in range(1, count):
        size = stats[label, cv2.CC_STAT_AREA]
        if label != biggest and (size >= 0.15 * stats[biggest, cv2.CC_STAT_AREA]
                                 or (size >= speck and (around & (labels == label)).any())):
            keep |= labels == label
    return keep


def split(pixels: Any, both: Any, mine: list[Any], theirs: list[Any], lean: Any = None, trust: float = 0.0) -> Any:
    """The picked person's share of `both`, a shape that holds them and somebody else stuck
    together. `mine` and `theirs` are where each was in the good frames nearest in time (one or
    two of each): what both frames agree on is taken as sure, the rest is settled by colour and
    by edges in the picture (GrabCut) when the two wear different colours, and by which of them
    was nearer when they wear the same. `lean` and `trust` are what `Colours` learnt."""
    import cv2
    import numpy as np

    height, width = both.shape
    by = max(2, round(0.006 * max(height, width)))
    was_mine, was_theirs = np.logical_or.reduce(mine), np.logical_or.reduce(theirs)
    sure_mine, sure_theirs = _core(np.logical_and.reduce(mine), by), _core(np.logical_and.reduce(theirs), by)
    # nearer to where the person was than to where the others were: probably the person
    to_mine = cv2.distanceTransform((~was_mine).astype(np.uint8), cv2.DIST_L2, 3)
    to_theirs = cv2.distanceTransform((~was_theirs).astype(np.uint8), cv2.DIST_L2, 3)
    likely = to_mine <= to_theirs
    if lean is not None and trust > 0.3:
        strong = 2.0 / max(trust, 0.3)              # the less their colours differ, the more it takes
        likely = np.where(lean > strong, True, np.where(lean < -strong, False, likely))
        sure_mine &= lean > -strong
        sure_theirs &= lean < strong
    marks = np.full(both.shape, cv2.GC_BGD, np.uint8)
    marks[both & likely] = cv2.GC_PR_FGD
    marks[both & ~likely] = cv2.GC_PR_BGD
    marks[both & sure_mine] = cv2.GC_FGD
    marks[both & sure_theirs & ~sure_mine] = cv2.GC_BGD
    guess = both & likely
    left, top, right, bottom = box_of(both)
    pad = 8
    left, top, right, bottom = max(0, left - pad), max(0, top - pad), min(width, right + pad), min(height, bottom + pad)
    window = marks[top:bottom, left:right].copy()
    has_mine = np.isin(window, (cv2.GC_FGD, cv2.GC_PR_FGD)).any()
    has_theirs = (window == cv2.GC_PR_BGD).any() or (both[top:bottom, left:right] & (window == cv2.GC_BGD)).any()
    # GrabCut tells two people apart by colour. In the same colours it has nothing to go by and
    # flips whole limbs, so there the line half-way between where each was is the answer.
    if has_mine and has_theirs and trust > 0.3:
        try:
            picture = np.ascontiguousarray(np.asarray(pixels, dtype=np.uint8)[top:bottom, left:right, ::-1])
            cv2.grabCut(picture, window, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
            guess = np.zeros(both.shape, bool)
            guess[top:bottom, left:right] = np.isin(window, (cv2.GC_FGD, cv2.GC_PR_FGD))
            guess &= both
        except cv2.error:
            pass                                    # too little to learn from: where they were decides
    if lean is not None and trust > 0.5:            # colours this far apart overrule the rest
        soft = cv2.GaussianBlur(lean, (0, 0), 1.5)
        guess = ((guess | (soft > 2.0 / trust)) & ~(soft < -2.0 / trust)) & both
    opened = cv2.morphologyEx(guess.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
    return main_piece(opened if opened.any() else guess)


@dataclass
class Followed:
    """One person followed through a part of a video."""

    shapes: list[tuple[Any, Any]]     # for each frame, two yes-or-no shapes: (the person, everybody else)
    kinds: list[str]                  # for each frame: "good" (stood apart), "merged" (stuck to somebody and
    #                                   split again) or "lost" (not found, filled in from the frames around it)
    colours: Colours                  # what the person wears, and what the others wear


def follow(frames: list[Any], found: list[list[Any]], person: int, fps: float, to_the_end: bool = True,
           moments: list[float] | None = None) -> Followed:
    """Follow person `person` (from 1, left to right in the first frame) through every frame.
    `found` is what `find_people` answered. `VideoProblem` when the pick names nobody, or the
    person is lost or stuck to somebody else for longer than `SPELL` seconds. With
    `to_the_end=False` such a stretch is no problem: the answer stops at the last good frame before it.
    `moments` says how many seconds into the part each frame is, when they do not simply run from its start."""
    import numpy as np

    if len(frames) != len(found):
        raise ValueError("one answer from the people finder for each frame")
    first = people_in(found[0]) if found else []
    person = pick(first, person)
    assert person is not None
    pixels = [np.asarray(frame.convert("RGB")) for frame in frames]
    blank = np.zeros(first[0].shape, bool)
    mine = first[person - 1]
    theirs = np.logical_or.reduce([blank] + [shape for number, shape in enumerate(first, start=1) if number != person])
    by = max(2, round(0.006 * max(blank.shape)))
    colours = Colours()
    colours.learn(Colours.keys(pixels[0]), _core(mine, by), _core(theirs, by))
    usual = float(_area(mine))                     # how big the person usually is, from the good frames
    kinds = ["good"]                               # per frame: good, merged (stuck to someone) or lost
    shapes: list[tuple[Any, Any]] = [(mine, theirs)]
    most = max(1, int(SPELL * float(fps) + 1e-6))
    last_mine, last_theirs = mine, theirs          # where each was last seen: the others may go unseen for a frame

    for number in range(1, len(frames)):
        keys = Colours.keys(pixels[number])
        lean = colours.lean(keys)
        new_mine, new_theirs = _whose(_people_now(found[number], blank.size), last_mine, last_theirs, lean, colours.trust)
        kind = "good"
        if not new_mine.any():
            covered = _area(new_theirs & last_mine) / max(1, _area(last_mine))
            kind = "merged" if covered >= TOUCHING else "lost"
        elif last_theirs.any():
            took = _area(new_mine & last_theirs) / max(1, _area(last_theirs))
            left = _area(new_theirs) / max(1, _area(last_theirs))
            if (took >= TOUCHING and left < 0.5) or (_area(new_mine) > 1.6 * usual and took >= 0.2) or _area(new_mine) < 0.5 * usual and _area(new_theirs & last_mine) / max(1, _area(last_mine)) >= TOUCHING:
                kind = "merged"
            elif colours.trust > 0.5:
                # a part of somebody else, in their colours and where they just were, handed to the person
                taken = new_mine & (lean < -2.0 / colours.trust) & _grown(last_theirs, 2 * by)
                if _area(taken) > 0.03 * usual:
                    kind = "merged"
        if kind == "merged":
            both = new_mine | new_theirs
            new_mine = split(pixels[number], both, [last_mine], [last_theirs], lean, colours.trust)
            new_theirs = both & ~new_mine
        elif kind == "lost":
            new_mine = last_mine                    # held where it was until it is found again
        else:
            colours.learn(keys, _core(new_mine, by), _core(new_theirs, by))
            usual = 0.8 * usual + 0.2 * _area(new_mine)
        kinds.append(kind)
        shapes.append((new_mine, new_theirs))
        last_mine, last_theirs = new_mine, (new_theirs if new_theirs.any() else last_theirs)
        run = 0
        for seen in reversed(kinds):
            if seen == "good":
                break
            run += 1
        if run > most:
            begun = number - run + 1
            when = into_the_part(moments[begun] if moments else begun / float(fps))
            if not to_the_end:
                return Followed(shapes[:begun], kinds[:begun], colours)
            if all(seen == "lost" for seen in kinds[begun:]):
                raise VideoProblem(f"The person you picked could not be found from {when}. "
                                   "Pick a part where they stay in view, or pick someone else.")
            raise VideoProblem(f"The person you picked is too close to someone else to tell them apart, from "
                               f"{when} for over {SPELL:g} s. Pick a part where they stand apart more, "
                               "or pick someone else.")

    # A stretch that was split looking only backwards is split again from both ends inwards,
    # each time between the two nearest frames already settled.
    number = 1
    while number < len(frames):
        if kinds[number] == "good":
            number += 1
            continue
        end = number
        while end + 1 < len(frames) and kinds[end + 1] != "good":
            end += 1
        low, high = number, end
        ahead = shapes[end + 1] if end + 1 < len(frames) else None
        behind = shapes[number - 1]
        turn = 0
        while low <= high:
            at = low if turn % 2 == 0 or ahead is None else high
            sides = [behind] + ([ahead] if ahead is not None else [])
            keys = Colours.keys(pixels[at])
            if kinds[at] == "merged":
                both = shapes[at][0] | shapes[at][1]
                mine = split(pixels[at], both, [side[0] for side in sides], [side[1] for side in sides],
                             colours.lean(keys), colours.trust)
                shapes[at] = (mine, both & ~mine)
                if _area(mine) < 0.75 * min(_area(side[0]) for side in sides):
                    # the merged shape held only a part of the person: the rest is somewhere around
                    # where they were, and the remover's own shape there is taken (`cut_person`)
                    reach = np.logical_or.reduce([side[0] for side in sides])
                    others = _grown(_core(shapes[at][1], by), by)       # without the crumbs a rough split leaves
                    shapes[at] = ((mine | _grown(reach, 3 * by)) & ~_grown(others, by), others)
                    kinds[at] = "lost"
            else:                                   # lost: somewhere around where they were before and after
                reach = np.logical_or.reduce([side[0] for side in sides])
                shapes[at] = (_grown(reach, 3 * by) & ~_grown(shapes[at][1], by), shapes[at][1])
            settled = kinds[at] == "merged"         # a lost frame is only a rough place: nothing to go by
            if at == low:
                behind, low = (shapes[at] if settled else behind), low + 1
            else:
                ahead, high = (shapes[at] if settled else ahead), high - 1
            turn += 1
        number = end + 1
    shapes = [(without_sticks(mine), theirs) if kind == "good" else (mine, theirs)
              for (mine, theirs), kind in zip(shapes, kinds)]
    return Followed(shapes, kinds, colours)


def _whose(found: list[Any], last_mine: Any, last_theirs: Any, lean: Any, trust: float) -> tuple[Any, Any]:
    """Sort the shapes found in one frame into (the person, everybody else). The shape that lies
    most where the person just was is theirs, unless more of it lies where the others were or it
    is in the others' colours. Any other shape is theirs too (a leg the finder split off) only
    when most of it lies there: somebody who arrives touching them overlaps a little as well. A
    shape touching nobody's last place is the person only when nothing else is, it is the nearer
    to where they were, and it is not in the others' colours."""
    import cv2
    import numpy as np

    mine, theirs = np.zeros(last_mine.shape, bool), np.zeros(last_mine.shape, bool)
    apart = []
    most = max((_area(shape & last_mine) for shape in found), default=0)
    for shape in found:
        on_mine, on_theirs = _area(shape & last_mine), _area(shape & last_theirs)
        colour = trust * (float((lean[shape] > 0).mean()) * 2.0 - 1.0)
        needs = 0.0 if on_mine == most else MOSTLY
        if on_mine and (on_mine - on_theirs) / _area(shape) + colour >= needs:
            mine |= shape
        elif on_mine or on_theirs:
            theirs |= shape
        else:
            apart.append((shape, colour))
    for shape, colour in apart:
        if not mine.any() and last_mine.any() and colour > -0.3:
            gap = cv2.distanceTransform((~last_mine).astype(np.uint8), cv2.DIST_L2, 3)[shape].min()
            other = cv2.distanceTransform((~last_theirs).astype(np.uint8), cv2.DIST_L2, 3)[shape].min() \
                if last_theirs.any() else np.inf
            if gap <= 0.15 * max(shape.shape) and gap <= other:
                mine |= shape
                continue
        theirs |= shape
    return mine, theirs


def without_sticks(shape: Any) -> Any:
    """A person's shape without the long thin things the finder sometimes leaves on it: the
    blade of a sword, a stick. Whatever is thinner than a wrist and longer than a finger goes.
    Thin and short stays: fingers, toes, a wrist between a hand and an arm."""
    import cv2
    import numpy as np

    scale = float(np.sqrt(shape.sum()))
    size = 2 * max(2, round(STICK * scale)) + 1
    body = cv2.morphologyEx(shape.astype(np.uint8), cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))) > 0
    if not body.any():
        return shape
    thin = shape & ~body
    count, labels, stats, _ = cv2.connectedComponentsWithStats(thin.astype(np.uint8), connectivity=8)
    long = np.zeros(count, bool)
    long[1:] = np.maximum(stats[1:, cv2.CC_STAT_WIDTH], stats[1:, cv2.CC_STAT_HEIGHT]) > LONG * scale
    kept = shape & ~long[labels]
    return main_piece(kept) if long.any() else shape


def _people_now(masks: list[Any], pixels: int) -> list[Any]:
    """The shapes found in a later frame. Smaller ones are kept than in the first frame, since a
    person half hidden is still that person; only specks go."""
    return [shape for shape in settle(shapes_of(masks)) if shape.sum() >= 0.25 * MIN_SHARE * pixels]


# ----------------------------------------------------------------------------- the cut-out

def cut_person(cleared: Any, mine: Any, theirs: Any, colours: Colours | None = None, sure: bool = True,
               before: Any = None) -> Any:
    """One frame showing only the picked person. `cleared` is the frame as the background
    remover left it. Its edge is kept wherever it runs along the person's shape (`REACH` past
    it at most). A piece the people finder missed (a shoe often, a leg now and then) is kept
    too, when it joins the person, is a colour the person wears, is as thick as a limb, and was
    there a moment ago: `before` is the frame before this one, cut out, and a piece that was
    not in it is a blade swinging through, not a foot. Everything else is made clear: other
    people, and what the person holds. Where the remover dropped the person altogether, the
    person's own shape is used instead. `sure=False` is for a frame where the person was not
    found and `mine` is only roughly where they must be: the remover's shape inside it is kept."""
    import cv2
    import numpy as np
    from PIL import Image

    pixels = np.asarray(cleared.convert("RGBA")).copy()
    alpha = pixels[..., 3].astype(np.float32) / 255.0
    reach = max(2.0, REACH * max(mine.shape))
    to_mine = cv2.distanceTransform((~mine).astype(np.uint8), cv2.DIST_L2, 3)
    nearer = np.ones(mine.shape, bool)
    if theirs.any():
        nearer = to_mine <= cv2.distanceTransform((~theirs).astype(np.uint8), cv2.DIST_L2, 3)
    keep = (to_mine <= (reach if sure else 0.0)) & nearer
    spare = (alpha > 0.5) & nearer & ~keep
    if sure and colours is not None and spare.any() and mine.any():
        worn = colours.worn(Colours.keys(pixels[..., :3]))
        was = None if before is None else _grown(np.asarray(before.getchannel("A")) > 127, round(2 * reach))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(spare.astype(np.uint8), connectivity=8)
        joined = np.unique(labels[_grown(keep, 1) & spare])
        for label in joined:
            piece = labels == label
            if stats[label, cv2.CC_STAT_AREA] < 0.02 * mine.sum() or worn[piece].mean() < 0.6:
                continue
            if was is not None and was[piece].mean() < 0.5:
                continue
            left, top = stats[label, cv2.CC_STAT_LEFT], stats[label, cv2.CC_STAT_TOP]
            window = piece[top:top + stats[label, cv2.CC_STAT_HEIGHT], left:left + stats[label, cv2.CC_STAT_WIDTH]]
            thick = cv2.distanceTransform(np.pad(window, 1).astype(np.uint8), cv2.DIST_L2, 3).max()
            if thick >= THICK * np.sqrt(mine.sum()):      # a limb is thick; a sword or a stick is not
                keep |= piece
    soft = cv2.GaussianBlur(keep.astype(np.float32), (0, 0), 1.0)
    out = alpha * np.clip(soft * 2.0, 0.0, 1.0) * keep      # never spreads past the line between two people
    seen = float(alpha[mine].mean()) if mine.any() else 1.0
    if sure and seen < 0.5:      # the remover left this person out of this frame: their own shape stands in
        out = np.maximum(out, np.clip(cv2.GaussianBlur(mine.astype(np.float32), (0, 0), 1.0) * 2.0, 0.0, 1.0) * mine)
    pixels[..., 3] = np.round(out * 255.0).astype(np.uint8)
    return Image.fromarray(pixels, "RGBA")


def cut_people(cleared: list[Any], followed: Followed) -> list[Any]:
    """Every frame of a part showing only the person who was followed."""
    made: list[Any] = []
    for frame, (mine, theirs), kind in zip(cleared, followed.shapes, followed.kinds):
        made.append(cut_person(frame, mine, theirs, followed.colours, sure=kind != "lost",
                               before=made[-1] if made else None))
    return made


def cut_one(cleared: Any, people: list[Any], person: int) -> Any:
    """`cut_person` for a single picture: person `person` of `people` (as `people_in` gave them)."""
    import numpy as np

    mine = people[person - 1]
    theirs = np.logical_or.reduce([np.zeros(mine.shape, bool)]
                                  + [shape for number, shape in enumerate(people, start=1) if number != person])
    by = max(2, round(0.006 * max(mine.shape)))
    colours = Colours()
    colours.learn(Colours.keys(np.asarray(cleared.convert("RGB"))), _core(mine, by), _core(theirs, by))
    return cut_person(cleared, mine, theirs, colours)
