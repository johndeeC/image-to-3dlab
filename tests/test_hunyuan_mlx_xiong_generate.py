"""Tests for scripts/hunyuan_mlx_xiong_generate.py licence sidecar."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import hunyuan_mlx_xiong_generate as xiong
from glb_fixtures import valid_glb

from image_to_3dlab.provenance import sha256_file


class _Mesh:
    """Minimal mesh stand-in for the shape/remesh stubs."""

    def __init__(self) -> None:
        self.vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
        self.faces = [(0, 1, 2)]

    def export(self, path: str) -> None:
        Path(path).write_text("stub mesh")


def _png(path: Path) -> Path:
    """Write a tiny but valid-enough PNG for sha256 checks."""
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    return path


def test_write_provenance_creates_sidecar_with_expected_licences(tmp_path):
    image = _png(tmp_path / "in.png")
    output = tmp_path / "out.glb"
    output.write_bytes(valid_glb())
    manifest = {
        "schema_version": 1,
        "backend": "hunyuan-mlx-xiong",
        "parameters": {"model": "2.0"},
    }

    sidecar = xiong.write_provenance(output, image, manifest)

    assert sidecar.is_file()
    record = json.loads(sidecar.read_text())
    assert record["schema_version"] == 1
    assert record["backend"] == "hunyuan-mlx-xiong"
    assert record["input"]["sha256"] == sha256_file(image)
    assert record["output"]["sha256"] == sha256_file(output)
    assert record["model"]["parameters"]["model"] == "2.0"
    assert record["license"] == {
        "name": xiong.TENCENT_LICENSE_NAME,
        "url": xiong.TENCENT_LICENSE_URL,
        "conditions": list(xiong.TENCENT_CONDITIONS),
    }

    mit_component = {
        "component": "ZimengXiong/hunyuan3d-mlx (in-repo shape+paint port)",
        "purpose": "MLX generation code tracked in this repository",
        "license": "MIT",
        "license_url": xiong.MIT_LICENSE_PATH,
        "commercial_status": "commercial-clear",
    }
    tencent_component = {
        "license": xiong.TENCENT_LICENSE_NAME,
        "license_url": xiong.TENCENT_LICENSE_URL,
        "commercial_status": "territory-restricted",
        "conditions": list(xiong.TENCENT_CONDITIONS),
    }
    assert record["components"] == [
        mit_component,
        {
            "component": "Tencent Hunyuan3D-2/2.1 shape weights",
            "purpose": "shape-stage diffusion model",
            **tencent_component,
        },
        {
            "component": "Tencent Hunyuan3D-2/2.1 paint weights (MLX-ready conversion)",
            "purpose": "paint-stage texture generation model",
            **tencent_component,
        },
    ]


def test_main_writes_manifest_and_provenance(tmp_path, monkeypatch):
    image = _png(tmp_path / "in.png")
    output = tmp_path / "out.glb"

    # Keep the main() body from importing real mlx/torch.
    fake_mlx = types.ModuleType("mlx")
    fake_mlx.core = types.SimpleNamespace(clear_cache=lambda: None)
    monkeypatch.setitem(sys.modules, "mlx", fake_mlx)
    monkeypatch.setitem(sys.modules, "mlx.core", fake_mlx.core)

    calls = {}

    def fake_shape(*args, **kwargs):
        calls["shape"] = True
        return _Mesh()

    def fake_remesh(mesh, target, t0):
        calls["remesh"] = True
        return mesh, False

    def fake_paint(*args, **kwargs):
        calls["paint"] = True
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(valid_glb())

    monkeypatch.setattr(xiong, "run_shape", fake_shape)
    monkeypatch.setattr(xiong, "run_remesh", fake_remesh)
    monkeypatch.setattr(xiong, "run_paint", fake_paint)

    monkeypatch.setattr(
        sys,
        "argv",
        ["hunyuan_mlx_xiong_generate.py", str(image), str(output), "--model", "2.0"],
    )
    xiong.main()

    assert calls == {"shape": True, "remesh": True, "paint": True}
    assert (output.with_suffix(".json")).is_file()
    sidecar = output.with_suffix(".provenance.json")
    assert sidecar.is_file()
    record = json.loads(sidecar.read_text())
    assert record["backend"] == "hunyuan-mlx-xiong"
    assert record["input"]["sha256"] == sha256_file(image)
    assert record["output"]["sha256"] == sha256_file(output)
    # neither record beside the model says where it sat on this machine
    own = json.loads(output.with_suffix(".json").read_text())
    assert own["output"] == output.name == record["output"]["path"] and own["input"] == image.name
    for written in (sidecar, output.with_suffix(".json")):
        assert str(tmp_path) not in written.read_text() and str(Path.home()) not in written.read_text()


def test_run_paint_keeps_stage_licence_record(tmp_path, monkeypatch):
    from image_to_3dlab import provenance as p

    image = _png(tmp_path / "image.png")
    source = tmp_path / "source.glb"
    source.write_bytes(b"mesh")
    output = tmp_path / "painted.glb"
    monkeypatch.setattr(xiong, "PAINT_ROOT", tmp_path)
    def child(command, **kwargs):
        folder = Path(kwargs["env"]["PAINT_OUT"])
        result = folder / "textured_mesh_pbr.glb"
        result.write_bytes(b"painted")
        p.write_hunyuan_sidecar(result, image, backend="paint", paint=True, paint_weights="chosen-weights")
        return types.SimpleNamespace(returncode=0)
    monkeypatch.setattr(xiong.subprocess, "run", child)
    monkeypatch.setattr(p, "OUTPUT_ROOT", tmp_path / "output")           # the studio's output folder
    output = tmp_path / "output" / "run" / "painted.glb"
    xiong.run_paint(source, image, output, 0, 512, 15, 4096, 0)
    text = output.with_suffix(".provenance.json").read_text()
    record = json.loads(text)
    assert record["components"][0]["weights"] == "chosen-weights"
    # the final file, named from the output folder: not the paint stage's own, and no folder of this machine
    assert record["output"]["path"] == "run/painted.glb" and record["input"]["path"] == "image.png"
    assert str(tmp_path) not in text and str(Path.home()) not in text
    assert p.resolve_path(record["output"]["path"]) == output
    assert record["output"]["sha256"] == sha256_file(output)


def test_several_views_go_to_the_shape_stage_only_with_hunyuan3d_2mv():
    front = Path("front.png")
    assert xiong.views_for(front, {"left": None, "back": None, "right": None}, "2.0") is None
    views = xiong.views_for(front, {"left": Path("l.png"), "back": Path("b.png"), "right": None}, "2mv")
    assert views == {"front": "front.png", "left": "l.png", "back": "b.png"}
    import pytest
    with pytest.raises(SystemExit, match="need --model 2mv"):
        xiong.views_for(front, {"left": Path("l.png")}, "2.0")
    assert xiong.views_for(front, {"left": None}, "2mv") == {"front": "front.png"}
    assert xiong.SHAPE_MODELS["2mv"].parts[-2:] == ("Hunyuan3D-2mv", "hunyuan3d-dit-v2-mv")
    args = xiong.parse_args(["in.png", "out.glb", "--model", "2mv", "--left", "l.png"])
    assert args.left == Path("l.png") and args.back is None
