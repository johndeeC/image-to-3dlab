"""image_to_3dlab/video_frames.py: a video told by its content, read at one steady rate, and
refused early in plain words when the engine could not follow it. Real MP4s, written by OpenCV."""

from __future__ import annotations

import pytest
from PIL import Image
from video_fixtures import blob_video, bright_cut

from image_to_3dlab import video_frames as vf


def test_a_video_is_told_by_its_first_bytes_never_its_name():
    assert vf.video_kind(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00") == "mp4"
    assert vf.video_kind(b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00") == "mov"
    assert vf.video_kind(b"\x00\x00\x00\x08wide\x00\x00\x00\x00mdat") == "mov"
    assert vf.video_kind(b"\x1a\x45\xdf\xa3\x9fB\x86\x81\x01B\xf7\x81\x01B\x82\x84webm") == "webm"
    assert vf.video_kind(b"\x1a\x45\xdf\xa3\x9fB\x86\x81\x01B\x82\x88matroska") is None
    for other in (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, b"glTF\x02\0\0\0" + b"\0" * 20, b"GIF89a" + b"\0" * 20, b"", b"short"):
        assert vf.video_kind(other) is None


def test_an_upload_is_refused_in_words_before_it_is_kept(tmp_path):
    video = blob_video(tmp_path / "hop.mp4", seconds=1).read_bytes()
    assert vf.check_upload("hop.mp4", video) == "mp4"
    assert vf.check_upload("hop.MOV", video) == "mp4"                    # both are the same kind of file inside
    with pytest.raises(vf.VideoProblem, match="empty"):
        vf.check_upload("hop.mp4", b"")
    with pytest.raises(vf.VideoProblem, match="not a video we can read. Pick an MP4, MOV or WEBM"):
        vf.check_upload("hop.mp4", b"\x89PNG\r\n\x1a\n" + b"\0" * 64)    # a picture renamed
    with pytest.raises(vf.VideoProblem, match="Pick an MP4, MOV or WEBM video"):
        vf.check_upload("hop.avi", video)
    with pytest.raises(vf.VideoProblem, match="says it is WEBM but it is MP4 inside"):
        vf.check_upload("hop.webm", video)
    assert vf.UPLOAD_LIMIT == 200 * 1024 * 1024


def test_too_big_is_refused_by_size(monkeypatch):
    monkeypatch.setattr(vf, "UPLOAD_LIMIT", 10)
    with pytest.raises(vf.VideoProblem, match="over 0 MB"):
        vf.check_upload("hop.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\0" * 20)


def test_probe_counts_what_is_really_there(tmp_path):
    told = vf.probe(blob_video(tmp_path / "hop.mp4", seconds=2, fps=24))
    assert told["frames"] == 49 and told["fps"] == 24 and told["seconds"] == 2.0
    assert (told["width"], told["height"]) == (160, 120)
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
    with pytest.raises(vf.VideoProblem, match="not a video we can read"):
        vf.probe(fake)
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\0" * 200)
    with pytest.raises(vf.VideoProblem, match="could not be opened|no pictures"):
        vf.probe(broken)
    with pytest.raises(vf.VideoProblem, match="could not be read"):
        vf.probe(tmp_path / "missing.mp4")


def test_the_part_is_taken_at_one_steady_rate_so_it_plays_at_true_speed():
    assert vf.frame_count(4, 12) == 49 and vf.frame_count(1.5, 12) == 19
    # a 30-a-second video at 12 a second: the nearest video frame to each moment
    assert vf.source_indexes(0, 0.5, 12, 30) == [0, 2, 5, 8, 10, 12, 15]
    assert vf.source_indexes(1, 0.25, 12, 24) == [24, 26, 28, 30]
    # a slow video (10 a second) hands some frames out twice; the count is still right
    assert vf.source_indexes(0, 0.5, 12, 10) == [0, 1, 2, 2, 3, 4, 5]


def test_frames_are_read_from_the_part_asked_for(tmp_path):
    video = blob_video(tmp_path / "hop.mp4", seconds=3, fps=24)
    frames = vf.read_frames(video, 1.0, 1.5, 12)
    assert len(frames) == 19 and {frame.size for frame in frames} == {(160, 120)} and frames[0].mode == "RGB"
    small = vf.read_frames(video, 0, 1.5, 12, longest=80)
    assert small[0].size == (80, 60)
    assert vf.smaller((4000, 2000)) == (1024, 512) and vf.smaller((100, 50)) == (100, 50)
    slow = vf.read_frames(blob_video(tmp_path / "slow.mp4", seconds=3, fps=10), 0, 1.5, 12)
    assert len(slow) == 19


def test_a_part_past_the_end_says_how_much_is_left(tmp_path):
    video = blob_video(tmp_path / "hop.mp4", seconds=2, fps=24)
    with pytest.raises(vf.VideoProblem, match=r"ends too soon: from 1 s there is 1\.0 s left, and 1\.5 s was asked"):
        vf.read_frames(video, 1.0, 1.5, 12)


def test_frames_are_cut_out_and_progress_is_told(tmp_path):
    frames = vf.read_frames(blob_video(tmp_path / "hop.mp4", seconds=2), 0, 1.5, 12)
    seen = []
    cut = vf.cut_frames(frames, bright_cut, lambda done, total: seen.append((done, total)))
    assert len(cut) == 19 and cut[0].mode == "RGBA" and seen[0] == (1, 19) and seen[-1] == (19, 19)
    facts = vf.subject_facts(cut[0])
    assert 0.05 < facts["cover"] < 0.3 and facts["touching"] == [] and facts["size"] == (160, 120)
    assert vf.check_subject(cut, 12) == []
    paths = vf.save_frames(cut, tmp_path / "frames")
    assert [p.name for p in paths][:2] == ["0000.png", "0001.png"] and len(paths) == 19
    with Image.open(paths[0]) as saved:
        assert saved.mode == "RGBA" and saved.size == (160, 120)


def _cut(tmp_path, **how):
    video = blob_video(tmp_path / "v.mp4", seconds=3, **how)
    return vf.cut_frames(vf.read_frames(video, 0, 2.5, 12), bright_cut)


def test_no_subject_in_a_frame_is_refused_naming_when(tmp_path):
    with pytest.raises(vf.VideoProblem, match=r"No subject was found 1\.[0-9] s into the part"):
        vf.check_subject(_cut(tmp_path, empty_at=1.0), 12)


def test_a_subject_that_leaves_the_picture_is_refused_naming_when_and_where(tmp_path):
    with pytest.raises(vf.VideoProblem, match=r"leaves the picture 1\.[0-9] s into the part \(at the right\)"):
        vf.check_subject(_cut(tmp_path, leaves_at=1.0), 12)


def test_a_subject_cut_off_from_the_start_is_copied_and_said(tmp_path):
    notes = vf.check_subject(_cut(tmp_path, leaves_at=0.0), 12)
    assert len(notes) == 1 and "cut off by the right of the picture from the start" in notes[0]


def test_a_subject_that_fills_the_picture_and_odd_sizes_are_refused():
    full = Image.new("RGBA", (64, 64), (255, 255, 255, 255))
    with pytest.raises(vf.VideoProblem, match="fills the whole picture"):
        vf.check_subject([full] * 3, 12)
    ok = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ok.paste((255, 255, 255, 255), (20, 20, 40, 40))
    with pytest.raises(vf.VideoProblem, match="not all the same size"):
        vf.check_subject([ok, ok.resize((32, 32))], 12)
    with pytest.raises(vf.VideoProblem, match="No pictures"):
        vf.check_subject([], 12)
