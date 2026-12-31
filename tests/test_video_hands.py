"""image_to_3dlab/video_hands.py: is a hand lying over the body, and which moment is better. The
Mac's joint finder is stood in for (`run=`); one test at the end asks the real one, on a Mac."""

from __future__ import annotations

import math
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image
from video_fixtures import FREE_ARMS, HANDS_ON_THIGHS, person_drawn

from image_to_3dlab import video_hands as vh

NOBODY = np.zeros((240, 320), bool)


def seen(arms=FREE_ARMS, others=NOBODY, **changed):
    shape, joints = person_drawn(arms)
    return vh.look([joints | changed], shape, others)


# ----------------------------------------------------------------------------- asking the Mac

def test_the_finder_s_answer_is_read_back_in_pixels_for_every_picture():
    frames = [Image.new("RGB", (320, 240)), Image.new("RGB", (200, 100))]

    def run(pictures):
        assert all(picture.is_file() for picture in pictures)
        return [{"file": str(picture), "bodies": [{"root": [0.5, 0.25, 0.9]}] * number} for number, picture in enumerate(pictures)]
    assert vh.find_joints(frames, run=run) == [[], [{"root": (100.0, 25.0, 0.9)}]]
    assert vh.find_joints([], run=run) == []


@pytest.mark.parametrize("answer", [[], "nonsense", [{"file": "x", "error": "no"}], [None], [{"bodies": [{"root": [1]}]}]])
def test_a_finder_that_fails_in_any_way_answers_none(answer):
    assert vh.find_joints([Image.new("RGB", (32, 24))], run=lambda pictures: answer) is None


def test_a_finder_that_cannot_run_answers_none(monkeypatch):
    def broken(pictures):
        raise subprocess.CalledProcessError(1, "osascript")
    assert vh.find_joints([Image.new("RGB", (32, 24))], run=broken) is None
    assert vh.find_joints([Image.new("RGB", (32, 24))]) is None          # the suite's own off switch: never started


def test_the_script_it_runs_is_in_the_package_and_asks_vision_for_joints():
    script = vh.SCRIPT.read_text(encoding="utf-8")
    assert "VNDetectHumanBodyPoseRequest" in script and "http" not in script


# ----------------------------------------------------------------------------- one frame

def test_hands_held_out_are_free_and_hands_on_the_thighs_are_not():
    free, thighs = seen(), seen(HANDS_ON_THIGHS)
    assert free.state == "free" and all(hand.share <= vh.FREE for hand in free.hands)
    assert thighs.state == "touching" and max(hand.share for hand in thighs.hands) >= vh.JOINED


def test_one_hand_on_the_body_is_enough():
    assert seen({**FREE_ARMS, "left": HANDS_ON_THIGHS["left"]}).state == "touching"


def test_a_hand_held_in_front_of_the_body_by_a_bent_arm_is_no_alarm_and_not_suggested():
    """The 3D engine builds the air behind it, so it does not stick (seen on real models)."""
    guard = seen({**FREE_ARMS, "left": ((190, 104), (162, 92))})
    held = guard.hands[0]
    assert held.share >= vh.JOINED and held.arm < 90 and guard.state == "unsure"


def test_the_angle_at_the_elbow():
    assert vh.bend((0, 0, 1), (0, 10, 1), (0, 20, 1)) == pytest.approx(180)
    assert vh.bend((0, 0, 1), (0, 10, 1), (10, 10, 1)) == vh.bend((0, 0, 1), (0, 10, 1), (-10, 10, 1)) == pytest.approx(90)
    assert vh.bend((10, -1, 1), (0, 0, 1), (10, 1, 1)) < 12 and vh.bend((-10, -1, 1), (0, 0, 1), (-10, 1, 1)) < 12
    assert vh.bend(None, (0, 10, 1), (10, 10, 1)) == vh.bend((0, 0, 0.0), (0, 10, 1), (10, 10, 1)) == 180.0


def test_a_wrist_that_was_not_found_or_is_a_guess_is_never_an_alarm_and_never_free():
    _, joints = person_drawn(FREE_ARMS)
    x, y, _ = joints["left_hand_joint"]
    assert seen(left_hand_joint=(0.0, 240.0, 0.0)).state == "unsure"               # how the Mac says "not seen"
    assert len(seen(left_hand_joint=(0.0, 240.0, 0.0)).hands) == 1
    _, resting = person_drawn(HANDS_ON_THIGHS)
    guess = {name: (*resting[name][:2], 0.2) for name in ("left_hand_joint", "right_hand_joint")}
    assert seen(HANDS_ON_THIGHS, **guess).state == "unsure"
    assert seen(left_hand_joint=(x, y, 0.2)).state == "free"                       # a far hand out in the open: plain enough


def test_joints_that_are_not_on_the_person_s_outline_are_somebody_else_s():
    shape, joints = person_drawn(FREE_ARMS)
    elsewhere = {name: (x + 150, y, sure) for name, (x, y, sure) in joints.items()}
    assert vh.look([elsewhere], shape, NOBODY) is None and vh.look([], shape, NOBODY) is None
    assert vh.look([elsewhere, joints], shape, NOBODY).state == "free"


def test_a_body_with_no_back_to_measure_by_says_nothing_of_its_hands():
    assert seen(root=(0.0, 0.0, 0.0)).state == "unsure" and seen(root=(0.0, 0.0, 0.0)).hands == ()


def test_a_hand_at_the_edge_of_the_picture_is_measured_without_falling_off():
    shape, joints = person_drawn(FREE_ARMS)
    at_the_edge = joints | {"left_hand_joint": (319.0, 1.0, 0.9)}
    assert vh.look([at_the_edge], shape, NOBODY).state in ("free", "unsure")


def test_somebody_else_against_the_person_is_noticed():
    shape, _ = person_drawn(FREE_ARMS)
    right = int(np.nonzero(shape.any(axis=0))[0].max())
    beside, away = NOBODY.copy(), NOBODY.copy()
    beside[80:120, right + 2:right + 20] = True
    away[80:120, right + 30:right + 48] = True
    assert seen(others=beside).crossed and not seen(others=away).crossed and not seen().crossed


# ----------------------------------------------------------------------------- a better moment

def moment(state="free", x=0.0, crossed=False):
    return vh.Look(state, (vh.Hand((x, 0.0), 0.1, 0.9), vh.Hand((x, 50.0), 0.1, 0.9)), 100.0, crossed)


def test_the_first_free_stretch_wins_and_a_single_free_frame_is_not_one():
    bad, good = moment("touching"), moment()
    assert vh.best([bad, bad, good, bad, bad, good, good], 10) == 5
    assert vh.best([bad, good, bad, moment("unsure")], 10) is None
    assert vh.best([bad, None, None], 10) is None and vh.best([bad], 10) is None and vh.best([], 10) is None


def test_a_moment_with_somebody_else_touching_them_is_passed_over():
    bad, held = moment("touching"), moment(crossed=True)
    assert vh.best([bad, held, held, held, moment(), moment()], 10) == 4


def test_in_a_free_stretch_the_frame_where_the_hands_are_stillest_is_taken():
    looks = [moment("touching"), moment(x=0), moment(x=60), moment(x=100), moment(x=101), moment(x=102), moment(x=180)]
    assert vh.best(looks, 10) == 4
    # ...but no further than half a second into it: the nearest moment is the point
    slow = [moment("touching"), *[moment(x=200 - 30 * k + k * k) for k in range(12)]]
    assert vh.best(slow, 10) <= 1 + vh.STRETCH * 10


def test_a_hand_that_was_not_seen_has_no_speed():
    one = vh.Look("unsure", (vh.Hand((0.0, 0.0), 0.1, 0.9),), 100.0)
    assert vh.speeds([moment(), one, moment()], 10) == [math.inf] * 3
    assert vh.speeds([moment(x=0), moment(x=10)], 10) == [1.0, 1.0] and vh.speeds([moment()], 10) == [math.inf]


@pytest.mark.skipif(sys.platform != "darwin", reason="asks macOS' own joint finder")
def test_the_real_finder_answers_for_every_picture_on_a_mac(monkeypatch):
    monkeypatch.delenv("I3D_NO_PEOPLE_FINDER", raising=False)
    told = vh.find_joints([Image.new("RGB", (320, 240), (90, 90, 90))] * 2)
    if told is None:
        pytest.skip("this Mac's joint finder did not answer")
    assert told == [[], []]
