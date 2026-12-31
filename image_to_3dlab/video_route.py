"""Copy a video outwards from any moment, not only from the first one.

The engine (ActionMesh V2) always starts from the pose the 3D model stands in and works away from
it. That pose used to have to be the first picture of the part. When the model is built from a
later moment (its hands were clear of its body there), the engine is run twice from that
moment: back to the start, and on to the end. The two meet at the model's own pose, so they join
without a step, and no picture of the part is skipped or copied twice.

`Route` says which pictures those runs go through, in what order, and where each picture of
the part ends up in what they made. It is plain counting, shared by the runner
(`scripts/actionmesh_generate.py`) and the estimate (`viewer/actionmesh_api.py`), and tested without a
model.

A run needs a whole window of pictures. One that reaches its end sooner turns round there and
walks back through pictures it already has; what it makes of those is thrown away.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    """`pictures` pictures in the order they were filmed. The model stands like number `pose`;
    numbers `first` to `last` become the move. Pictures outside those two only lead from one
    to the other."""

    pictures: int
    pose: int = 0
    first: int = 0
    last: int | None = None

    def __post_init__(self) -> None:
        if self.last is None:
            object.__setattr__(self, "last", self.pictures - 1)
        if not (0 <= self.pose < self.pictures and 0 <= self.first <= self.last < self.pictures):
            raise ValueError(f"there are {self.pictures} pictures, numbered from 0")

    @property
    def plain(self) -> bool:
        """The usual copy: the model stands like the first picture, and all of them are wanted."""
        return self.pose == self.first == 0 and self.last == self.pictures - 1

    def legs(self, window: int) -> list[list[int]]:
        """The pictures each run goes through, in order, starting at the pose. One or two runs,
        each at least `window` long: back first, then on."""
        ends = [end for end, wanted in ((self.first, self.first < self.pose), (self.last, self.last > self.pose)) if wanted]
        return [self._walk(end, window) for end in ends or [self.last]]

    def _walk(self, end: int, window: int) -> list[int]:
        step = -1 if end < self.pose else 1
        order = list(range(self.pose, end + step, step))
        low, high = 0, self.pictures - 1
        step = -step                            # at its end it turns round, and again at the far edge
        while len(order) < window and high > low:
            if not low <= order[-1] + step <= high:
                step = -step
            order.append(order[-1] + step)
        return order

    def places(self, window: int) -> list[int]:
        """Where each picture of the part, first to last, is in what the runs made, one run after
        the other."""
        legs = self.legs(window)
        begins = [0, len(legs[0])]
        where: dict[int, int] = {}
        for begin, leg in zip(begins, legs):
            step = leg[1] - leg[0] if len(leg) > 1 else 1
            end = self.first if step < 0 else self.last
            for count in range(abs(end - self.pose) + 1):
                where.setdefault(self.pose + step * count, begin + count)
        return [where[number] for number in range(self.first, self.last + 1)]
