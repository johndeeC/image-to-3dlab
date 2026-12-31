"""Small real videos for tests: a white blob moving on a dark background, written with OpenCV
(the same library the studio reads videos with), so nothing is faked."""

from __future__ import annotations

from pathlib import Path


def blob_video(path: Path, *, seconds: float = 3.0, fps: float = 24.0, size: tuple[int, int] = (160, 120),
               leaves_at: float | None = None, empty_at: float | None = None) -> Path:
    """A video of one bright blob on black. `leaves_at`: from that second the blob slides off
    the right edge. `empty_at`: from that second there is no blob at all."""
    import cv2
    import numpy as np

    path = Path(path)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    assert writer.isOpened(), "this OpenCV cannot write an MP4"
    width, height = size
    for number in range(int(round(seconds * fps)) + 1):
        now = number / fps
        frame = np.zeros((height, width, 3), np.uint8)
        x = width // 2 + int(10 * np.sin(now * 3))
        if leaves_at is not None and now >= leaves_at:
            x = width - 4
        if empty_at is None or now < empty_at:
            cv2.circle(frame, (x, height // 2), height // 5, (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    return path


def bright_cut(picture):
    """A stand-in background remover: what is bright stays, the rest goes clear."""
    import numpy as np
    from PIL import Image

    rgb = np.asarray(picture.convert("RGB"))
    alpha = (rgb.max(axis=2) > 100).astype(np.uint8) * 255
    return Image.fromarray(np.dstack([rgb, alpha]), "RGBA")


# Two "people" for the tests of picking one (image_to_3dlab/video_people.py): a pale one on the
# left and an orange one on the right, on black. Both are bright, so `bright_cut` keeps both.
PALE, ORANGE = (235, 235, 235), (240, 150, 40)


def two_people_frame(size: tuple[int, int] = (320, 240), shift: int = 0, gap: int = 120, sword: bool = False):
    """One picture of the two. `shift` moves both sideways; `gap` is the room between them (0:
    they touch). `sword`: the pale one holds a long thin pale stick up."""
    import numpy as np
    from PIL import Image

    width, height = size
    pixels = np.zeros((height, width, 3), np.uint8)
    left = width // 2 - gap // 2 - 50 + shift
    right = width // 2 + gap // 2 + shift
    for x, colour in ((left, PALE), (right, ORANGE)):
        pixels[70:200, x:x + 50] = colour                 # the body
        pixels[40:70, x + 12:x + 38] = colour             # the head
    if sword:
        pixels[10:80, left + 46:left + 49] = PALE
    return Image.fromarray(pixels, "RGB")


def two_people_video(path: Path, *, seconds: float = 3.0, fps: float = 24.0, size: tuple[int, int] = (320, 240)) -> Path:
    """A video of the two, swaying a little, never touching."""
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    assert writer.isOpened(), "this OpenCV cannot write an MP4"
    for number in range(int(round(seconds * fps)) + 1):
        frame = np.asarray(two_people_frame(size, shift=int(6 * np.sin(number / fps * 3))))
        writer.write(np.ascontiguousarray(frame[..., ::-1]))
    writer.release()
    return Path(path)


def colour_finder(frames):
    """A stand-in for the Mac's people finder: one mask for what is pale, one for what is
    orange. Like the real one it keeps no order: the two swap places on every other frame."""
    import numpy as np

    found = []
    for number, frame in enumerate(frames):
        rgb = np.asarray(frame.convert("RGB")).astype(int)
        bright = rgb.max(axis=2) > 100
        pale = bright & (rgb[..., 2] > 150)
        masks = [mask.astype(np.float32) for mask in (pale, bright & ~pale) if mask.any()]
        found.append(masks[::-1] if number % 2 else masks)
    return found
