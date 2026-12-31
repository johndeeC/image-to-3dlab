"""image_to_3dlab/video_route.py: which pictures the engine goes through when the 3D model stands like
a later one, and where the part ends up in what it made."""

from __future__ import annotations

from itertools import pairwise

import pytest

from image_to_3dlab.video_route import Route

WINDOW = 16


@pytest.mark.parametrize("pictures", [16, 19, 49])
def test_every_pose_and_part_comes_out_whole_in_order_and_started_from_the_pose(pictures):
    for pose in range(0, pictures, 3):
        for first in range(0, pictures, 4):
            for last in range(first, pictures, 5):
                route = Route(pictures, pose, first, last)
                legs = route.legs(WINDOW)
                assert 1 <= len(legs) <= 2 and all(leg[0] == pose and len(leg) >= WINDOW for leg in legs)
                assert all(0 <= n < pictures for leg in legs for n in leg)
                assert all(abs(a - b) == 1 for leg in legs for a, b in pairwise(leg))      # never a jump in the film
                joined = [n for leg in legs for n in leg]
                assert [joined[at] for at in route.places(WINDOW)] == list(range(first, last + 1))


def test_the_usual_copy_is_one_run_from_the_first_picture():
    assert Route(49).plain and Route(49).legs(WINDOW) == [list(range(49))]
    assert not Route(49, pose=3).plain and not Route(49, first=1).plain and not Route(49, last=47).plain


def test_a_run_that_ends_early_turns_round_and_keeps_walking():
    back, on = Route(49, pose=47).legs(WINDOW)
    assert back == list(range(47, -1, -1))
    assert on == [47, 48, *range(47, 33, -1)]


def test_from_the_middle_no_picture_is_read_twice():
    back, on = Route(49, pose=24).legs(WINDOW)
    assert sorted(back[1:] + on) == list(range(49))


@pytest.mark.parametrize("asked", [(16, 16), (16, -1), (16, 0, 3, 2), (16, 0, 0, 16), (0,)])
def test_a_picture_that_is_not_there_is_refused(asked):
    with pytest.raises(ValueError, match="numbered from 0"):
        Route(*asked)
