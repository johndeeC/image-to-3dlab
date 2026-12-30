"""Save as (scripts/blender_convert.py) on what "Copy a video" makes: a mesh skinned to up to
1,024 loose joints with one move. The real script in the real Blender, as viewer/tool_jobs.py
runs it, then the saved file read back beside the source and measured
(tests/blender_copied_video_scene.py). Skipped where there is no Blender."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from glb_fixtures import copied_video_glb

from image_to_3dlab.blender import find_blender

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import blender_convert as convert

JOINTS, FRAMES, FPS = 1024, 20, 12
# The model is 1.7 m tall and its move carries points up to a metre. Every file type keeps
# 32-bit numbers, good to about a thousandth of a millimetre at that size; measured, the worst
# gap was 0.001 mm (FBX for Unreal, which also goes through centimetres). A hundredth of a
# millimetre leaves room for another Blender and still catches a thinned key, a dropped fourth
# weight or a re-timed frame, each of which shows as a tenth of a millimetre or far more.
TOLERANCE_MM = 0.01


def test_usdz_is_asked_for_the_move_only_when_there_is_one():
    known = {"filepath", "export_textures_mode", "export_animation"}
    assert convert.usd_options(known) == {"export_textures_mode": "NEW"}
    assert convert.usd_options(known, moving=True) == {"export_textures_mode": "NEW", "export_animation": True}
    assert convert.usd_options({"filepath", "export_textures"}, moving=True) == {"export_textures": True}   # a Blender that cannot


def test_the_frames_saved_are_the_moves_own():
    assert convert.move_span([(0.0, 19.0)]) == (0, 19)              # a GLB's move starts at 0; the scene's own frames at 1
    assert convert.move_span([(1.0, 20.0), (0.0, 45.5)]) == (0, 46)
    assert convert.move_span([]) is None and convert.move_span([(3.0, 3.0)]) is None


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    folder = tmp_path_factory.mktemp("copied-video")
    truth = copied_video_glb(folder / "copied.glb", joints=JOINTS, frames=FRAMES, fps=FPS)
    np.savez(folder / "truth.npz", joints=truth["translations"], vertices=truth["expected"])
    return folder, truth


@pytest.mark.skipif(find_blender() is None, reason="needs Blender")
@pytest.mark.parametrize(("name", "ending", "extra"), [("fbx", ".fbx", []), ("fbx_unreal", ".fbx", ["--unreal"]),
                                                       ("usdz", ".usdz", [])])
def test_save_as_keeps_every_joint_and_the_move_of_a_copied_video(source, name, ending, extra):
    folder, truth = source
    blender, glb, saved = str(find_blender()), truth["path"], folder / f"{name}{ending}"
    made = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1",
                           "--python", str(REPO / "scripts" / "blender_convert.py"), "--", str(glb), str(saved), *extra],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert made.returncode == 0 and saved.is_file(), made.stdout[-2000:] + made.stderr[-2000:]
    read = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1",
                           "--python", str(REPO / "tests" / "blender_copied_video_scene.py"), "--",
                           str(REPO / "scripts"), str(glb), str(saved), str(folder / "truth.npz")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert read.returncode == 0, read.stdout[-2000:] + read.stderr[-2000:]
    result = json.loads(next(line for line in read.stdout.splitlines() if line.startswith("RESULT::"))[len("RESULT::"):])
    print(name, json.dumps(result))
    # Blender reads the source as its own numbers say: every joint a bone, four weights a vertex
    assert result["source"]["bones"] == JOINTS + 1 and result["source"]["frames"] == FRAMES and result["source"]["fps"] == FPS
    assert result["source_against_truth"]["bone_gap_mm"] < TOLERANCE_MM
    assert result["source_against_truth"]["mesh_gap_mm"] < TOLERANCE_MM and result["moved_m"] > 0.1
    # and the saved file is the same thing: every bone by its name, every frame, the same speed, the picture
    kept = result["saved"]
    assert kept["bones"] == JOINTS + 1 and kept["groups"] == JOINTS + 1 and kept["most_groups_on_a_vertex"] == 4, kept
    assert kept["frames"] == FRAMES and kept["fps"] == FPS, kept
    assert kept["meshes"] == 1 and kept["vertices"] == result["source"]["vertices"] and len(kept["pictures"]) == 1, kept
    gap = result["saved_against_source"]
    assert gap["unmatched_count"] == 0 and gap["matched"] == "in order", gap
    assert gap["bone_gap_mm"] < TOLERANCE_MM and gap["mesh_gap_mm"] < TOLERANCE_MM, gap
    if name == "usdz":
        assert kept["usd"]["joints"] == [JOINTS + 1] and (kept["usd"]["start"], kept["usd"]["end"]) == (0.0, FRAMES - 1.0), kept
