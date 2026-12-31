"""image_to_3dlab/video_people.py: who is in a video, picking one, following them, and the
cut-out of only that person. The Mac's people finder is stood in for (`run=`), so these run
anywhere; one test at the end asks the real one, on a Mac."""

from __future__ import annotations

import sys

import numpy as np
import pytest
from PIL import Image
from video_fixtures import ORANGE, PALE, bright_cut, colour_finder, two_people_frame

from image_to_3dlab import video_people as vp
from image_to_3dlab.video_frames import VideoProblem


def shape(size=(240, 320), *boxes):
    out = np.zeros(size, bool)
    for top, bottom, left, right in boxes:
        out[top:bottom, left:right] = True
    return out


# ----------------------------------------------------------------------------- asking the Mac

def writes_masks(masks_for):
    """A stand-in for the osascript call: writes the grey pictures the real script writes."""
    def run(pictures, folder):
        told = []
        for number, picture in enumerate(pictures):
            assert picture.is_file() and picture.suffix == ".png"
            paths = []
            for person, mask in enumerate(masks_for(number), start=1):
                paths.append(str(folder / f"{picture.stem}_{person}.png"))
                Image.fromarray((mask * 255).astype(np.uint8), "L").save(paths[-1])
            told.append({"file": str(picture), "masks": paths})
        return told
    return run


def test_the_finder_s_answer_is_read_back_as_one_mask_a_person_a_frame():
    frames = [two_people_frame(), two_people_frame(shift=4)]
    masks = [shape((240, 320), (40, 200, 50, 100)), shape((240, 320), (40, 200, 220, 270))]
    found = vp.find_people(frames, run=writes_masks(lambda number: masks[: number + 1]))
    assert [len(one) for one in found] == [1, 2]
    assert found[1][1].shape == (240, 320) and found[1][1].dtype == np.float32
    assert (found[1][1] > 0.5).sum() == masks[1].sum()
    assert vp.find_people([], run=writes_masks(lambda number: [])) == []


def test_a_finder_that_fails_in_any_way_answers_none_so_the_caller_carries_on(monkeypatch):
    frames = [two_people_frame()]

    def broken(pictures, folder):
        raise OSError("no osascript")
    assert vp.find_people(frames, run=broken) is None
    assert vp.find_people(frames, run=lambda pictures, folder: [{"file": "x", "error": "no"}]) is None
    assert vp.find_people(frames, run=lambda pictures, folder: []) is None               # an answer for every frame, or none
    assert vp.find_people(frames, run=lambda pictures, folder: "nonsense") is None
    monkeypatch.setenv("I3D_NO_PEOPLE_FINDER", "1")
    assert vp.available() is False and vp.find_people(frames) is None                     # the suite's own switch
    monkeypatch.delenv("I3D_NO_PEOPLE_FINDER")
    monkeypatch.setattr(vp.sys, "platform", "linux")
    assert vp.available() is False and vp.find_people(frames) is None                     # not a Mac


def test_the_script_it_runs_is_in_the_package_and_asks_vision_for_people():
    script = vp.SCRIPT.read_text(encoding="utf-8")
    assert vp.SCRIPT.parent.name == "image_to_3dlab" and "VNGeneratePersonInstanceMaskRequest" in script
    assert "http" not in script                                                           # nothing is fetched, nothing is sent


# ----------------------------------------------------------------------------- who is there

def test_people_are_numbered_left_to_right_and_far_off_ones_and_specks_are_left_out():
    right, left = shape((240, 320), (40, 200, 220, 270)), shape((240, 320), (40, 200, 50, 100))
    far = shape((240, 320), (100, 120, 150, 158))                      # a person a long way off
    people = vp.people_in([mask.astype(np.float32) for mask in (right, far, left)])
    assert len(people) == 2 and vp.box_of(people[0]) == (50, 40, 100, 200) and vp.box_of(people[1]) == (220, 40, 270, 200)
    assert vp.people_in([]) == [] and vp.people_in([np.zeros((240, 320), np.float32)]) == []


def test_a_pixel_two_masks_claim_goes_to_the_stronger_claim():
    a, b = np.zeros((10, 10), np.float32), np.zeros((10, 10), np.float32)
    a[:, :6], b[:, 4:] = 0.9, 0.7
    one, two = vp.shapes_of([a, b])
    assert not (one & two).any() and one[:, :6].all() and two[:, 6:].all()


def test_a_leg_handed_to_the_wrong_person_goes_back_and_crumbs_go():
    body = shape((240, 320), (40, 150, 50, 100))
    leg = shape((240, 320), (152, 200, 50, 70))                        # beside the body, two pixels off it
    other = shape((240, 320), (40, 200, 220, 270))
    crumb = shape((240, 320), (10, 14, 150, 154))
    mine, theirs = vp.settle([body, other | leg | crumb])
    assert (mine == (body | leg)).all() and (theirs == other).all()
    half = shape((240, 320), (40, 110, 280, 318))                      # far from everyone but big: someone cut in two
    assert (vp.settle([body | half])[0] == (body | half)).all()


def test_each_person_is_described_for_the_form_with_a_small_picture():
    frame = two_people_frame()
    people = vp.people_in(colour_finder([frame])[0])
    told = vp.describe(frame, people)
    assert [one["number"] for one in told] == [1, 2] and [one["where"] for one in told] == ["on the left", "on the right"]
    assert told[0]["box"] == [0.1562, 0.1667, 0.3125, 0.8333]
    assert all(one["picture"].startswith("data:image/jpeg;base64,") and len(one["picture"]) < 6000 for one in told)
    assert vp.who_words(told) == "There are 2 people in the picture: 1 on the left, 2 on the right."
    three = vp.describe(frame, [*people, people[1]])
    assert [one["where"] for one in three] == ["on the left", "in the middle", "on the right"]


def test_a_pick_is_asked_for_only_when_there_is_a_choice_and_must_name_someone():
    two = vp.describe(two_people_frame(), vp.people_in(colour_finder([two_people_frame()])[0]))
    assert vp.pick([], None) is None and vp.pick(two[:1], None) is None and vp.pick(two, 2) == 2 and vp.pick(two[:1], 1) == 1
    with pytest.raises(VideoProblem, match=r"There are 2 people in the picture: 1 on the left, 2 on the right\. Pick which one to copy"):
        vp.pick(two, None)
    with pytest.raises(VideoProblem, match="Person 3 was picked, but the first frame of that part shows 2 people. Pick 1 or 2"):
        vp.pick(two, 3)
    with pytest.raises(VideoProblem, match="shows 1 person. Pick 1, counting"):
        vp.pick(two[:1], 2)
    with pytest.raises(VideoProblem, match="No person was found in the first frame"):
        vp.pick([], 1)
    assert "macOS 14" in vp.no_finder_words() and "Leave the pick out" in vp.no_finder_words()


# ----------------------------------------------------------------------------- following one

def colour_of(frame, where):
    """The colour that fills most of a shape."""
    pixels = np.asarray(frame.convert("RGB"))[where]
    return tuple(int(v) for v in np.median(pixels, axis=0))


def test_one_person_is_followed_though_the_finder_s_numbering_keeps_changing():
    frames = [two_people_frame(shift=number * 3) for number in range(12)]
    for person, colour in ((1, PALE), (2, ORANGE)):
        followed = vp.follow(frames, colour_finder(frames), person, 12.0)
        assert followed.kinds == ["good"] * 12
        for frame, (mine, theirs) in zip(frames, followed.shapes):
            assert colour_of(frame, mine) == colour and mine.sum() == 50 * 130 + 26 * 30 and not (mine & theirs).any()
            assert colour_of(frame, theirs) == (ORANGE if colour == PALE else PALE)


def test_two_people_merged_into_one_shape_are_split_again():
    gaps = [60, 40, 20, 0, 0, 20, 40, 60]
    frames = [two_people_frame(gap=gap) for gap in gaps]
    found = colour_finder(frames)
    for number in (3, 4):                                              # touching: the finder hands back one shape
        found[number] = [np.maximum.reduce(found[number])]
    followed = vp.follow(frames, found, 2, 12.0)
    assert followed.kinds == ["good"] * 3 + ["merged"] * 2 + ["good"] * 3
    for number in (3, 4):
        mine, theirs = followed.shapes[number]
        truth = np.asarray(frames[number])[..., 2] < 150
        truth &= np.asarray(frames[number]).max(axis=2) > 100
        assert (mine & truth).sum() / (mine | truth).sum() > 0.97      # the orange one, whole, and nothing of the pale one
        assert colour_of(frames[number], theirs) == PALE


def test_two_in_the_same_colours_are_split_by_where_they_were():
    gaps = [40, 20, 0, 20, 40]
    frames = []
    for gap in gaps:
        pixels = np.asarray(two_people_frame(gap=gap)).copy()
        pixels[pixels.max(axis=2) > 100] = PALE                        # both wear the same
        frames.append(Image.fromarray(pixels))
    found = []
    for gap, frame in zip(gaps, frames):
        bright = np.asarray(frame).max(axis=2) > 100
        left, right = bright.copy(), bright.copy()
        left[:, 160:], right[:, :160] = False, False
        found.append([left.astype(np.float32), right.astype(np.float32)] if gap else [bright.astype(np.float32)])
    followed = vp.follow(frames, found, 1, 12.0)
    assert followed.kinds[2] in ("merged", "lost") and followed.colours.trust < 0.2
    mine = followed.shapes[2][0]
    assert mine[:, :160].sum() > 0.9 * (50 * 130 + 26 * 30) and mine[:, 166:].sum() < 0.1 * (50 * 130 + 26 * 30)


def test_a_person_stuck_to_someone_too_long_is_refused_with_the_time():
    frames = [two_people_frame(gap=60)] * 6 + [two_people_frame(gap=0)] * 10
    found = colour_finder(frames)
    for number in range(6, 16):
        found[number] = [np.maximum.reduce(found[number])]
    with pytest.raises(VideoProblem, match=r"too close to someone else to tell them apart, from 0\.5 s into the part "
                                           r"for over 0\.5 s\. Pick a part where they stand apart more"):
        vp.follow(frames, found, 1, 12.0)
    short = vp.follow(frames[:12], found[:12], 1, 12.0)                 # half a second of it is bridged
    assert short.kinds.count("merged") == 6


def test_a_person_who_cannot_be_found_is_filled_in_for_a_moment_then_refused():
    frames = [two_people_frame()] * 16
    found = colour_finder(frames)
    gone = [[mask for mask in one if (mask > 0.5)[:, 200:].any()] for one in found]      # only the orange one is found
    blink = found[:5] + gone[5:7] + found[7:]
    followed = vp.follow(frames, blink, 1, 12.0)
    assert followed.kinds[5:7] == ["lost", "lost"] and followed.kinds.count("good") == 14
    mine, theirs = followed.shapes[5]
    assert mine[70:200, 55:105].all() and not (mine & theirs).any()                      # roughly where they were
    with pytest.raises(VideoProblem, match=r"The person you picked could not be found from 0\.4 s into the part"):
        vp.follow(frames, found[:5] + gone[5:], 1, 12.0)
    with pytest.raises(VideoProblem, match="Person 3 was picked"):
        vp.follow(frames, found, 3, 12.0)


def test_someone_new_walking_in_is_never_taken_for_the_person():
    frames = [two_people_frame()] * 4
    found = colour_finder(frames)
    found[2] = [mask for mask in found[2] if (mask > 0.5)[:, :160].any()]                # the orange one goes unseen for a frame
    followed = vp.follow(frames, found, 1, 12.0)
    assert followed.kinds == ["good"] * 4
    assert not followed.shapes[3][0][:, 200:].any() and followed.shapes[3][1][:, 200:].any()


# ----------------------------------------------------------------------------- the cut-out

def test_somebody_walking_in_later_counts_once_they_stay_a_moment():
    one, two = shape((240, 320), (40, 200, 50, 100)), shape((240, 320), (40, 200, 220, 270))
    alone, both = [one.astype(np.float32)], [two.astype(np.float32), one.astype(np.float32)]
    assert vp.joined_at([alone] * 8 + [both] * 6, 12) == 8
    assert vp.joined_at([alone] * 4 + [both] * 2 + [alone] * 4, 12) is None               # two frames: the finder's slip
    assert vp.joined_at([alone] * 9, 12) is None and vp.joined_at([], 12) is None
    assert vp.joined_at([both] * 9, 12) is None                                           # that is a pick, asked for earlier
    assert vp.joined_at([[]] + [both] * 9, 12) is None                                    # it started with nobody


def test_someone_new_who_arrives_touching_the_person_is_not_taken_for_part_of_them():
    """Seen on a real film: the newcomer's arm already lay on the person when they were first found."""
    frames = [two_people_frame(gap=0)] * 9
    person, new = shape((240, 320), (40, 200, 110, 160)), shape((240, 320), (40, 200, 160, 210))
    reaching = new | shape((240, 320), (90, 100, 150, 160))
    found = [[person.astype(np.float32)]] * 4 + [[(person & ~reaching).astype(np.float32), reaching.astype(np.float32)]] * 5
    followed = vp.follow(frames, found, 1, 12)
    for mine, theirs in followed.shapes[4:]:
        assert not (mine & new).any() and (theirs & new).sum() == new.sum()


def test_a_leg_the_finder_split_off_is_still_the_person_s():
    body, leg = shape((240, 320), (40, 150, 110, 160)), shape((240, 320), (150, 200, 110, 130))
    whole = (body | leg).astype(np.float32)
    found = [[whole]] * 3 + [[body.astype(np.float32), leg.astype(np.float32)]] * 2
    followed = vp.follow([two_people_frame(gap=0)] * 5, found, 1, 12)
    assert (followed.shapes[-1][0] & leg).sum() == leg.sum() and not followed.shapes[-1][1].any()


def test_the_cut_out_shows_only_the_person_and_keeps_the_remover_s_edge():
    frame = two_people_frame()
    mine, theirs = vp.people_in(colour_finder([frame])[0])
    tight = vp._core(mine, 1)                                           # the finder's shape, a little inside the true edge
    cut = vp.cut_person(bright_cut(frame), tight, theirs)
    alpha = np.asarray(cut.getchannel("A"))
    assert cut.mode == "RGBA" and cut.size == frame.size
    assert (alpha[mine] == 255).all() and not alpha[~mine].any()        # the true edge, from the remover; nobody else
    other = np.asarray(vp.cut_person(bright_cut(frame), theirs, mine).getchannel("A"))
    assert (other[theirs] == 255).all() and not other[~theirs].any()


def test_what_the_person_holds_is_left_out_in_every_frame_alike():
    frame = two_people_frame(sword=True)
    mine, _ = vp.people_in(colour_finder([frame])[0])
    stick = shape((240, 320), (10, 40, 96, 99))
    assert (mine & stick).sum() == 90                                   # the finder gave it the blade
    trimmed = vp.without_sticks(mine)
    assert not (trimmed & shape((240, 320), (10, 30, 0, 320))).any() and trimmed[70:200, 55:100].all()
    followed = vp.follow([frame] * 3, colour_finder([frame] * 3), 1, 12.0)
    for cut in vp.cut_people([bright_cut(frame)] * 3, followed):
        alpha = np.asarray(cut.getchannel("A"))
        assert not alpha[10:30].any() and alpha[70:200, 55:100].all() and alpha[40:70, 64:86].all()


def test_a_shoe_the_finder_missed_is_kept_but_a_piece_that_was_not_there_a_moment_ago_is_not():
    frame = two_people_frame()
    whole, theirs = vp.people_in(colour_finder([frame])[0])
    mine = whole.copy()
    mine[170:] = False                                                  # the finder left the feet out
    colours = vp.Colours()
    colours.learn(vp.Colours.keys(np.asarray(frame)), mine, theirs)
    cleared = bright_cut(frame)
    first = vp.cut_person(cleared, mine, theirs, colours)
    assert np.asarray(first.getchannel("A"))[whole].all()               # joined on, the person's colour, thick: kept
    assert np.asarray(vp.cut_person(cleared, mine, theirs, colours, before=first).getchannel("A"))[whole].all()
    empty = Image.new("RGBA", frame.size)
    again = np.asarray(vp.cut_person(cleared, mine, theirs, colours, before=empty).getchannel("A"))
    assert not again[185:].any() and again[70:165, 55:100].all()        # it was not there in the frame before
    assert not np.asarray(vp.cut_person(cleared, mine, theirs).getchannel("A"))[185:].any()   # no colours known: only the shape


def test_a_frame_where_the_person_was_not_found_takes_the_remover_s_shape_around_where_they_were():
    frame = two_people_frame()
    mine, theirs = vp.people_in(colour_finder([frame])[0])
    around = vp._grown(mine, 12) & ~vp._grown(theirs, 4)
    alpha = np.asarray(vp.cut_person(bright_cut(frame), around, theirs, sure=False).getchannel("A"))
    assert (alpha[mine] == 255).all() and not alpha[~mine].any()


def test_a_person_the_remover_dropped_is_cut_by_their_own_shape():
    frame = two_people_frame()
    mine, theirs = vp.people_in(colour_finder([frame])[0])
    nothing = Image.merge("RGBA", (*frame.split(), Image.new("L", frame.size, 0)))
    alpha = np.asarray(vp.cut_person(nothing, mine, theirs).getchannel("A"))
    assert alpha[vp._core(mine, 1)].min() == 255 and alpha[mine].min() > 200 and not alpha[theirs].any()


def test_one_picture_is_cut_to_one_person_for_from_a_video():
    frame = two_people_frame()
    people = vp.people_in(colour_finder([frame])[0])
    alpha = np.asarray(vp.cut_one(bright_cut(frame), people, 2).getchannel("A"))
    assert alpha[people[1]].all() and not alpha[people[0]].any()


@pytest.mark.skipif(sys.platform != "darwin", reason="the real people finder is part of macOS")
def test_the_real_finder_answers_for_every_picture_on_a_mac():
    found = vp.find_people([Image.new("RGB", (160, 120), (90, 90, 90))] * 2, run=vp.run_finder)
    if found is None:
        pytest.skip("this Mac's Vision did not answer (macOS older than 14?)")
    assert len(found) == 2 and all(mask.shape == (120, 160) for masks in found for mask in masks)
