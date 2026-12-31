"""Read a video into the frames "Copy a video" needs: evenly timed, cut out, checked.

The engine that copies a video onto a 3D model (ActionMesh V2, `viewer/actionmesh_api.py`) is
handed a folder of numbered PNG pictures, each with its background already clear. This module
makes that folder, here in the studio's own environment, with OpenCV (already installed with
the studio). The engine's environment never reads a video file, so it needs no video library.

Three things happen, each checked early so a bad video is refused in seconds, not after the
long run:

1. `video_kind` reads the first bytes: MP4, MOV or WEBM by what the file is, never by its name.
2. `probe` opens it and says how long it is. `read_frames` takes the part asked for at one
   steady frame rate, whatever the video's own, so the copy plays at the video's true speed.
3. `cut_frames` clears each background with the studio's own remover, and `check_subject`
   refuses frames with no subject, or where the subject fills or leaves the picture.

Every refusal is a `VideoProblem`, in words a person can act on.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

VIDEO_SUFFIXES = (".mp4", ".mov", ".webm")
KIND_NAMES = {"mp4": "MP4", "mov": "MOV", "webm": "WEBM"}
UPLOAD_LIMIT = 200 * 1024 * 1024
LONGEST_SIDE = 1024           # frames larger than this are made smaller: the engine reads small pictures
SOLID = 127                   # alpha above this counts as the subject
MIN_COVER, MAX_COVER = 0.01, 0.99   # the share of a frame the subject must, and may, fill
EDGE_SHARE = 0.02             # how much of an edge the subject must sit on to count as touching it
EDGES = ("top", "bottom", "left", "right")
# The first box of an MP4 or MOV file. Old QuickTime files start with one of the others.
_BOXES = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")
_QUICKTIME = b"qt  "
_EBML = b"\x1a\x45\xdf\xa3"   # how a WEBM (or Matroska) file starts


class VideoProblem(ValueError):
    """The video cannot be used as it is. The message says why and what to do."""


def video_kind(head: bytes) -> str | None:
    """"mp4", "mov" or "webm" from a file's first bytes, or None for anything else. A Matroska
    file that is not WEBM is None too: it starts the same way but says so in its header."""
    if len(head) >= 12 and head[4:8] in _BOXES:
        if head[4:8] == b"ftyp":
            return "mov" if head[8:12] == _QUICKTIME else "mp4"
        return "mov"
    if head[:4] == _EBML:
        return "webm" if b"webm" in head[:64] else None
    return None


def check_upload(name: Any, data: bytes) -> str:
    """The kind of an uploaded video, or VideoProblem: empty, too big, or not a video we read.
    The name's ending is checked too, so a file is never kept under an ending it is not."""
    if not data:
        raise VideoProblem("That video is empty.")
    if len(data) > UPLOAD_LIMIT:
        raise VideoProblem(f"That video is over {UPLOAD_LIMIT // (1024 * 1024)} MB. Cut it shorter first.")
    kind = video_kind(data[:64])
    if kind is None:
        raise VideoProblem("That file is not a video we can read. Pick an MP4, MOV or WEBM.")
    suffix = Path(str(name or "")).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise VideoProblem("Pick an MP4, MOV or WEBM video.")
    wrong = (suffix == ".webm") != (kind == "webm")
    if wrong:
        raise VideoProblem(f"That file says it is {suffix[1:].upper()} but it is {KIND_NAMES[kind]} inside. "
                           "Give it the right ending and pick it again.")
    return kind


def _open(path: Path) -> Any:
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise VideoProblem("That video could not be opened. Save it again as MP4 and pick it again.")
    return capture


def probe(path: Path) -> dict[str, Any]:
    """How big, how fast and how long a video is: {width, height, fps, frames, seconds}.
    The frames are counted by reading, because what a file says about itself is often wrong."""
    import cv2

    path = Path(path)
    try:
        with path.open("rb") as handle:
            head = handle.read(64)
    except OSError as exc:
        raise VideoProblem(f"That video could not be read: {exc}") from exc
    if video_kind(head) is None:
        raise VideoProblem("That file is not a video we can read. Pick an MP4, MOV or WEBM.")
    capture = _open(path)
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        frames = 0
        while capture.grab():
            frames += 1
    finally:
        capture.release()
    if not (1.0 <= fps <= 240.0) or width < 16 or height < 16 or frames < 1:
        raise VideoProblem("That video has no pictures we can read. Save it again as MP4 and pick it again.")
    return {"width": width, "height": height, "fps": round(fps, 3), "frames": frames,
            "seconds": round((frames - 1) / fps, 3)}


def frame_count(seconds: float, fps: float) -> int:
    """How many frames a part `seconds` long has at `fps`: both ends count, so it plays for
    exactly `seconds`."""
    return int(round(float(seconds) * float(fps))) + 1


def source_indexes(start: float, seconds: float, fps: float, source_fps: float) -> list[int]:
    """Which of the video's own frames to take so the part plays at its true speed at `fps`:
    for each moment, the video frame nearest to it."""
    return [int(round((float(start) + number / float(fps)) * float(source_fps)))
            for number in range(frame_count(seconds, fps))]


def smaller(size: tuple[int, int], longest: int = LONGEST_SIDE) -> tuple[int, int]:
    """A frame's size once its longer side is at most `longest`. Never made larger."""
    width, height = size
    scale = min(1.0, longest / max(width, height))
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def read_frames(path: Path, start: float, seconds: float, fps: float, *, longest: int = LONGEST_SIDE) -> list[Any]:
    """The part of the video from `start`, `seconds` long, as pictures at `fps`. Read straight
    through from the first frame: jumping to a time lands on the wrong frame in many videos.
    VideoProblem when the video ends before the part does."""
    import cv2
    from PIL import Image

    capture = _open(Path(path))
    try:
        source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        if not 1.0 <= source_fps <= 240.0:
            raise VideoProblem("That video does not say how fast it plays. Save it again as MP4 and pick it again.")
        wanted = source_indexes(start, seconds, fps, source_fps)
        frames: list[Any] = []
        sizes: set[tuple[int, int]] = set()
        position, need = 0, 0
        while need < len(wanted):
            if not capture.grab():
                break
            while need < len(wanted) and wanted[need] == position:      # one video frame can serve two moments
                ok, pixels = capture.retrieve()
                if not ok:
                    break
                sizes.add((pixels.shape[1], pixels.shape[0]))
                picture = Image.fromarray(cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB))
                target = smaller(picture.size, longest)
                frames.append(picture if target == picture.size else picture.resize(target, Image.LANCZOS))
                need += 1
            position += 1
    finally:
        capture.release()
    if len(sizes) > 1:
        raise VideoProblem("The pictures in that video are not all the same size. Save it again as MP4 "
                           "and pick it again.")
    if len(frames) < len(wanted):
        have = max(0.0, (position - 1) / source_fps - float(start))
        raise VideoProblem(f"The video ends too soon: from {float(start):g} s there is {have:.1f} s left, "
                           f"and {float(seconds):g} s was asked for. Pick an earlier start or a shorter length.")
    return frames


def cut_frames(frames: list[Any], cut: Callable[[Any], Any], tell: Callable[[int, int], None] | None = None) -> list[Any]:
    """Each frame with its background cleared by `cut` (a picture in, a see-through one out)."""
    made = []
    for number, frame in enumerate(frames, start=1):
        made.append(cut(frame).convert("RGBA"))
        if tell:
            tell(number, len(frames))
    return made


def subject_facts(frame: Any) -> dict[str, Any]:
    """Where the subject is in one cut-out frame: how much of it it covers and which edges of
    the picture it sits on."""
    import numpy as np

    solid = np.asarray(frame.getchannel("A")) > SOLID
    height, width = solid.shape
    lines = {"top": solid[0], "bottom": solid[-1], "left": solid[:, 0], "right": solid[:, -1]}
    touching = [edge for edge in EDGES
                if int(lines[edge].sum()) >= max(3, int(EDGE_SHARE * lines[edge].size))]
    return {"cover": float(solid.mean()), "touching": touching, "size": (width, height)}


def into_the_part(seconds: float) -> str:
    """A moment as the messages say it, counted from where the part starts."""
    return f"{seconds:.1f} s into the part" if seconds > -0.05 else f"{-seconds:.1f} s before the part"


def check_subject(frames: list[Any], fps: float, *, pose: int = 0, before: int = 0) -> list[str]:
    """Refuse (VideoProblem) frames the engine cannot follow: no subject found, the subject
    fills the picture, or it leaves the picture part-way through. `pose` is the frame the 3D model
    stands like, and `before` how many frames come ahead of the part's own first one. Returns notes
    worth telling: a subject already cut off by an edge in the pose frame is copied as it is, and said."""
    if not frames:
        raise VideoProblem("No pictures were read from that video.")
    if len({frame.size for frame in frames}) > 1:
        raise VideoProblem("The pictures in that video are not all the same size. Save it again as MP4 "
                           "and pick it again.")
    stands = subject_facts(frames[pose])
    for number, frame in enumerate(frames):
        facts = subject_facts(frame)
        at = into_the_part((number - before) / float(fps))
        if facts["cover"] < MIN_COVER:
            raise VideoProblem(f"No subject was found {at}. Use a video where one thing stands out clearly "
                               "from what is behind it, all the way through.")
        if facts["cover"] > MAX_COVER:
            raise VideoProblem(f"The subject fills the whole picture {at}, so there is no edge to follow. "
                               "Use a video that shows all of it with some room around.")
        left = [edge for edge in facts["touching"] if edge not in stands["touching"]]
        if left:
            raise VideoProblem(f"The subject leaves the picture {at} (at the {left[0]}). Pick a part where "
                               "all of it stays in view.")
    if stands["touching"]:
        edges = " and ".join(stands["touching"])
        when = "from the start" if pose == before else into_the_part((pose - before) / float(fps))
        return [(f"The subject is cut off by the {edges} of the picture {when}. "
                 "It is copied as it is; the model may not line up there.")]
    return []


def save_frames(frames: list[Any], folder: Path) -> list[Path]:
    """The frames as `0000.png`, `0001.png`... in `folder`: the order the engine reads them in."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for number, frame in enumerate(frames):
        path = folder / f"{number:04d}.png"
        frame.save(path, "PNG")
        paths.append(path)
    return paths
