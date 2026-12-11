"""The rules a helper job is checked against on both computers (image_to_3dlab/helper_engines.py)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

from image_to_3dlab import helper_engines as he

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "viewer"))
import image_api

JOB = "ab" * 16
SHA = "0" * 64


def picture_options(**changed) -> dict:
    return {"prompt": "a red barrel", **image_api.clean_settings({}, image_api.FLUX), **changed}


def job(**changed) -> dict:
    return {"id": JOB, "engine": "flux", "options": picture_options(), "inputs": {}, **changed}


def png(size=(8, 8), fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(out, fmt)
    return out.getvalue()


def test_the_wire_rules_match_the_picture_makers_own():
    assert he.PICTURE_SAMPLERS == image_api.SAMPLERS
    assert (he.PICTURE_SIZE_STEP, he.PICTURE_MIN_SIZE, he.PICTURE_MAX_SIZE) == (
        image_api.SIZE_STEP, image_api.MIN_SIZE, image_api.MAX_SIZE)
    assert he.PICTURE_MAX_STEPS == image_api.MAX_STEPS and he.PICTURE_MAX_PROMPT == image_api.MAX_PROMPT
    assert he.PICTURE_MAX_SIDE == image_api.MAX_PICTURE_SIDE
    for engine_id in ("flux", "flux-light"):
        assert he.ENGINES[engine_id].label == image_api.ENGINES[engine_id].label
    assert "qwen" not in he.ENGINES                     # research licence: not in this slice


@pytest.mark.parametrize("engine", [image_api.FLUX, image_api.FLUX_LIGHT])
@pytest.mark.parametrize("raw", [{}, {"width": 700, "height": 513, "steps": 99, "seed": "7", "cfg_scale": "3"},
                                 {"sampler": "nope", "negative_prompt": "blurry"}])
def test_whatever_the_picture_maker_cleans_passes_unchanged(engine, raw):
    options = {"prompt": "a red barrel", **image_api.clean_settings(raw, engine, picture_only=True)}
    assert he.check_picture(options) == options
    assert he.check_picture(json.loads(json.dumps(options))) == options        # and after the trip


def test_a_good_job_comes_back_rebuilt_from_checked_values():
    assert he.check_job(job()) == job()
    assert he.check_job(job(engine="test", options={}, inputs={"file": {"size": 10, "sha256": SHA}}))["engine"] == "test"


@pytest.mark.parametrize("engine", ["", "qwen", "trellis", "../flux", "flux\n", None, 3, ["flux"], {"id": "flux"}])
def test_an_unknown_engine_is_refused(engine):
    with pytest.raises(ValueError, match="unknown engine"):
        he.check_job(job(engine=engine))


def test_an_engine_off_this_computers_own_list_is_refused():
    assert he.check_job(job(), allowed={"flux"})["engine"] == "flux"
    with pytest.raises(ValueError, match="not allowed on this computer"):
        he.check_job(job(), allowed={"test"})
    with pytest.raises(ValueError, match="not allowed on this computer"):
        he.check_job(job(), allowed=set())


@pytest.mark.parametrize("extra", ["binary", "output", "o", "command", "args", "engine", "diffusion_model", "__class__"])
def test_an_unknown_option_is_refused_not_ignored(extra):
    with pytest.raises(ValueError, match=f"unknown option: {extra}"):
        he.check_job(job(options=picture_options(**{extra: "/tmp/x"})))


def test_a_missing_option_is_refused():
    options = picture_options()
    del options["seed"]
    with pytest.raises(ValueError, match="missing option: seed"):
        he.check_picture(options)


@pytest.mark.parametrize("name, value", [
    ("width", 255), ("width", 1537), ("width", 700), ("height", "1024"), ("height", 1024.0), ("width", True),
    ("steps", 0), ("steps", 51), ("steps", "4"), ("cfg_scale", -1), ("cfg_scale", 20.5), ("cfg_scale", "1"),
    ("cfg_scale", float("nan")), ("sampler", "euler; rm -rf"), ("sampler", ["euler"]), ("seed", 2 ** 70), ("seed", 1.5),
    ("prompt", ""), ("prompt", "   "), ("prompt", "x" * 2001), ("prompt", 7), ("prompt", ["a"]),
    ("prompt", "a\x00b"), ("prompt", "a\x1bb"), ("negative_prompt", None), ("negative_prompt", "x" * 2001),
])
def test_a_value_the_picture_maker_would_not_send_is_refused(name, value):
    with pytest.raises(ValueError):
        he.check_picture(picture_options(**{name: value}))


def test_a_prompt_that_looks_like_a_flag_or_a_path_is_only_ever_a_prompt():
    """Words are words: nothing is read out of them, so these are fine to draw."""
    for words in ("--output /etc/passwd", "-o ../../x.png", "$(reboot)", "C:\\Windows\\System32", "a; b && c | d"):
        assert he.check_picture(picture_options(prompt=words))["prompt"] == words


@pytest.mark.parametrize("bad", [
    {"id": "../x", "engine": "flux", "options": {}, "inputs": {}}, "flux", None, [],
    {"id": JOB, "engine": "flux", "options": {}}, {"id": JOB, "engine": "flux", "options": {}, "inputs": {}, "command": "x"},
    {"id": JOB.upper(), "engine": "test", "options": {}, "inputs": {}}, {"id": 5, "engine": "test", "options": {}, "inputs": {}},
])
def test_a_job_of_the_wrong_shape_is_refused(bad):
    with pytest.raises(ValueError):
        he.check_job(bad)


@pytest.mark.parametrize("inputs", [
    {}, {"file": {"size": 10}}, {"file": {"size": 10, "sha256": SHA, "path": "/etc/passwd"}},
    {"file": {"size": 10, "sha256": SHA, "name": "x.png"}}, {"file": {"size": -1, "sha256": SHA}},
    {"file": {"size": he.MIB + 1, "sha256": SHA}}, {"file": {"size": 10, "sha256": "zz"}},
    {"file": {"size": "10", "sha256": SHA}}, {"file": {"size": 10, "sha256": SHA}, "../other": {"size": 1, "sha256": SHA}},
    {"FILE": {"size": 10, "sha256": SHA}}, None, "file",
])
def test_input_files_are_the_engines_own_slots_and_nothing_else(inputs):
    with pytest.raises(ValueError):
        he.check_job(job(engine="test", options={}, inputs=inputs))


def test_a_picture_job_takes_no_files():
    with pytest.raises(ValueError, match="takes exactly these files: none"):
        he.check_job(job(inputs={"picture": {"size": 1, "sha256": SHA}}))


def test_slots_are_looked_up_by_the_engines_own_names_only():
    flux = he.ENGINES["flux"]
    assert flux.slot("picture", result=True).kind == "png" and flux.slot("record", result=True).kind == "json"
    for name in ("picture.png", "../picture", "file", ""):
        with pytest.raises(ValueError, match="has no result"):
            flux.slot(name, result=True)
    with pytest.raises(ValueError, match="has no input"):
        flux.slot("picture", result=False)


# --------------------------------------------------------------------------- what comes back
def test_a_picture_must_be_a_png_that_opens():
    slot = he.ENGINES["flux"].slot("picture", result=True)
    he.check_content(slot, png())
    with pytest.raises(ValueError, match="not a PNG"):
        he.check_content(slot, png(fmt="JPEG"))
    for broken in (b"", b"not a picture", png()[:40], b"<svg></svg>", b"MZ\x90\x00"):
        with pytest.raises(ValueError, match="not a picture that opens"):
            he.check_content(slot, broken)


def test_a_picture_too_large_to_decode_safely_is_refused():
    slot = he.ENGINES["flux"].slot("picture", result=True)
    with pytest.raises(ValueError, match="4096 pixels"):
        he.check_content(slot, png(size=(4097, 4)))


def test_a_file_over_its_slots_limit_is_refused():
    with pytest.raises(ValueError, match="larger than"):
        he.check_content(he.Slot("record", "json", 8), b'{"a": "0123456789"}')


def test_a_record_must_be_a_json_object():
    slot = he.ENGINES["flux"].slot("record", result=True)
    he.check_content(slot, b'{"kind": "generated-image"}')
    for bad in (b"[1, 2]", b'"text"', b"{", b"\xff\xfe"):
        with pytest.raises(ValueError, match="record"):
            he.check_content(slot, bad)


# --------------------------------------------------------------------------- what a helper says about itself
def test_a_helpers_name_is_made_safe_to_show():
    assert he.plain_name("  Den   PC ") == "Den PC"
    assert he.plain_name("<img src=x onerror=1>") == "img src=x onerror=1"
    assert he.plain_name("..\\..\\x/y") == "....xy"
    assert he.plain_name("a\x00b\nc\x1b[31m") == "abc[31m"
    assert len(he.plain_name("x" * 500)) == 40
    assert he.plain_name("", "this PC") == "this PC" and he.plain_name(None) == "helper"


def test_platform_and_system_come_from_fixed_lists():
    assert he.one_of("nvidia", he.PLATFORMS) == "nvidia" and he.one_of("windows", he.SYSTEMS) == "windows"
    for odd in ("NVIDIA", "<b>", "", None, 3, ["nvidia"]):
        assert he.one_of(odd, he.PLATFORMS) == "other"
