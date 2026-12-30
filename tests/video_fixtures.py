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
