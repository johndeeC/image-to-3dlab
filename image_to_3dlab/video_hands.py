"""Is a hand resting on the body in the first frame of a video, and is there a better moment?

"From a video" builds the 3D model from the first frame of the part. A 3D engine cannot see a gap
that is not in the picture: a hand hanging against the thigh is built joined to it, and stretches
like chewing gum when the hand moves away. This module spots that and finds the nearest moment
with both hands free. It only ever suggests; the user decides.

1. `find_joints` asks macOS' own Vision framework where each person's joints are
   (`video_joints.js`, beside this file, run through `osascript`): no package, no download, and
   nothing leaves the Mac. Where it cannot run it answers None, and nothing is suggested.
2. `hands_of` measures each hand. A ring is drawn round it, and the share of the ring that is the
   person's own outline is counted. A hand held out has only its forearm crossing the ring. A hand
   on the body has body most of the way round. A bent arm is let off: it holds the hand in front
   of the body, and the engine builds the air behind it. Only a hanging one lies against it.
   (Checked on 12 models: every stuck hand was on a hanging arm. A high kick can still fool it.)
3. `look` puts one frame in words: "touching", "free" or "unsure". Unsure (a hand hidden behind
   the body, a wrist not found) raises no alarm, and is never suggested either.
4. `best` picks the moment: the nearest stretch where both hands are free and nobody else touches
   the person, and in it the frame where the hands move least, since a blurred hand builds badly.

It knows people only. An animal or a thing has no joints here, so nothing is said about it.
Everything below `run_finder` is plain arithmetic on pictures and is tested without a Mac.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_to_3dlab import video_people

SCRIPT = Path(__file__).with_name("video_joints.js")
SIDES = ("left", "right")
SHOULDER, ELBOW, WRIST = "{}_shoulder_1_joint", "{}_forearm_joint", "{}_hand_joint"     # Vision's names for them
NECK, HIPS = "neck_1_joint", "root"
SEEN = 0.1                    # a joint less sure than this was not seen
SURE = 0.3                    # a hand raises the alarm only when its elbow and wrist are this sure
JOINED = 0.5                  # this much of the ring is the person: the hand is on the body
HANGING = 145.0               # degrees at the elbow, 180 is straight: an arm this straight hangs
FREE = 0.35                   # no more than this: only the forearm crosses it
PALM = 0.16                   # the hand's middle, past the wrist, against the length of the back
RINGS = (0.20, 0.26, 0.32)    # how far round the hand to look, against the length of the back
AROUND = 72                   # points on a ring
INSIDE = 5                    # joints that must lie on an outline for the two to be the same person
CROSSED = 0.01                # somebody else this close (a share of the picture's longer side) is touching them
STRETCH = 0.5                 # seconds of a free stretch looked through for its stillest frame

Finder = Callable[[list[Path]], Any]


# ----------------------------------------------------------------------------- asking the Mac

def available() -> bool:
    """Whether this machine can find joints: the same Mac, and the same off switch, as the people finder."""
    return video_people.available() and SCRIPT.is_file()


def run_finder(pictures: list[Path]) -> Any:
    """Run Vision over `pictures`. Returns what the script printed: [{file, bodies}, ...]. The
    only code here that needs a Mac."""
    done = subprocess.run(["osascript", "-l", "JavaScript", str(SCRIPT), *map(str, pictures)],
                          capture_output=True, text=True, timeout=60 + 2 * len(pictures), check=True)
    return json.loads(done.stdout)


def find_joints(frames: list[Any], run: Finder | None = None) -> list[list[dict[str, Any]]] | None:
    """Everybody's joints in each picture: for every frame, one {joint: (x, y, how sure)} per
    person, in pixels from the top left, in no order that means anything. None when the finder is
    not there or fails in any way: the caller then says nothing about hands."""
    if run is None:
        if not available():
            return None
        run = run_finder
    if not frames:
        return []
    try:
        with tempfile.TemporaryDirectory(prefix="joints-") as folder:
            pictures = []
            for number, frame in enumerate(frames):
                pictures.append(Path(folder) / f"{number:04d}.png")
                frame.convert("RGB").save(pictures[-1], "PNG", compress_level=1)
            told = run(pictures)
        if not isinstance(told, list) or len(told) != len(frames):
            return None
        return [[{name: (float(x) * frame.width, float(y) * frame.height, float(sure))
                  for name, (x, y, sure) in body.items()} for body in one["bodies"]]
                for frame, one in zip(frames, told)]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        return None


# ----------------------------------------------------------------------------- one frame

@dataclass(frozen=True)
class Hand:
    at: tuple[float, float]   # its middle, in pixels
    share: float              # how much of the ring round it is the person's own outline, 0 to 1
    sure: float               # how sure the finder is of its elbow and wrist, the lower of the two
    arm: float = 180.0        # the angle at its elbow in degrees: 180 is straight. So too when no shoulder was seen


@dataclass(frozen=True)
class Look:
    """What one frame shows of one person's hands."""

    state: str                # "touching", "free" or "unsure"
    hands: tuple[Hand, ...]   # left and right, without one that was not seen
    back: float               # the length of their back in pixels, which everything is measured against
    crossed: bool = False     # somebody else touches them in this frame


def body_on(bodies: list[dict[str, Any]], shape: Any) -> dict[str, Any] | None:
    """Whose joints these are: the body with the most joints on the outline `shape`, or None when
    none has `INSIDE` of them there."""
    height, width = shape.shape

    def on(body: dict[str, Any]) -> int:
        return sum(1 for x, y, sure in body.values()
                   if sure >= SEEN and 0 <= int(x) < width and 0 <= int(y) < height and shape[int(y), int(x)])

    most = max(bodies, key=on, default=None)
    return most if most is not None and on(most) >= INSIDE else None


def bend(shoulder: Any, elbow: Any, wrist: Any) -> float:
    """The angle at the elbow in degrees, 180 for a straight arm, and for one with no shoulder seen."""
    import math

    if not shoulder or shoulder[2] < SEEN:
        return 180.0
    turn = (math.atan2(shoulder[1] - elbow[1], shoulder[0] - elbow[0])
            - math.atan2(wrist[1] - elbow[1], wrist[0] - elbow[0]))
    return abs(math.degrees(math.remainder(turn, 2 * math.pi)))


def hands_of(body: dict[str, Any], shape: Any) -> tuple[tuple[Hand, ...], float]:
    """Each hand that was seen, measured against the person's outline, and the length of their back."""
    import numpy as np

    neck, hips = body.get(NECK), body.get(HIPS)
    if not neck or not hips or min(neck[2], hips[2]) < SEEN:
        return (), 0.0
    back = float(np.hypot(neck[0] - hips[0], neck[1] - hips[1]))
    if back < 8:                                        # too small, or lying straight towards the camera
        return (), back
    height, width = shape.shape
    turn = np.linspace(0.0, 2.0 * np.pi, AROUND, endpoint=False)
    hands = []
    for side in SIDES:
        elbow, wrist = body.get(ELBOW.format(side)), body.get(WRIST.format(side))
        if not elbow or not wrist or min(elbow[2], wrist[2]) < SEEN:
            continue
        arm = np.array([wrist[0] - elbow[0], wrist[1] - elbow[1]])
        at = np.array(wrist[:2]) + arm / max(1.0, float(np.hypot(*arm))) * PALM * back
        rings = np.concatenate([at + size * back * np.stack([np.cos(turn), np.sin(turn)], axis=1) for size in RINGS])
        x, y = np.floor(rings[:, 0]).astype(int), np.floor(rings[:, 1]).astype(int)
        inside = (x >= 0) & (y >= 0) & (x < width) & (y < height)
        hands.append(Hand((float(at[0]), float(at[1])), float(shape[y[inside], x[inside]].sum() / len(x)),
                          float(min(elbow[2], wrist[2])), bend(body.get(SHOULDER.format(side)), elbow, wrist)))
    return tuple(hands), back


def touched(mine: Any, theirs: Any) -> bool:
    """Whether somebody else's outline touches this person's, or comes within a hair of it."""
    if not theirs.any():
        return False
    return bool((video_people._grown(mine, round(CROSSED * max(mine.shape))) & theirs).any())


def look(bodies: list[dict[str, Any]], mine: Any, theirs: Any) -> Look | None:
    """What one frame shows of the hands of the person whose outline is `mine`. "touching" when a
    hand that is surely there lies on the body with its arm hanging; "free" when both were seen and both are clear of
    it; "unsure" otherwise. None when no joints were found on that outline."""
    body = body_on(bodies, mine)
    if body is None:
        return None
    hands, back = hands_of(body, mine)
    if any(hand.share >= JOINED and hand.sure >= SURE and hand.arm >= HANGING for hand in hands):
        state = "touching"
    elif len(hands) == len(SIDES) and all(hand.share <= FREE for hand in hands):
        state = "free"
    else:
        state = "unsure"
    return Look(state, hands, back, touched(mine, theirs))


# ----------------------------------------------------------------------------- a better moment

def speeds(looks: list[Look | None], fps: float) -> list[float]:
    """How fast the hands move in each frame, in lengths of the back a second: the faster of the
    two, against the frames beside it. Endless where it cannot be told."""
    import math

    def between(one: Look | None, two: Look | None) -> float:
        if one is None or two is None or not len(one.hands) == len(two.hands) == len(SIDES) or not one.back:
            return math.inf
        return max(math.dist(a.at, b.at) for a, b in zip(one.hands, two.hands)) / one.back * fps

    return [max([between(looks[number], looks[beside]) for beside in (number - 1, number + 1) if 0 <= beside < len(looks)],
                default=math.inf) for number in range(len(looks))]


def best(looks: list[Look | None], fps: float) -> int | None:
    """The frame to start from instead of frame 0, going forward through `looks`: in the first
    stretch of two frames or more where both hands are free and nobody else touches the person,
    the one where the hands move least. None when there is none."""
    good = [one is not None and one.state == "free" and not one.crossed for one in looks]
    fast = speeds(looks, fps)
    for number in range(1, len(looks) - 1):
        if good[number] and good[number + 1]:
            end = number
            while end + 1 < len(looks) and good[end + 1] and end + 1 - number <= STRETCH * fps:
                end += 1
            return min(range(number, end + 1), key=lambda at: fast[at])
    return None
