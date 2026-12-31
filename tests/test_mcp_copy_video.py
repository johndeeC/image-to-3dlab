"""The agent tools for Copy a video (image_to_3dlab/mcp_server.py), against the real studio
handler over HTTP with the stand-in engine: same words as the studio, the licence said before
anything runs, and nothing ever downloaded."""

from __future__ import annotations

import pytest
from test_viewer_copy_video_endpoints import (  # noqa: F401  (the fixture)
    LIMIT,
    MODEL,
    studio,
)
from video_fixtures import (
    blob_video,
    colour_finder,
    drawn_joints,
    hands_video,
    two_people_video,
)

from image_to_3dlab import mcp_server as ms

pytest.importorskip("requests")


@pytest.fixture
def agent(studio):  # noqa: F811
    client = ms.Studio(f"http://127.0.0.1:{studio.server_port}", start=lambda: pytest.fail("tried to start a studio"))
    client.httpd = studio
    return client


def knight(agent) -> str:
    return agent.get("api/assets")["assets"][0]["id"]


def test_add_video_brings_it_in_says_the_part_the_estimate_and_the_limit(agent, tmp_path):
    video = blob_video(tmp_path / "Kangaroo Hop.mp4", seconds=3)
    out = ms.add_video(agent, video_path=str(video), start=0.5)
    assert out["video"].startswith("videos/uploads/kangaroo-hop__") and out["video_seconds"] == 3.0
    assert (out["start"], out["seconds"], out["frames"]) == (0.5, 2.5, 31) and out["estimate"].startswith("About ")
    assert out["tell_user"].startswith(LIMIT) and "anything made from it" in out["tell_user"]
    assert "copy_video(asset_id" in out["next"] and "`video` box" in out["next"]
    notes = tmp_path / "notes.mp4"
    notes.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 80)
    with pytest.raises(ms.StudioError, match="not a video we can read"):
        ms.add_video(agent, video_path=str(notes))
    short = blob_video(tmp_path / "short.mp4", seconds=1)
    with pytest.raises(ms.StudioError, match="The shortest part Copy a video takes is 1.5 s"):
        ms.add_video(agent, video_path=str(short))
    with pytest.raises(ms.StudioError, match="Give video_path"):
        ms.add_video(agent, video_path="")


def test_copy_video_says_the_limit_and_the_estimate_first_and_starts_nothing_without_a_yes(agent, tmp_path):
    video = ms.add_video(agent, video_path=str(blob_video(tmp_path / "hop.mp4", seconds=3)))["video"]
    out = ms.copy_video(agent, asset_id=knight(agent), video=video, seconds=2)
    assert "job_id" not in out and "Nothing has run" in out["to_start"] and "confirm=true" in out["to_start"]
    assert out["tell_user"].startswith(LIMIT) and out["estimate"].startswith("About ") and out["frames"] == 25
    assert out["model"] == f"output/{MODEL}" and "standing like the subject in the first frame" in out["model_must"]
    assert not agent.httpd.manager.busy() and not (agent.httpd.output / "animate").exists()


def test_copy_video_runs_on_a_yes_and_the_status_says_the_licence_again(agent, tmp_path):
    asset = knight(agent)
    started = ms.copy_video(agent, asset_id=asset, video_path=str(blob_video(tmp_path / "hop.mp4", seconds=3)),
                            seconds=2, seed=3, confirm=True)
    assert len(started["job_id"]) == 32 and started["seed"] == 3 and "copy_video_status" in started["next"]
    out = ms.copy_video_status(agent, job_id=started["job_id"], wait_seconds=50, sleep=lambda s: __import__("time").sleep(0.05))
    assert out["status"] == "done" and out["percent"] == 100, out
    assert out["made"]["file"].startswith("output/animate/") and out["made"]["move"] == "hop" and out["made"]["joints"] == 9
    assert out["tell_user"].startswith(LIMIT) and "ready-made moves cannot be played on it" in out["next"]
    assert len(out["asset_id"]) == 12
    listed = ms.list_assets(agent)["assets"]
    assert any(a["id"] == out["asset_id"] and a["moves"] == ["hop"] and a["use_limit"] == LIMIT for a in listed)
    # the record says an agent asked
    import json
    record = json.loads((agent.httpd.output / out["made"]["file"].removeprefix("output/")).with_suffix(".provenance.json").read_text())
    assert record["tool"] == "agent: copy_video" and record["classification"] == "research-only"
    info = ms.model_info(agent, asset_id=out["asset_id"])
    assert info["use_limit"] == LIMIT


def test_a_missing_engine_points_at_setup_and_downloads_nothing(agent, tmp_path, monkeypatch):
    import actionmesh_api
    video = ms.add_video(agent, video_path=str(blob_video(tmp_path / "hop.mp4", seconds=3)))["video"]
    monkeypatch.setattr(actionmesh_api, "missing", lambda engine=None, hub=None: ["the motion model (ActionMesh V2) (4.25 GB)"])
    with pytest.raises(ms.StudioError) as refused:
        ms.copy_video(agent, asset_id=knight(agent), video=video, confirm=True)
    said = str(refused.value)
    assert "not set up yet" in said and "5.35 GB" in said and 'install_backend("copy-video")' in said
    assert "asks the user first" in said and not (agent.httpd.output / "animate").exists()


def test_what_cannot_work_is_refused_in_the_studio_s_words(agent, tmp_path):
    video = ms.add_video(agent, video_path=str(blob_video(tmp_path / "hop.mp4", seconds=3)))["video"]
    with pytest.raises(ms.StudioError, match="copies from 1.5 to 10 seconds"):
        ms.copy_video(agent, asset_id=knight(agent), video=video, seconds=30)
    with pytest.raises(ms.StudioError, match="No asset with id"):
        ms.copy_video(agent, asset_id="000000000000", video=video)
    with pytest.raises(ms.StudioError, match="Give video_path"):
        ms.copy_video(agent, asset_id=knight(agent))
    with pytest.raises(ms.StudioError, match='use is "finished"'):
        ms.copy_video(agent, asset_id=knight(agent), video=video, use="rigged")
    with pytest.raises(ms.StudioError, match="32-character id"):
        ms.copy_video_status(agent, job_id="../../etc")


def test_the_install_tool_names_the_download_and_the_limit_before_any_yes(agent):
    out = ms.install_backend(agent, backend_id="copy-video")
    if "already_installed" in out:
        pytest.skip("the engine is installed on this machine")
    if "to_start" not in out:
        pytest.fail(str(out))
    assert out["caveat"] == LIMIT and "FAIR Noncommercial Research License" in out["licence"]
    assert "Nothing has been downloaded" in out["to_start"] and out["total_size"]


def test_the_tools_are_registered_and_their_words_say_the_limit():
    pytest.importorskip("mcp")
    import asyncio

    server = ms.build_server(ms.Studio("http://127.0.0.1:8777", http=object(), start=lambda: None))
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    for name in ("add_video", "copy_video", "copy_video_status"):
        assert "research and learning use only, never for money" in " ".join(tools[name].description.split()).lower(), name
    said = " ".join(tools["copy_video"].description.split())
    assert "Without confirm" in said and "downloads nothing" in said and "standing like" in said
    assert "Copy a video" in ms.INSTRUCTIONS and "never for money" in " ".join(ms.INSTRUCTIONS.split())
    assert "ask the user which one, and pass `person`" in " ".join(ms.INSTRUCTIONS.split())
    for name in ("add_video", "copy_video"):
        words = " ".join(tools[name].description.split())
        assert "two or more people" in words and "never pick for them" in words and "person" in tools[name].model_dump()["input_schema"]["properties"]


def test_an_agent_is_told_who_is_in_the_video_and_must_ask_the_user(agent, tmp_path, monkeypatch):
    import actionmesh_api

    monkeypatch.setattr(actionmesh_api, "find_people", colour_finder)
    video = two_people_video(tmp_path / "Two fighters.mp4")
    out = ms.add_video(agent, video_path=str(video))
    assert out["people"] == [{"number": 1, "where": "on the left", "box": out["people"][0]["box"]},
                             {"number": 2, "where": "on the right", "box": out["people"][1]["box"]}]
    assert "picture" not in out["people"][0] and out["person"] is None
    assert out["ask_user"].startswith("There are 2 people in the picture: 1 on the left, 2 on the right.")
    assert "ask which one to copy; never pick for them" in out["ask_user"]
    asked = ms.copy_video(agent, asset_id=knight(agent), video=out["video"], seconds=2)
    assert "ask_user" in asked and "job_id" not in asked
    with pytest.raises(ms.StudioError, match="Pick which one to copy"):            # a yes without a pick starts nothing
        ms.copy_video(agent, asset_id=knight(agent), video=out["video"], seconds=2, confirm=True)
    picked = ms.copy_video(agent, asset_id=knight(agent), video=out["video"], seconds=2, person=2)
    assert picked["person"] == 2 and "ask_user" not in picked
    started = ms.copy_video(agent, asset_id=knight(agent), video=out["video"], seconds=2, person=2, confirm=True)
    done = ms.copy_video_status(agent, job_id=started["job_id"], wait_seconds=50, sleep=lambda s: __import__("time").sleep(0.05))
    assert done["status"] == "done"
    alone = ms.add_video(agent, video_path=str(blob_video(tmp_path / "hop.mp4", seconds=3)))
    assert "people" not in alone and "ask_user" not in alone                       # one subject: nothing new to say


def test_an_agent_is_offered_a_clear_moment_and_must_ask_before_taking_it(agent, tmp_path, monkeypatch):
    import actionmesh_api

    monkeypatch.setattr(actionmesh_api, "find_people", colour_finder)
    monkeypatch.setattr(actionmesh_api, "find_joints", drawn_joints)
    video = str(hands_video(tmp_path / "Fight.mp4", other="swaps"))
    unpicked = ms.add_video(agent, video_path=video)
    assert "hands" not in unpicked and "clear_moment" not in unpicked              # first, who
    out = ms.add_video(agent, video_path=video, person=1, seconds=2)
    assert out["clear_moment"] == {"pose_at": 2.1} and out["start"] == 0
    assert out["hands"].startswith("A hand overlaps the body at the start") and "never set it for them" in out["hands"]
    # onto a model they already have, the first frame's hands do not matter: nothing is said, nothing looked for
    monkeypatch.setattr(actionmesh_api, "clear_moment", lambda *a, **k: pytest.fail("looked for a clear moment"))
    onto = ms.copy_video(agent, asset_id=knight(agent), video_path=video, person=1, seconds=2)
    assert "hands" not in onto and "clear_moment" not in onto and "pose_at" not in onto and "Nothing has run" in onto["to_start"]
    # a model that stands like another moment: said, and carried into the run
    asked = {"asset_id": knight(agent), "video": out["video"], "person": 1, "seconds": 2, "pose_at": 2.1}
    assert ms.copy_video(agent, **asked)["pose_at"] == 2.1
    started = ms.copy_video(agent, **asked, confirm=True)
    done = ms.copy_video_status(agent, job_id=started["job_id"], wait_seconds=50, sleep=lambda s: __import__("time").sleep(0.05))
    assert done["status"] == "done", done
