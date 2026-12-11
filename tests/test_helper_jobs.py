"""The Mac's book of helpers and their jobs (image_to_3dlab/helper_jobs.py), on a clock the
test moves by hand: nothing here waits."""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

from image_to_3dlab import helper_auth, helper_jobs
from image_to_3dlab.helper_jobs import Board, Busy, Gone

OPTIONS = {"prompt": "a red barrel", "negative_prompt": "", "width": 1024, "height": 1024, "steps": 4,
           "cfg_scale": 1.0, "sampler": "euler", "seed": 42}


class Clock:
    def __init__(self, at: float = 1_800_000_000.0):
        self.at = at

    def __call__(self) -> float:
        return self.at

    def pass_(self, seconds: float) -> None:
        self.at += seconds


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(out, "PNG")
    return out.getvalue()


def claim_of(data: bytes) -> dict:
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def board(tmp_path, clock):
    return Board(tmp_path / ".helpers.json", now=clock)


def paired(board, name="Den PC", engines=("flux", "test")) -> str:
    public, _key = board.add()
    board.pair(public["id"], pair=True, name=name, platform="nvidia", system="windows", engines=list(engines))
    return public["id"]


def running(board, helper) -> helper_jobs.HelperJob:
    job = board.offer(helper, "flux", OPTIONS)
    assert board.claim(helper)["id"] == job.id
    board.progress(helper, job.id, 0, 0)
    return job


def finish_picture(board, helper, job) -> None:
    picture, record = png(), b'{"kind": "generated-image"}'
    board.result(helper, job.id, "picture", picture)
    board.result(helper, job.id, "record", record)
    board.finish(helper, job.id, {"ok": True, "seconds": 7.5,
                                  "results": {"picture": claim_of(picture), "record": claim_of(record)}})


# --------------------------------------------------------------------------- helpers and keys
def test_adding_a_helper_gives_its_key_once_and_never_lists_it(board):
    public, key = board.add("Den PC")
    assert len(key) == 26 and public["id"] == helper_auth.helper_id(key)
    assert public["state"] == "waiting" and public["paired"] is False
    assert board.key_for(public["id"]) == key
    assert key not in json.dumps(board.listing())
    assert "key" not in board.listing()[0]


def test_the_keys_file_is_private_and_survives_a_restart(board, tmp_path, clock):
    helper = paired(board)
    key = board.key_for(helper)
    board.set_listen(True)
    path = tmp_path / ".helpers.json"
    if sys.platform != "win32":
        assert path.stat().st_mode & 0o077 == 0, "readable by its owner only"
    assert path.name.startswith("."), "a dotfile: the studio never serves those"
    assert not list(tmp_path.glob("*.tmp"))
    again = Board(path, now=clock)
    assert again.listen is True and again.key_for(helper) == key
    listed = again.listing()[0]
    assert listed["name"] == "Den PC" and listed["platform"] == "nvidia" and listed["system"] == "windows"
    assert listed["state"] == "away", "not heard from since the restart"


def test_a_damaged_keys_file_means_pairing_again_not_a_crash(tmp_path, clock):
    path = tmp_path / ".helpers.json"
    for text in ("{", "[]", '{"helpers": [{"key": "short"}, {"name": "x"}, 5]}'):
        path.write_text(text, encoding="utf-8")
        assert Board(path, now=clock).listing() == []


def test_a_key_nobody_typed_in_stops_working_after_ten_minutes(board, clock):
    public, _ = board.add()
    clock.pass_(599)
    assert board.key_for(public["id"])
    clock.pass_(2)
    assert board.key_for(public["id"]) is None and board.listing() == []


def test_a_key_pairs_once(board):
    public, _ = board.add()
    with pytest.raises(ValueError, match="not paired"):
        board.pair(public["id"], pair=False, name="x", platform="nvidia", system="windows", engines=[])
    board.pair(public["id"], pair=True, name="Den PC", platform="nvidia", system="windows", engines=["flux"])
    with pytest.raises(ValueError, match="already paired"):
        board.pair(public["id"], pair=True, name="Someone else", platform="nvidia", system="windows", engines=[])
    assert board.listing()[0]["name"] == "Den PC"
    # its later hellos (a restart of the helper) keep the name it was paired under
    board.pair(public["id"], pair=False, name="Renamed", platform="nvidia", system="windows", engines=["flux"])
    assert board.listing()[0]["name"] == "Den PC"


def test_what_a_helper_says_about_itself_is_cleaned(board):
    public, _ = board.add()
    board.pair(public["id"], pair=True, name="<b>Den</b>\n../PC", platform="quantum", system="beos",
               engines=["flux", "qwen", "../x", 7, "flux"])
    listed = board.listing()[0]
    assert listed["name"] == "bDenb..PC" and listed["platform"] == "other" and listed["system"] == "other"
    assert listed["engines"] == ["flux"]


def test_forgetting_a_helper_stops_its_key_at_once_and_ends_its_job(board):
    helper = paired(board)
    job = running(board, helper)
    assert board.forget(helper) is True
    assert board.key_for(helper) is None and board.listing() == []
    assert job.state == "error" and job.error == "Den PC was forgotten. Nothing was saved."
    with pytest.raises(Gone):
        board.progress(helper, job.id, 1, 4)
    assert board.forget(helper) is False


def test_no_more_than_eight_helpers(board):
    for _ in range(8):
        board.add()
    with pytest.raises(ValueError, match="Forget one first"):
        board.add()


# --------------------------------------------------------------------------- offering
def test_a_job_is_only_offered_to_a_helper_that_can_take_it(board, clock):
    waiting, _ = board.add()
    with pytest.raises(ValueError, match="not paired"):
        board.offer(waiting["id"], "flux", OPTIONS)
    with pytest.raises(ValueError, match="not paired"):
        board.offer("0" * 16, "flux", OPTIONS)
    helper = paired(board, engines=("test",))
    with pytest.raises(ValueError, match="Den PC does not have FLUX.2 \\[klein\\] 4B installed. Install it there"):
        board.offer(helper, "flux", OPTIONS)
    clock.pass_(61)
    with pytest.raises(ValueError, match="Den PC is not connected. On that computer, run: lab helper"):
        board.offer(helper, "test", {}, {"file": b"x"})


def test_the_mac_checks_a_job_before_offering_it(board):
    helper = paired(board)
    with pytest.raises(ValueError, match="unknown engine"):
        board.offer(helper, "trellis", OPTIONS)
    with pytest.raises(ValueError, match="unknown option: output"):
        board.offer(helper, "flux", {**OPTIONS, "output": "/tmp/x.png"})
    with pytest.raises(ValueError, match="width"):
        board.offer(helper, "flux", {**OPTIONS, "width": 700})
    with pytest.raises(ValueError, match="takes exactly these files"):
        board.offer(helper, "flux", OPTIONS, {"picture": b"x"})
    assert board.jobs == {}


def test_one_job_per_helper(board):
    helper = paired(board)
    first = board.offer(helper, "flux", OPTIONS)
    with pytest.raises(Busy, match="Den PC is busy with another job."):
        board.offer(helper, "flux", OPTIONS)
    other = paired(board, name="Loft PC")
    assert board.offer(other, "flux", OPTIONS).id != first.id      # another helper is its own queue
    board.cancel(first.id)
    assert board.offer(helper, "flux", OPTIONS).state == "offered"


def test_what_is_offered_is_an_engine_options_and_file_sizes_and_nothing_else(board):
    helper = paired(board)
    job = board.offer(helper, "test", {}, {"file": b"hello"})
    wire = board.claim(helper)
    assert wire == {"id": job.id, "engine": "test", "options": {},
                    "inputs": {"file": {"size": 5, "sha256": hashlib.sha256(b"hello").hexdigest()}}}
    assert board.input(helper, job.id, "file") == b"hello"
    with pytest.raises(ValueError, match="has no input"):
        board.input(helper, job.id, "../.helpers.json")


# --------------------------------------------------------------------------- the words on screen
def test_the_status_line_follows_the_job(board, clock):
    helper = paired(board)
    job = board.offer(helper, "flux", OPTIONS)
    assert board.words(job) == "Waiting for Den PC"
    assert board.claim(helper)["engine"] == "flux"
    assert board.words(job) == "Waiting for Den PC"
    board.progress(helper, job.id, 0, 0)
    assert board.words(job) == "On Den PC: starting"
    board.progress(helper, job.id, 0, 8)
    assert board.words(job) == "On Den PC: starting", "loading its model: no step has been drawn yet"
    board.progress(helper, job.id, 6, 8)
    assert board.words(job) == "On Den PC: step 6 of 8"
    board.result(helper, job.id, "picture", png())
    assert board.words(job) == "Bringing the files back"
    finish_picture(board, helper, job)
    assert job.state == "done" and job.seconds == 7.5 and board.words(job) == "Done"


def test_silence_becomes_not_answering_then_lost(board, clock):
    helper = paired(board)
    job = running(board, helper)
    board.progress(helper, job.id, 2, 8)
    board.heard(helper)
    clock.pass_(59)
    board.tick()
    assert board.words(job) == "On Den PC: step 2 of 8" and board.listing()[0]["state"] == "connected"
    clock.pass_(1)
    board.tick()
    assert board.words(job) == "Den PC stopped answering" and job.state == "running"
    assert board.listing()[0]["state"] == "away"
    board.heard(helper)                                 # it was only a hiccup
    assert board.words(job) == "On Den PC: step 2 of 8"
    clock.pass_(179)
    board.tick()
    assert job.state == "running"
    clock.pass_(1)
    board.tick()
    assert job.state == "lost"
    assert board.words(job) == job.error == "Lost touch with Den PC. Nothing was saved."
    assert job.results == {} and board.listing()[0]["busy"] is False


def test_a_job_nobody_picks_up_is_lost_too(board, clock):
    helper = paired(board)
    job = board.offer(helper, "flux", OPTIONS)
    clock.pass_(60)
    assert board.words(job) == "Den PC stopped answering"
    clock.pass_(120)
    board.tick()
    assert job.state == "lost"


def test_a_late_upload_for_a_lost_job_is_refused(board, clock):
    helper = paired(board)
    job = running(board, helper)
    clock.pass_(180)
    board.tick()
    board.heard(helper)                                 # it comes back, too late
    for call in (lambda: board.result(helper, job.id, "picture", png()),
                 lambda: board.result_limit(helper, job.id, "picture"),
                 lambda: board.progress(helper, job.id, 8, 8),
                 lambda: board.finish(helper, job.id, {"ok": True, "results": {}})):
        with pytest.raises(Gone, match="lost"):
            call()
    assert job.state == "lost" and job.results == {}


def test_cancel_is_final_here_and_reaches_the_helper_in_its_next_answer(board):
    helper = paired(board)
    job = running(board, helper)
    assert board.cancel(job.id) is True
    assert job.state == "cancelled" and board.cancel(job.id) is False
    with pytest.raises(Gone, match="cancelled"):
        board.progress(helper, job.id, 3, 8)            # this refusal is how the helper is told
    with pytest.raises(Gone, match="cancelled"):
        board.result(helper, job.id, "picture", png())  # a late upload
    assert job.results == {}
    assert board.claim(helper) is None                  # and it is not handed out again


def test_a_job_cancelled_before_anyone_took_it_is_never_handed_out(board):
    helper = paired(board)
    job = board.offer(helper, "flux", OPTIONS)
    board.cancel(job.id)
    assert board.claim(helper) is None


# --------------------------------------------------------------------------- handing out
def test_a_job_whose_answer_was_lost_on_the_way_is_handed_out_again(board):
    helper = paired(board)
    job = board.offer(helper, "flux", OPTIONS)
    assert board.claim(helper)["id"] == job.id          # this answer never reached the helper
    assert board.claim(helper)["id"] == job.id          # so it asks again, and gets the same job
    assert job.state == "handed"


def test_a_helper_that_asks_for_work_mid_job_dropped_it_and_it_is_not_rerun(board):
    """It only asks when idle. Asking with a job under way means it restarted: the job is
    lost and the studio asks, rather than the job quietly starting over."""
    helper = paired(board)
    job = running(board, helper)
    assert board.claim(helper) is None
    assert job.state == "lost" and job.error == "Lost touch with Den PC. Nothing was saved."


def test_another_helper_cannot_touch_a_job(board):
    helper, other = paired(board), paired(board, name="Loft PC")
    job = running(board, helper)
    for call in (lambda: board.progress(other, job.id, 1, 4), lambda: board.input(other, job.id, "file"),
                 lambda: board.result(other, job.id, "picture", png()), lambda: board.finish(other, job.id, {"ok": True}),
                 lambda: board.progress(helper, "f" * 32, 1, 4)):
        with pytest.raises(Gone, match="unknown"):
            call()
    assert job.state == "running" and job.results == {}


def test_asking_for_work_waits_until_there_is_some(board):
    helper = paired(board)
    assert board.claim(helper, wait_seconds=0) is None
    job = board.offer(helper, "flux", OPTIONS)
    assert board.claim(helper, wait_seconds=30)["id"] == job.id     # already there: answers at once


def test_closing_the_door_sends_a_held_call_home(board):
    import threading

    helper = paired(board)
    answers = []
    held = threading.Thread(target=lambda: answers.append(board.claim(helper, wait_seconds=30)))
    held.start()
    while not board.cond._waiters:                      # until it is really waiting (no sleep)
        pass
    board.wake()
    held.join(5)
    assert answers == [None]


# --------------------------------------------------------------------------- results
def test_results_go_into_the_engines_own_slots_only(board):
    helper = paired(board)
    job = running(board, helper)
    assert board.result_limit(helper, job.id, "picture") == 64 * 1024 * 1024
    assert board.result_limit(helper, job.id, "record") == 256 * 1024
    for slot in ("file", "picture.png", "../../etc/passwd", "output/models/x.glb", ""):
        with pytest.raises(ValueError, match="has no result"):
            board.result_limit(helper, job.id, slot)
        with pytest.raises(ValueError, match="has no result"):
            board.result(helper, job.id, slot, png())
    assert job.results == {}


def test_a_result_that_is_not_what_its_slot_says_is_refused(board):
    helper = paired(board)
    job = running(board, helper)
    with pytest.raises(ValueError, match="not a picture that opens"):
        board.result(helper, job.id, "picture", b"MZ not a picture")
    with pytest.raises(ValueError, match="record"):
        board.result(helper, job.id, "record", b"[]")
    with pytest.raises(ValueError, match="larger than"):
        board.result(helper, job.id, "record", b'{"a": "' + b"x" * (256 * 1024) + b'"}')
    assert job.results == {} and job.state == "running"


@pytest.mark.parametrize("change", [
    lambda r: r["results"]["picture"].update(sha256="0" * 64),          # a hash that does not match
    lambda r: r["results"]["picture"].update(size=1),
    lambda r: r["results"].pop("record"),                               # a file short
    lambda r: r["results"].update(extra={"size": 1, "sha256": "0" * 64}),
    lambda r: r.update(results="all of them"),
    lambda r: r["results"].update(picture="x"),
])
def test_a_finish_that_does_not_match_what_arrived_saves_nothing(board, change):
    helper = paired(board)
    job = running(board, helper)
    picture, record = png(), b'{"kind": "generated-image"}'
    board.result(helper, job.id, "picture", picture)
    board.result(helper, job.id, "record", record)
    report = {"ok": True, "results": {"picture": claim_of(picture), "record": claim_of(record)}}
    change(report)
    board.finish(helper, job.id, report)
    assert job.state == "error" and job.results == {}
    assert job.error == "The files from Den PC did not arrive whole. Nothing was saved."


def test_a_finish_with_a_file_missing_saves_nothing(board):
    helper = paired(board)
    job = running(board, helper)
    picture = png()
    board.result(helper, job.id, "picture", picture)
    board.finish(helper, job.id, {"ok": True, "results": {"picture": claim_of(picture)}})
    assert job.state == "error" and "did not arrive whole" in job.error


def test_the_helpers_own_error_is_shown_as_one_safe_line(board):
    helper = paired(board)
    job = running(board, helper)
    board.finish(helper, job.id, {"ok": False, "error": "sd-cli exited with code 1:\n\x1b[31mout of memory" + "!" * 900})
    assert job.state == "error"
    assert job.error.startswith("Den PC could not do it: sd-cli exited with code 1: [31mout of memory!")
    assert "\n" not in job.error and len(job.error) < 340
    job = running(board, helper)
    board.finish(helper, job.id, "nonsense")
    assert job.error == "Den PC could not do it: It did not say why."


def test_a_finished_job_takes_nothing_more(board):
    helper = paired(board)
    job = running(board, helper)
    finish_picture(board, helper, job)
    kept = dict(job.results)
    with pytest.raises(Gone, match="done"):
        board.result(helper, job.id, "picture", png())
    assert job.results == kept and set(kept) == {"picture", "record"}


def test_results_are_handed_over_once_and_old_jobs_are_forgotten(board):
    helper = paired(board)
    job = running(board, helper)
    finish_picture(board, helper, job)
    assert set(board.collect(job)) == {"picture", "record"}
    assert board.collect(job) == {} and job.results == {}, "no second copy stays in memory"
    for _ in range(30):
        ended = running(board, helper)
        board.cancel(ended.id)
    assert len(board.jobs) <= helper_jobs.KEPT_JOBS + 1 and job.id not in board.jobs
    with pytest.raises(Gone, match="unknown"):
        board.progress(helper, job.id, 1, 4)            # a call for one long gone is still refused


def test_odd_progress_numbers_are_ignored_not_shown(board):
    helper = paired(board)
    job = running(board, helper)
    board.progress(helper, job.id, 2, 8)
    for step, total in ((9, 8), (-1, 8), ("3", 8), (True, 8), (1, 10 ** 9), (None, None)):
        board.progress(helper, job.id, step, total)
        assert (job.step, job.total) == (2, 8)


def test_the_modules_limits_are_the_agreed_ones():
    assert (helper_jobs.NOT_ANSWERING_SECONDS, helper_jobs.LOST_SECONDS) == (60, 180)
    assert Path(helper_jobs.__file__).name == "helper_jobs.py"
