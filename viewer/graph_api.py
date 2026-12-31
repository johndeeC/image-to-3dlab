"""The canvas: step boxes (nodes) joined by lines, run as ordinary chain runs. See docs/canvas.md.

A graph is saved in `output/.graphs.json`, beside the run history. `plan_graph` turns one
into stages: each stage is one `activity_api.Chain` (the same run Create sends), and a box
with several lines out, a Split, or a Picture asked for several options starts new stages
that carry on from what the stage before made. `plan_from` plans one box (or one box and
everything after it) from what its parents made last time. `GraphRunner` runs the stages one
after another through the studio's own `ChainRunner`, so nothing here starts a model itself.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from activity_api import SIDE_STEPS, Chain, ChainRunner

from image_to_3dlab.agent_plan import FINISH_DETAILS, compose_prompt
from image_to_3dlab.provenance import ACTIONMESH_USE_LIMIT as COPY_VIDEO_USE_LIMIT

GRAPHS_NAME = ".graphs.json"
GRAPH_ID = re.compile(r"^graph-[0-9a-f]{8}$")
NODE_ID = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
GROUP_ID = re.compile(r"^g\d{1,4}$")
SCHEMA = 2                   # 2 added groups, picked results, the view and typed settings; 1 still reads
MAX_NODES = 60
MAX_EDGES = 120
NAME_LIMIT = 80
TEXT_LIMIT = 2000
NOTE_LIMIT = 300             # what is wrong with a try, said in a line or two
PICTURE_FILES = (".png", ".jpg", ".jpeg", ".webp")
# Boxes whose tries come out different each time they run: one of them can simply be made again.
REMAKE = {"picture", "parts", "model", "repaint", "copyvideo"}
KEEP_RUNS = 10               # runs remembered for a canvas to read back
RECIPES = Path(__file__).resolve().parents[1] / "image_to_3dlab" / "prompt_recipes.json"
_LOCK = threading.Lock()     # the server answers on threads; one write at a time

# What each box is called, what it takes in, what it makes, and its runner step.
# viewer/studio/canvas.js has the same table; tests/test_studio_canvas.py checks they agree.
LABELS = {"picture": "Picture", "asset": "Your 3D model", "video": "Video", "back": "Front + back", "parts": "Pick out parts", "model": "3D model", "repaint": "Repaint",
          "cutout": "Cut out background", "remesh": "Quad remesh", "unwrap": "UV unwrap", "saveas": "Save as",
          "combine": "Put together", "views": "Four views",
          "split": "Split into props", "finish": "Finish", "rig": "Rig", "move": "Move", "copyvideo": "Copy a video",
          "export": "Export"}
TAKES = {"picture": (), "asset": (), "video": (), "back": ("picture",), "parts": ("picture",), "views": ("picture",),
         "model": ("picture", "pair", "views"),
         "repaint": ("model", "finished", "props"), "cutout": ("picture",),
         "remesh": ("model", "finished", "props"), "unwrap": ("model", "finished", "props"),
         "saveas": ("model", "finished", "rigged", "animated", "props"), "combine": ("model", "finished", "props"), "split": ("model",),
         "finish": ("model",), "rig": ("model", "finished", "props"), "move": ("rigged",),
         "copyvideo": ("model", "finished"),
         "export": ("model", "finished", "rigged", "animated", "props")}
MAKES = {"picture": "picture", "asset": "model", "video": "picture", "back": "pair", "parts": "picture", "model": "model", "repaint": "model",
         "cutout": "picture", "remesh": "model", "unwrap": "model", "saveas": None, "combine": "model", "views": "views", "split": "props",
         "finish": "finished", "rig": "rigged", "move": "animated", "copyvideo": "animated", "export": None}
STEP = {"picture": "picture", "back": "back", "parts": "part", "model": "model", "repaint": "repaint",
        "cutout": "cutout", "remesh": "remesh", "unwrap": "unwrap", "saveas": "export", "combine": "combine",
        "views": "views",   # three runner steps: left, back, right (VIEW_STEPS)
        "split": "split", "finish": "finished",
        "rig": "rigged", "move": "animated",
        "video": "frame", "copyvideo": "copied"}   # a video's first frame, cut out; a model made to move as the video does
# the runner's `made` key each box's file lands under (split: the folder its props went to)
MADE_KEY = {"picture": "picture", "asset": "model", "back": "back", "parts": "picture", "model": "model", "repaint": "model",
            "cutout": "picture", "remesh": "model", "unwrap": "model", "saveas": "export", "combine": "model",
            "views": "left", "split": "split",
            "finish": "finished", "rig": "rigged", "move": "animated", "video": "picture", "copyvideo": "animated"}
ROOTS = ("picture", "asset", "video")
GIVEN = ("picture", "asset")   # roots that hand on the very file they were given; a Video hands on a picture it makes
# Copy a video (viewer/actionmesh_api.py keeps the limits; a test checks these agree with them)
VIDEO_START, VIDEO_SECONDS, MAX_SEED = (0.0, 3600.0), (1.5, 10.0), 2**31 - 1
VIDEO_PERSON = (1, 4)     # which person to copy, from the left, when the video shows more than one
# Boxes whose results all carry on, each its own run below: a Split's props, a Pick out parts' parts.
# The key each one's result lands under in the runs below it.
FANS = {"split": "finished", "parts": "picture"}
MAX_PARTS = 12
GOALS = {"character": "a character", "prop": "one prop", "set": "a sheet of nine", "picture": "just a picture"}
VIEW_STEPS = ("left", "back", "right")   # what a Four views box draws, in order
FOUR_VIEW_ENGINE = "hunyuan_xiong"         # the engine with Hunyuan3D-2mv (the studio's "Fast and clean")
TAKE_WORDS = {"views": "four views", "picture": "a picture", "pair": "a front and back picture", "model": "a 3D model",
              "finished": "a game-ready model", "rigged": "a rigged model", "animated": "a moving model", "props": "props"}
SHAPES = {"square": (1024, 1024), "tall": (832, 1216), "wide": (1216, 832)}

# Every setting a box keeps, and what it may be. viewer/studio/canvas-settings.js draws the same
# list (tests/test_studio_canvas.py checks the keys agree). A value that does not fit is dropped.
SETTINGS: dict[str, dict[str, tuple]] = {
    "picture": {"prompt": ("text",), "goal": ("choice", *GOALS), "file": ("path",), "picture_engine": ("text",),
                "count": ("int", 1, 4), "shape": ("choice", *SHAPES)},
    "asset": {"file": ("path",), "goal": ("choice", "character", "prop")},
    "video": {"file": ("path",), "start": ("float", *VIDEO_START), "seconds": ("float", *VIDEO_SECONDS),
              "pose_at": ("float", *VIDEO_START), "person": ("int", *VIDEO_PERSON), "goal": ("choice", "character", "prop")},
    "copyvideo": {"file": ("path",), "start": ("float", *VIDEO_START), "seconds": ("float", *VIDEO_SECONDS),
                  "person": ("int", *VIDEO_PERSON), "seed": ("int", 0, MAX_SEED)},
    "back": {"picture_engine": ("text",)},
    "parts": {"names": ("text",), "picture_engine": ("text",)},
    "repaint": {"file": ("path",)},
    "cutout": {},
    "remesh": {"faces": ("int", 500, 200_000), "size": ("choice", 512, 1024, 2048, 4096)},
    "unwrap": {"size": ("choice", 512, 1024, 2048, 4096)},
    "saveas": {"format": ("choice", "fbx", "fbx_unreal", "obj", "usdz")},   # tool_jobs.FORMATS; a test keeps them the same
    "combine": {},
    "views": {"picture_engine": ("text",)},
    "model": {"engine": ("text",)},
    "split": {"names": ("text",)},
    "finish": {"detail": ("choice", *FINISH_DETAILS), "pixel_match": ("bool",),
               "texture_size": ("choice", 512, 1024, 2048, 4096), "surface_maps": ("bool",),
               "cleanup": ("choice", "auto", "fast", "rebuild"), "height_m": ("float", 0.01, 100.0), "upright": ("bool",)},
    "rig": {"bone_names": ("choice", "numbered", "unity")},
    "move": {"move": ("text",), "speed": ("float", 0.5, 2.0), "in_place": ("bool",)},
    "export": {},
}


class Stale(RuntimeError):
    """The canvas changed since it was read (another tab, or an agent): read it again first."""


# ---------------------------------------------------------------- the saved graphs
def _clean_text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _inside_output(relative: str) -> bool:
    path = PurePosixPath(str(relative))
    return bool(relative) and not path.is_absolute() and ".." not in path.parts and "\\" not in str(relative)


def _setting(kind: tuple, value: Any) -> Any:
    """The value as the box keeps it, or None when it does not fit."""
    what = kind[0]
    if value is None or value == "":
        return None
    if what == "text":
        return str(value).strip()[:TEXT_LIMIT] or None
    if what == "path":
        return str(value).strip() if _inside_output(str(value).strip()) else None
    if what == "bool":
        return value if isinstance(value, bool) else {"true": True, "false": False, "1": True, "0": False}.get(str(value).lower())
    if what == "choice":
        for choice in kind[1:]:
            if str(choice) == str(value):
                return choice
        return None
    try:
        number = int(value) if what == "int" else float(value)
    except (TypeError, ValueError):
        return None
    return number if kind[1] <= number <= kind[2] else None


def clean_settings(node_type: str, raw: Any) -> dict[str, Any]:
    kept = {}
    for key, kind in SETTINGS.get(node_type, {}).items():
        value = _setting(kind, (raw or {}).get(key) if isinstance(raw, dict) else None)
        if value is not None:
            kept[key] = value
    return kept


def clean_graph(raw: Any) -> dict[str, Any]:
    """The graph as it is stored: known fields only, sizes capped. A half-drawn graph is fine;
    `plan_graph` is the full check, made when it runs."""
    if not isinstance(raw, dict) or not isinstance(raw.get("nodes", []), list) or not isinstance(raw.get("edges", []), list):
        raise ValueError("a graph is {name, nodes: [...], edges: [...]}")
    nodes, edges = raw.get("nodes", []), raw.get("edges", [])
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
        raise ValueError(f"a graph holds up to {MAX_NODES} boxes and {MAX_EDGES} lines")
    clean_nodes = []
    for n in nodes:
        if not (isinstance(n, dict) and NODE_ID.fullmatch(str(n.get("id", "")))):
            raise ValueError(f"not a node: {str(n)[:80]}")
        if n.get("type") not in LABELS:
            raise ValueError(f"unknown node type {str(n.get('type'))[:40]!r}")
        try:
            x, y = round(float(n.get("x", 0)), 1), round(float(n.get("y", 0)), 1)
        except (TypeError, ValueError):
            x, y = 0.0, 0.0
        node = {"id": n["id"], "type": n["type"], "x": x, "y": y, "settings": clean_settings(n["type"], n.get("settings"))}
        if isinstance(n.get("picked"), str) and _inside_output(n["picked"]):
            node["picked"] = n["picked"]
        clean_nodes.append(node)
    clean_edges = []
    for e in edges:
        if not (isinstance(e, dict) and NODE_ID.fullmatch(str(e.get("from", ""))) and NODE_ID.fullmatch(str(e.get("to", "")))):
            raise ValueError(f"not a line: {str(e)[:80]}")
        edge = {"from": e["from"], "to": e["to"]}
        if isinstance(e.get("file"), str) and _inside_output(e["file"]):
            edge["file"] = e["file"]      # the result of `from` this line carries (a try dragged onto it)
        clean_edges.append(edge)
    ids = {n["id"] for n in clean_nodes}
    groups = []
    for g in raw.get("groups") or []:
        if isinstance(g, dict) and GROUP_ID.fullmatch(str(g.get("id", ""))) and isinstance(g.get("nodes"), list):
            inside = [i for i in g["nodes"] if i in ids]
            if inside:
                groups.append({"id": g["id"], "label": _clean_text(g.get("label"), 60) or "Group", "nodes": inside})
    graph = {"schema": SCHEMA, "id": raw.get("id") if GRAPH_ID.fullmatch(str(raw.get("id") or "")) else None,
             "name": _clean_text(raw.get("name"), NAME_LIMIT) or "Untitled canvas",
             "nodes": clean_nodes, "edges": clean_edges, "groups": groups}
    view = raw.get("view")
    if isinstance(view, dict):
        try:
            graph["view"] = {"x": round(float(view["x"]), 1), "y": round(float(view["y"]), 1),
                             "k": min(2.5, max(0.2, round(float(view["k"]), 3)))}
        except (KeyError, TypeError, ValueError):
            pass
    if isinstance(raw.get("last_run"), dict):
        graph["last_run"] = raw["last_run"]
    if "updated" in raw:
        graph["updated"] = raw["updated"]
    return graph


def _read(output: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads((output / GRAPHS_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    graphs = []
    for row in data.get("graphs", []) if isinstance(data, dict) and isinstance(data.get("graphs"), list) else []:
        try:
            graph = clean_graph(row)
        except ValueError:
            continue
        if graph["id"]:
            graphs.append(graph)
    return graphs


def _write(output: Path, graphs: list[dict[str, Any]]) -> None:
    output.mkdir(parents=True, exist_ok=True)
    partial = output / (GRAPHS_NAME + ".part")
    partial.write_text(json.dumps({"graphs": graphs}, indent=1), encoding="utf-8")
    partial.replace(output / GRAPHS_NAME)   # never half a file


def list_graphs(output: Path) -> list[dict[str, Any]]:
    """Every saved graph, the one changed last first."""
    return sorted(_read(output), key=lambda g: g.get("updated", 0), reverse=True)


def get_graph(output: Path, graph_id: str) -> dict[str, Any]:
    found = next((g for g in _read(output) if g["id"] == graph_id), None)
    if found is None:
        raise ValueError(f"no such canvas: {graph_id}")
    return found


def save_graph(output: Path, raw: Any, *, now: Callable[[], float] = time.time) -> dict[str, Any]:
    """Save a graph, new or changed. A new one gets its id here. The last run's results are
    kept unless the graph brings its own. A graph that says when it was read (`updated`) is
    refused with Stale when someone saved it since, so a tab and an agent can't overwrite
    each other's changes."""
    graph = clean_graph(raw)
    with _LOCK:
        graphs = _read(output)
        old = next((g for g in graphs if g["id"] == graph["id"]), None) if graph["id"] else None
        if old is None:
            taken = {g["id"] for g in graphs}
            graph["id"] = graph["id"] if graph["id"] and graph["id"] not in taken else f"graph-{os.urandom(4).hex()}"
            while graph["id"] in taken:
                graph["id"] = f"graph-{os.urandom(4).hex()}"
        else:
            if "updated" in graph and graph["updated"] != old.get("updated"):
                raise Stale("This canvas was changed somewhere else since it was opened. Open it again to see the changes.")
            if "last_run" not in graph and "last_run" in old:
                graph["last_run"] = old["last_run"]
        graph["updated"] = max(int(now()), int((old or {}).get("updated", 0)) + 1)
        graphs = [g for g in graphs if g["id"] != graph["id"]] + [graph]
        _write(output, graphs)
    return graph


def delete_graph(output: Path, graph_id: str) -> None:
    """Remove the board. What its runs made stays in the Library."""
    with _LOCK:
        graphs = _read(output)
        if not any(g["id"] == graph_id for g in graphs):
            raise ValueError(f"no such canvas: {graph_id}")
        _write(output, [g for g in graphs if g["id"] != graph_id])


def _swap_try(g: dict[str, Any], before: dict[str, list], after: dict[str, list], redo: dict[str, str]) -> dict[str, list]:
    """One try fixed or made again: the new one takes the old one's place (and label) on its box,
    remembering what it replaced, and the lines and pick that carried the old one carry the new.
    A fix that made nothing leaves the box as it was."""
    node, old = redo["node"], redo["file"]
    new = next((r for r in after.get(node, []) if r.get("status") == "done" and r.get("file")), None)
    kept = list(before.get(node, []))
    if new is None:
        return {node: kept}
    for i, r in enumerate(kept):
        if r.get("file") == old:
            entry = {k: v for k, v in new.items() if k != "label"}
            kept[i] = {**entry, **({"label": r["label"]} if r.get("label") else {}), "was": [*r.get("was", []), old]}
    for e in g.get("edges", []):
        if e.get("from") == node and e.get("file") == old:
            e["file"] = new["file"]
    for n in g.get("nodes", []):
        if n.get("id") == node and n.get("picked") == old:
            n["picked"] = new["file"]
    return {node: kept}


def _keep_run(output: Path, graph_id: str | None, last_run: dict[str, Any], *, again: bool = False,
              redo: dict[str, str] | None = None) -> None:
    """Remember a run on its graph. Only the boxes this run touched are replaced, so running
    one box keeps what the others made before; with `again`, its new tries join the old ones;
    with `redo`, one fixed try takes its old one's place."""
    if not graph_id:
        return
    with _LOCK:
        graphs = _read(output)
        for g in graphs:
            if g["id"] == graph_id:
                before = (g.get("last_run") or {}).get("results") or {}
                after = last_run.get("results", {})
                if redo:
                    after = _swap_try(g, before, after, redo)
                elif again:
                    after = {k: [r for r in before.get(k, []) if r.get("status") == "done"] + v for k, v in after.items()}
                g["last_run"] = {**last_run, "results": {**before, **after}}
                _write(output, graphs)
                return


# ---------------------------------------------------------------- graph -> stages (pure)
@dataclass
class Stage:
    """One ordinary run: the steps of a straight line of boxes."""

    id: str
    nodes: list[str]
    steps: list[str]
    after: str | None = None     # the stage whose results this one starts from
    each_prop: bool = False      # run once for each prop the stage before split off
    only_prop: str | None = None # ... or for just this one, by name (one prop dragged onto the line)
    parts: list[str] = field(default_factory=list)   # a Pick out parts box: one run per part, by name
    paint_from: str | None = None   # a Repaint box's own picture (else the picture the model was made from)
    tool_settings: dict[str, dict[str, Any]] = field(default_factory=dict)   # step -> Quad remesh / UV unwrap / Save as choices
    gather: bool = False            # Put together: one run, with every model the stage before made
    four_views: bool = False        # a 3D model after Four views: built from front, left, back, right
    only_part: str | None = None # below Pick out parts: just this part (one dragged onto the line)
    want: str = "character"
    prompt: str | None = None
    picture_engine: str | None = None
    picture_settings: dict[str, Any] = field(default_factory=dict)
    count: int = 1               # a Picture asked for several options: that many runs
    engine: str | None = None
    first_move: str | None = None
    finish_settings: dict[str, Any] = field(default_factory=dict)
    split_settings: dict[str, Any] = field(default_factory=dict)
    rig_settings: dict[str, Any] = field(default_factory=dict)
    move_settings: dict[str, Any] = field(default_factory=dict)
    video_settings: dict[str, Any] = field(default_factory=dict)   # a Video box: its video and where the part starts
    copy_settings: dict[str, Any] = field(default_factory=dict)    # Copy a video: the video, the part of it, the seed
    made: dict[str, str] = field(default_factory=dict)        # a file already made, for a first stage
    seeds: list[dict[str, Any]] | None = None                 # runs to start from (one box run on its own)
    waits_for_pick: bool = False                              # follows a Picture with options to pick from
    fix_note: str | None = None                               # one picture redrawn from itself as this says
    redraw_engines: dict[str, str] = field(default_factory=dict)   # step -> the picture engine a box chose to redraw with

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "nodes": self.nodes, "steps": self.steps, "after": self.after,
                "each_prop": self.each_prop, "count": self.count, "waits_for_pick": self.waits_for_pick,
                "parts": self.parts}


@dataclass
class Plan:
    stages: list[Stage]
    exports: dict[str, str]      # export box -> the box whose files it lists
    labels: dict[str, str]       # box id -> what it is called
    types: dict[str, str]        # box id -> its type
    redo: dict[str, str] | None = None   # {"node", "file"}: one try fixed or made again, in its place


def _load_recipes() -> dict[str, Any] | None:
    try:
        return json.loads(RECIPES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@dataclass
class _Graph:
    """A checked graph: boxes by id, one parent each, children in order, and each box's first box."""

    nodes: dict[str, dict[str, Any]]
    parent: dict[str, str]
    children: dict[str, list[str]]
    root_of: dict[str, str]
    label: dict[str, str]
    picks: dict[tuple[str, str], str] = field(default_factory=dict)   # (from, to) -> the result that line carries


def _check(raw: Any, keep: set[str] | None = None, above: set[str] = frozenset()) -> _Graph:
    """Check a graph can run, in words a person can act on. `keep` limits the check to those
    boxes (running one box ignores a half-drawn branch elsewhere); the boxes `above` it only hand
    on what they made before, so their settings are not checked."""
    graph = clean_graph(raw)
    nodes: dict[str, dict[str, Any]] = {}
    for n in graph["nodes"]:
        if n["id"] in nodes:
            raise ValueError(f"The box id {n['id']} is used twice.")
        if keep is None or n["id"] in keep:
            nodes[n["id"]] = n
    if not any(n["type"] in ROOTS for n in nodes.values()):
        raise ValueError("Add a Picture box to start.")
    label = {i: LABELS[n["type"]] for i, n in nodes.items()}
    parent: dict[str, str] = {}
    children: dict[str, list[str]] = {i: [] for i in nodes}
    picks: dict[tuple[str, str], str] = {}
    for e in graph["edges"]:
        a, b = e["from"], e["to"]
        if keep is not None and (a not in nodes or b not in nodes):
            continue
        if a not in nodes or b not in nodes:
            raise ValueError("A line goes to a missing box. Delete it and draw it again.")
        if b in parent:
            raise ValueError(f"{label[b]} has two lines coming in. Each box takes one line in.")
        to, made = nodes[b]["type"], MAKES[nodes[a]["type"]]
        if not TAKES[to]:
            raise ValueError(f"{label[b]} takes no line in: it starts a run.")
        if made not in TAKES[to]:
            takes = " or ".join(TAKE_WORDS[t] for t in TAKES[to])
            raise ValueError(f"{label[b]} takes {takes}, and {label[a]} makes {TAKE_WORDS.get(made, 'nothing')}.")
        parent[b] = a
        children[a].append(b)
        if e.get("file"):
            picks[(a, b)] = e["file"]
    for i, n in nodes.items():
        s, kind = n["settings"], n["type"]
        if kind not in ROOTS and i not in parent:
            raise ValueError(f"Every line of steps starts with a Picture: {label[i]} has nothing coming in.")
        if i in above:
            continue
        if kind == "picture" and not s.get("file") and not s.get("prompt"):
            raise ValueError("Picture: describe it, or pick a picture already made.")
        if kind == "asset" and not s.get("file"):
            raise ValueError("Your 3D model: pick one from the Library.")
        if kind == "video" and not s.get("file"):
            raise ValueError("Video: pick a video.")
        if kind == "model" and not s.get("engine"):
            raise ValueError("3D model: pick an engine.")
        if kind == "model" and parent.get(i) in nodes and nodes[parent[i]]["type"] == "views" \
                and s.get("engine") != FOUR_VIEW_ENGINE:
            raise ValueError("3D model: four views need the Fast and clean engine (it has Hunyuan3D-2mv).")
        if kind == "move" and not s.get("move"):
            raise ValueError("Move: pick a move.")
        if kind == "parts":
            names = part_names(s.get("names", ""))
            if not names:
                raise ValueError("Pick out parts: name the parts, one per line or with commas (head, hair, hands).")
            if len(names) > MAX_PARTS:
                raise ValueError(f"Pick out parts: up to {MAX_PARTS} parts at a time.")
    root_of: dict[str, str] = {}
    for i in nodes:
        seen, at = set(), i
        while at in parent:
            if at in seen:
                raise ValueError("The lines go round in a loop.")
            seen.add(at)
            at = parent[at]
        root_of[i] = at
    for i, n in nodes.items():
        root = nodes[root_of[i]]
        if n["type"] == "repaint" and i not in above and not n["settings"].get("file"):
            up, at = [], parent.get(i)
            while at is not None:
                up.append(nodes[at]["type"])
                at = parent.get(at)
            if root["type"] not in ("picture", "video") or "split" in up:
                raise ValueError("Repaint: pick a picture to paint it from (its line has none to give it).")
        if n["type"] == "copyvideo" and i not in above and not n["settings"].get("file") and root["type"] != "video":
            raise ValueError("Copy a video: there is no video to copy. Pick one on this box, or start its line "
                             "with a Video box.")
        if n["type"] == "split" and root["type"] == "picture" and not root["settings"].get("file") \
                and root["settings"].get("goal", "character") != "set":
            raise ValueError("Split into props needs a sheet of nine: set its Picture to a sheet of nine.")
    return _Graph(nodes, parent, children, root_of, label, picks)


def _names(text: str) -> str:
    """Prop names as the props job takes them: one per line, a space inside a name made a dash."""
    parts = [p.strip() for line in str(text).splitlines() for p in line.split(",")]
    return "\n".join("-".join(p.split()) for p in parts if p)


def _finish(settings: dict[str, Any], goal: str, *, posed: bool = False) -> dict[str, Any]:
    """A Finish box's choices as the finish job takes them; the goal's defaults first, as Create's.
    `posed`: the model was built from a video's first frame and must stay in that pose, so it is
    stood upright only when the box asks for it."""
    out: dict[str, Any] = {"height_m": 1.8} if goal == "character" else {} if posed else {"upright": True}
    out.update(FINISH_DETAILS.get(settings.get("detail", ""), {}))
    if settings.get("pixel_match") is False:
        out["skip_photo"] = True
    if "texture_size" in settings:
        out["texture_size"] = settings["texture_size"]
    if settings.get("surface_maps") is False:
        out["drop_surface_maps"] = True
    for key in ("cleanup", "height_m", "upright"):
        if key in settings:
            out[key] = settings[key]
    return out


class _Planner:
    def __init__(self, g: _Graph, recipes: dict[str, Any] | None):
        self.g, self.recipes = g, recipes
        self.stages: list[Stage] = []
        self.exports: dict[str, str] = {}

    def step_children(self, i: str) -> list[str]:
        out = []
        for c in self.g.children[i]:
            if self.g.nodes[c]["type"] == "export":
                self.exports[c] = i
            else:
                out.append(c)
        return out

    def in_props(self, i: str) -> bool:
        at = self.g.parent.get(i)
        while at is not None:
            if self.g.nodes[at]["type"] == "split":
                return True
            at = self.g.parent.get(at)
        return False

    def walk(self, start: str, after: Stage | None, each_prop: bool, *, seeds=None, single=False) -> Stage:
        g = self.g
        root = g.nodes[g.root_of[start]]
        goal = root["settings"].get("goal", "character")
        props = each_prop or self.in_props(start)
        stage = Stage(id=f"s{len(self.stages) + 1}", nodes=[], steps=[], after=after.id if after else None,
                      each_prop=each_prop, want="prop" if props else goal, seeds=seeds)
        carried = g.picks.get((g.parent.get(start), start))
        if each_prop and carried:
            stage.only_prop = prop_name(carried)
        if carried and g.nodes.get(g.parent.get(start), {}).get("type") == "parts":
            stage.only_part = part_slug_of(carried)
        if after is not None and after.count > 1:
            stage.waits_for_pick = True
        self.stages.append(stage)
        at = start
        while True:
            n = g.nodes[at]
            s, kind = n["settings"], n["type"]
            stage.nodes.append(at)
            if kind == "picture" and s.get("file"):
                stage.made["picture"] = s["file"]
            elif kind == "asset":
                stage.made["model"] = s["file"]
            elif kind == "views":
                stage.steps += list(VIEW_STEPS)
                if s.get("picture_engine"):
                    stage.redraw_engines.update(dict.fromkeys(VIEW_STEPS, s["picture_engine"]))
            else:
                stage.steps.append(STEP[kind])
            if kind in ("back", "parts") and s.get("picture_engine"):   # Drawn by, on a box that redraws
                stage.redraw_engines[STEP[kind]] = s["picture_engine"]
            if kind == "picture" and not s.get("file"):
                stage.prompt = compose_prompt(s["prompt"], goal, self.recipes)
                stage.picture_engine = s.get("picture_engine")
                width, height = SHAPES[s.get("shape", "square")]
                stage.picture_settings = {"width": width, "height": height}
                stage.count = s.get("count", 1)
            elif kind == "model":
                stage.engine = s["engine"]
                stage.four_views = g.nodes.get(g.parent.get(at), {}).get("type") == "views"
            elif kind == "parts":
                stage.parts = part_names(s["names"])
            elif kind == "repaint" and s.get("file"):
                stage.paint_from = s["file"]
            elif kind in ("remesh", "unwrap", "saveas"):
                stage.tool_settings[STEP[kind]] = dict(s)   # by step: a remesh and an unwrap on one line each keep their own
            elif kind == "combine":
                stage.gather = True
            elif kind == "split":
                stage.want = "set"
                if s.get("names"):
                    stage.split_settings = {"names": _names(s["names"])}
            elif kind == "finish":
                stage.finish_settings = _finish(s, "prop" if props else goal, posed=root["type"] == "video")
            elif kind == "rig" and s.get("bone_names"):
                stage.rig_settings = {"bone_names": s["bone_names"]}
            elif kind == "move":
                stage.first_move = s["move"]
                stage.move_settings = {k: s[k] for k in ("speed", "in_place") if k in s}
            elif kind == "video":
                stage.video_settings = {"video": s["file"], **{k: s[k] for k in ("start", "person", "pose_at") if k in s}}
            elif kind == "copyvideo":
                stage.copy_settings = copy_settings(s, root["settings"] if root["type"] == "video" else {})
            nexts = self.step_children(at)
            if single or kind in FANS or stage.count > 1 or len(nexts) != 1 or g.nodes[nexts[0]]["type"] in ("parts", "combine"):
                break     # Pick out parts runs once per part and Put together once for all: each a stage of its own
            at = nexts[0]
        if not single:
            for c in self.step_children(at):
                self.walk(c, stage, kind == "split")
        return stage

    def plan(self) -> Plan:
        return Plan(stages=self.stages, exports=self.exports, labels=self.g.label,
                    types={i: n["type"] for i, n in self.g.nodes.items()})


def plan_graph(raw: Any, recipes: dict[str, Any] | None = None) -> Plan:
    """The stages a whole graph runs as, parents before children. Raises ValueError, in words a
    person can act on, for a graph that cannot run."""
    planner = _Planner(_check(raw), recipes)
    for i, n in planner.g.nodes.items():
        if n["type"] in ROOTS:
            planner.walk(i, None, False)
    return planner.plan()


def _ancestors(raw: dict[str, Any], node_id: str) -> list[str]:
    parent = {e["to"]: e["from"] for e in raw.get("edges", [])}
    out, at = [], parent.get(node_id)
    while at is not None and at not in out:
        out.append(at)
        at = parent.get(at)
    return out[::-1]     # first box first


def _descendants(raw: dict[str, Any], node_id: str) -> list[str]:
    out, queue = [], [node_id]
    while queue:
        at = queue.pop(0)
        for e in raw.get("edges", []):
            if e["from"] == at and e["to"] not in out and e["to"] != node_id:
                out.append(e["to"])
                queue.append(e["to"])
    return out


def _chosen(g: _Graph, node_id: str, results: dict[str, list[dict[str, Any]]], child: str | None = None) -> str:
    """The one file a box hands on to `child`: what it was given, the try dragged onto that line,
    the result picked on the box, or its only result."""
    n = g.nodes[node_id]
    if n["type"] in GIVEN and n["settings"].get("file"):
        return n["settings"]["file"]
    done = [r["file"] for r in results.get(node_id, []) if r.get("status") == "done" and r.get("file")]
    if g.picks.get((node_id, child)) in done:
        return g.picks[(node_id, child)]
    if n.get("picked") in done:
        return n["picked"]
    if len(done) == 1:
        return done[0]
    if not done:
        raise ValueError(f"Run {g.label[node_id]} first: it has made nothing yet.")
    raise ValueError(f"Pick one of {g.label[node_id]}'s {len(done)} results first.")


def _seeds(g: _Graph, path: list[str], results: dict[str, list[dict[str, Any]]], below: str) -> list[dict[str, Any]]:
    """What a run of box `below` begins from, given `path` (the boxes above it, first box first): one
    run, or after a Split, one per prop that came through every box since."""
    split_at = max((i for i, b in enumerate(path) if g.nodes[b]["type"] in FANS), default=None)
    if split_at is None:
        made = {}
        for i, b in enumerate(path):
            if g.nodes[b]["type"] == "views":   # every side it drew goes on, not one of them
                for r in results.get(b, []):
                    side = str(r.get("label") or "").split(" ")[0]
                    if r.get("status") == "done" and r.get("file") and side in VIEW_STEPS:
                        made[side] = r["file"]
                if not any(side in made for side in VIEW_STEPS):
                    raise ValueError(f"Run {g.label[b]} first: it has made nothing yet.")
                continue
            made[MADE_KEY[g.nodes[b]["type"]]] = _chosen(g, b, results, path[i + 1] if i + 1 < len(path) else below)
        return [{"made": made, "label": None}]
    seeds = []
    after_split = path[split_at + 1] if split_at + 1 < len(path) else below
    fan = g.nodes[path[split_at]]["type"]
    name_of = prop_name if fan == "split" else part_slug_of
    carried = g.picks.get((path[split_at], after_split))   # one prop or part dragged onto the line below
    for prop in [r for r in results.get(path[split_at], []) if r.get("status") == "done" and r.get("file")
                 and (not carried or name_of(r["file"]) == name_of(carried))]:
        made, label = {FANS[fan]: prop["file"]}, prop.get("label")
        for b in path[split_at + 1:]:
            hit = next((r for r in results.get(b, []) if r.get("label") == label and r.get("status") == "done"), None)
            if hit is None:
                break
            made[MADE_KEY[g.nodes[b]["type"]]] = hit["file"]
        else:
            seeds.append({"made": made, "label": label})
    if not seeds:
        raise ValueError(f"Run {g.label[path[-1]]} first: it has made nothing yet.")
    return seeds


def plan_from(raw: Any, node_id: str, mode: str, results: dict[str, list[dict[str, Any]]] | None = None,
              recipes: dict[str, Any] | None = None) -> Plan:
    """Run one box from what the boxes above it made last time: `only` that box, `from` that box
    and everything below it, `after` everything below it (once a picture is picked)."""
    if mode not in ("only", "from", "after"):
        raise ValueError("mode is only, from or after")
    graph = clean_graph(raw)
    if not any(n["id"] == node_id for n in graph["nodes"]):
        raise ValueError(f"no box {node_id} on this canvas")
    up = _ancestors(graph, node_id)
    keep = {*up, node_id} | (set(_descendants(graph, node_id)) if mode != "only" else set())
    g = _check(graph, keep, above=set(up) | ({node_id} if mode == "after" else set()))
    results = results or {}
    planner = _Planner(g, recipes)
    if mode == "after":
        starts = planner.step_children(node_id)
        if not starts:
            raise ValueError(f"Nothing comes after {g.label[node_id]}.")
        for c in starts:   # each line may carry its own try
            planner.walk(c, None, False, seeds=_seeds(g, [*up, node_id], results, c))
        return planner.plan()
    if g.nodes[node_id]["type"] in ROOTS:
        planner.walk(node_id, None, False, single=mode == "only")
    elif g.nodes[node_id]["type"] == "parts":   # from its picture, once per part
        planner.walk(node_id, None, False, seeds=_seeds(g, up, results, node_id), single=mode == "only")
    else:
        planner.walk(node_id, None, False, seeds=_seeds(g, up, results, node_id), single=mode == "only")
    if mode == "only":
        planner.step_children(node_id)   # an Export below this box still lists what it makes
    return planner.plan()


def plan_redo(raw: Any, node_id: str, file: str, note: str | None, results: dict[str, list[dict[str, Any]]] | None = None,
              recipes: dict[str, Any] | None = None) -> Plan:
    """One try of a box done over, to take its place. With a note (what is wrong), a picture is
    redrawn from itself as the note says. Without one, the box runs again for that try alone:
    the same picture, part or prop, a new seed. A 3D engine reads no words, so a 3D try only
    gets the second; fix the picture it came from to steer it."""
    graph = clean_graph(raw)
    box = next((n for n in graph["nodes"] if n["id"] == node_id), None)
    if box is None:
        raise ValueError(f"no box {node_id} on this canvas")
    entry = next((r for r in (results or {}).get(node_id, []) if r.get("status") == "done" and r.get("file") == file), None)
    if entry is None:
        raise ValueError("That try is no longer on the box. Look again: the box shows its latest.")
    note, label, name = _clean_text(note, NOTE_LIMIT), entry.get("label"), LABELS[box["type"]]
    if box["settings"].get("file"):
        raise ValueError("That is the file you gave. Fix it where it was made, or give this box another.")
    picture = str(file).lower().endswith(PICTURE_FILES)
    if note:
        if not picture:
            raise ValueError("3D engines do not read words. Fix the picture it came from, then make the 3D model again.")
        up = _ancestors(graph, node_id)
        planner = _Planner(_check(graph, {*up, node_id}, above=set(up)), recipes)
        drawn_by = box["settings"].get("picture_engine")
        planner.stages.append(Stage(id="s1", nodes=[node_id], steps=["fix"], fix_note=note,
                                    seeds=[{"made": {"picture": file}, "label": label}],
                                    redraw_engines={"fix": drawn_by} if drawn_by else {}))
        plan = planner.plan()
    else:
        if box["type"] not in REMAKE:
            raise ValueError(f"{name} makes the same {'picture' if picture else 'model'} each time"
                             + (": say what is wrong to change it." if picture else "."))
        plan = plan_from(graph, node_id, "only", results, recipes)
        stage = plan.stages[0]
        stage.count = 1
        if stage.parts:
            stage.parts = [label] if label else stage.parts[:1]
        elif stage.seeds and any(s.get("label") for s in stage.seeds):
            stage.seeds = [s for s in stage.seeds if s.get("label") == label]
            if not stage.seeds:
                raise ValueError(f"What {name} made {label or 'that try'} from is gone. Run the box above it again.")
    plan.redo = {"node": node_id, "file": file}
    return plan


def copy_settings(box: dict[str, Any], video_box: dict[str, Any]) -> dict[str, Any]:
    """What a Copy a video box copies: its own video and the part it names, or, with no video
    of its own, the Video box's at the head of its line, part and all (the model was built from
    that part's first frame, or from the moment in `pose_at`), and the person picked there.
    The seed is the box's own."""
    source = box if box.get("file") else video_box
    out = {"video": source["file"], **{k: source[k] for k in ("start", "seconds", "person", "pose_at") if k in source}}
    if "seed" in box:
        out["seed"] = box["seed"]
    return out


def doing(line: str) -> str:
    """A plan line as what is happening: "Run 2, once for each part from run 1: 3D model" reads
    "3D model, once for each part from run 1" (canvas.js runBanner says it the same way)."""
    hit = re.match(r"^Run \d+(?:, (.*?))?: (.*)$", line)
    return (f"{hit[2]}, {hit[1]}" if hit[1] else hit[2]) if hit else line


def describe_plan(plan: Plan) -> list[str]:
    """The plan in plain lines, for the canvas to show before it runs. Only stages that make
    something are runs; a picture or model you gave is where they start."""
    by_id = {s.id: s for s in plan.stages}
    index, n = {}, 0
    for stage in plan.stages:
        if stage.steps:
            n += 1
            index[stage.id] = n
    lines = []
    for stage in plan.stages:
        names = " → ".join(plan.labels[i] for i in stage.nodes)
        if stage.fix_note:
            lines.append(f"Fix {(stage.seeds or [{}])[0].get('label') or names}: {stage.fix_note}")
            continue
        if not stage.steps:
            lines.append(f"Starts from {names} you gave")
            continue
        run, after = f"Run {index[stage.id]}", by_id.get(stage.after)
        since = f" from run {index[after.id]}" if after and after.id in index else ""
        if stage.count > 1:
            names += f" ({stage.count} options to pick from)"
        if stage.parts:
            lines.append(f"{run}, once for each of {len(stage.parts)} parts: {names} ({', '.join(stage.parts)})")
        elif stage.seeds and len(stage.seeds) > 1:
            lines.append(f"{run}, once for each of {len(stage.seeds)} props: {names}")
        elif stage.waits_for_pick:
            lines.append(f"{run}, once you pick a picture{since}: {names}")
        elif stage.each_prop:
            lines.append(f"{run}, once for each prop{since}: {names}")
        elif after and after.parts:
            lines.append(f"{run}, once for each part{since}: {names}")
        elif stage.gather:
            lines.append(f"{run}, once with everything{since}: {names}")
        elif since:
            lines.append(f"{run}, from what run {index[after.id]} made: {names}")
        else:
            lines.append(f"{run}: {names}")
    if any("copied" in stage.steps for stage in plan.stages):
        # said before the run, not found out after. Last: the lines above are one per stage, in order
        lines.append(f"Copy a video: {COPY_VIDEO_USE_LIMIT}")
    return lines


def instances(stage: Stage, parent_runs: list[dict[str, Any]], props_of: Callable[[str], list[str] | None]) -> list[dict[str, Any]]:
    """The runs one stage makes: once for a first stage (or once per option a Picture is asked
    for, or once per seed it was given), once per run of the stage before (keeping its label), for
    a stage after a Split once per prop that split made, and for Pick out parts once per part.
    Each starts from `made`. `parent_runs` are the stage before's runs: {"made", "label"}."""
    if stage.gather:   # Put together: one run with every model above it
        runs = stage.seeds if stage.seeds is not None else parent_runs
        files: list[str] = []
        for run in runs:
            made = run["made"]
            files += props_of(made["split"]) or [] if made.get("split") else [made.get("finished") or made.get("model")]
        return [{"made": {}, "label": None, "gather": [f for f in files if f]}]
    if stage.seeds is not None:
        if stage.parts:   # one Pick out parts box run on its own: each part from the picture it was given
            return [{"made": dict(s["made"]), "label": name, "part": name} for s in stage.seeds for name in stage.parts]
        return [{"made": dict(s["made"]), "label": s.get("label")} for s in stage.seeds]
    if stage.after is None:
        if stage.count > 1:
            return [{"made": dict(stage.made), "label": f"Option {i}"} for i in range(1, stage.count + 1)]
        return [{"made": dict(stage.made), "label": None}]
    runs = []
    for parent in parent_runs:
        made, label = parent["made"], parent.get("label")
        if stage.parts:
            runs += [{"made": dict(made), "label": name, "part": name} for name in stage.parts]
        elif stage.each_prop:
            for prop in props_of(made.get("split", "")) or []:
                if stage.only_prop and prop_name(prop) != stage.only_prop:
                    continue
                runs.append({"made": {"finished": prop}, "label": PurePosixPath(prop).parent.name})
        elif stage.only_part and slugged(label or "") != stage.only_part:
            continue   # one part dragged onto the line: the others stop here
        else:
            runs.append({"made": dict(made), "label": label})
    return runs


def part_names(text: Any) -> list[str]:
    """The parts a Pick out parts box asks for: one per line or comma, each once."""
    names = [" ".join(p.split())[:60] for line in str(text or "").splitlines() for p in line.split(",")]
    return list(dict.fromkeys(n for n in names if n))


def slugged(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")


def part_slug_of(file: str) -> str:
    """The part a picked-out picture shows, from its folder (`left-hand__part__<time>/...`)."""
    return PurePosixPath(str(file)).parent.name.split("__part__")[0]


def prop_name(file: str) -> str:
    """A split prop's name, from its file (props/<run>/finished/<name>/<name>_LOD0.glb). A sheet split
    again names the same prop the same, so a line can keep one prop across runs."""
    return PurePosixPath(str(file)).parent.name


def split_props(output: Path, split_dir: str) -> list[str]:
    """The finished props of one split, as paths in output/: each prop's LOD0, by name."""
    if not _inside_output(split_dir):
        return []
    finished = output / split_dir / "finished"
    try:
        found = sorted(p for p in finished.iterdir() if (p / f"{p.name}_LOD0.glb").is_file())
    except OSError:
        return []
    return [f"{split_dir}/finished/{p.name}/{p.name}_LOD0.glb" for p in found]


# ---------------------------------------------------------------- running a graph
@dataclass
class GraphRun:
    graph_id: str | None
    name: str
    plan: Plan
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "running"
    stage: int = 0
    chains: list[str] = field(default_factory=list)
    current_chain: str | None = None
    results: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    error: str = ""
    cancel_requested: bool = False
    again: bool = False          # a box made again: its new tries join the old ones
    started: float = field(default_factory=time.time)
    # a queued run: what was asked for, planned only at its turn (from what the runs before it made)
    request: dict[str, Any] = field(default_factory=dict)
    position: int = 0            # its place in the queue, 1 first
    after: str = ""              # the canvas running when it was queued
    lane: str = "main"           # "side": tool boxes only, beside a model run (GraphRunner.lanes)

    def doing(self) -> str:
        """What the run is on now, in the plan's words: "3D model, once for each of 3 parts"."""
        lines = describe_plan(self.plan)
        return doing(lines[min(self.stage, len(lines) - 1)]) if lines else "starting"

    def waiting_for_pick(self) -> list[str]:
        """The Picture boxes whose options wait for you to pick one."""
        by_id = {s.id: s for s in self.plan.stages}
        return list(dict.fromkeys(by_id[s.after].nodes[-1] for s in self.plan.stages if s.waits_for_pick))

    def to_dict(self) -> dict[str, Any]:
        results = {k: list(v) for k, v in self.results.items()}
        for export, source in self.plan.exports.items():
            results[export] = list(results.get(source, []))
        if self.status == "queued":
            what = self.request.get("label") or "every box"
            return {"id": self.id, "graph": self.graph_id, "name": self.name, "status": "queued", "stage": 0, "stages": [],
                    "plan": [f"Queued: {what}, after “{self.after}” ends"], "chains": [], "current_chain": None,
                    "results": {}, "error": "", "waiting_for_pick": [], "again": False, "redo": None, "elapsed": 0,
                    "queued_for": self.request.get("node"), "mode": self.request.get("mode"), "position": self.position,
                    "lane": self.lane}
        return {"id": self.id, "graph": self.graph_id, "name": self.name, "status": self.status,
                "stage": self.stage, "stages": [s.to_dict() for s in self.plan.stages],
                "plan": describe_plan(self.plan), "chains": list(self.chains),
                "current_chain": self.current_chain, "results": results, "error": self.error,
                "waiting_for_pick": self.waiting_for_pick(), "again": self.again, "redo": self.plan.redo, "lane": self.lane, "elapsed": round(time.time() - self.started, 1)}


@dataclass
class Lane:
    """One run at a time, and the runs waiting their turn behind it."""

    queue: list[GraphRun] = field(default_factory=list)
    working: bool = False


def is_side_plan(plan: Plan) -> bool:
    """A plan of tool boxes only (activity_api.SIDE_STEPS): it may run beside a model run."""
    steps = {step for stage in plan.stages for step in stage.steps}
    return bool(steps) and steps <= SIDE_STEPS


def _request_boxes(request: dict[str, Any]) -> set[str]:
    """The boxes a queued run will run (canvas.js queuedBoxes says the same)."""
    graph, node, mode = request.get("graph") or {}, request.get("node"), request.get("mode")
    if not node:
        return {n["id"] for n in graph.get("nodes", [])}
    below = set(_descendants(graph, node))
    return {node} | below if mode == "from" else below if mode == "after" else {node}


class GraphRunner:
    """Runs a graph's stages one after another, each through the studio's ChainRunner."""

    def __init__(self, output: Path, chains: ChainRunner, *, recipes: dict[str, Any] | None = None,
                 poll: float = 2.0, sleep: Callable[[float], None] = time.sleep, random: Callable[[], int] | None = None):
        self.output, self.chains = output, chains
        self.recipes = recipes if recipes is not None else _load_recipes()
        self.poll, self.sleep = poll, sleep
        self.random = random or (lambda: int.from_bytes(os.urandom(3), "big"))
        self.runs: dict[str, GraphRun] = {}
        # Two lanes, each one run at a time with a queue behind it: "main" for anything, "side" for
        # runs of tool boxes only (Quad remesh, Save as...), which go beside a model run (SIDE_STEPS).
        self.lanes: dict[str, Lane] = {"main": Lane(), "side": Lane()}
        self.lock = threading.Lock()

    @property
    def queue(self) -> list[GraphRun]:
        """Every run waiting its turn, the main lane's first."""
        return [*self.lanes["main"].queue, *self.lanes["side"].queue]

    def running(self, lane: str = "main") -> GraphRun | None:
        return next((r for r in self.runs.values() if r.status == "running" and r.lane == lane), None)

    def busy(self) -> bool:
        """The main lane is taken: a run asked for now may have to wait."""
        return self.lanes["main"].working

    def view(self, run: GraphRun | None) -> dict[str, Any] | None:
        """A run as the canvas reads it, with the step its chain is on now ("now")."""
        if run is None:
            return None
        chain = self.chains.chains.get(run.current_chain) if run.current_chain else None
        return {**run.to_dict(), "now": chain.current if chain is not None else None}

    def plan(self, graph: dict[str, Any], node: str | None = None, mode: str = "all", *,
             redo_try: str | None = None, note: str | None = None) -> Plan:
        if node is None or mode == "all":
            return plan_graph(graph, self.recipes)
        results = (graph.get("last_run") or {}).get("results") or {}
        if redo_try:
            return plan_redo(graph, node, redo_try, note, results, self.recipes)
        return plan_from(graph, node, mode, results, self.recipes)

    def start(self, graph: dict[str, Any], *, node: str | None = None, mode: str = "all", client: str | None = None,
              again: bool = False, redo_try: str | None = None, note: str | None = None, background: bool = True,
              before_stage: Callable[[GraphRun, int], Any] | None = None) -> GraphRun:
        name = _clean_text(graph.get("name"), NAME_LIMIT) or "Canvas"
        ask = {"node": node, "mode": mode, "again": again, "redo_try": redo_try, "note": note,
               "client": client, "before_stage": before_stage}
        with self.lock:
            try:
                plan = self.plan(graph, node, mode, redo_try=redo_try, note=note)
            except ValueError:
                # the box above may still be making it: wait behind the run that is, planned at its turn
                lane = self._making(graph)
                if lane is None:
                    raise              # nothing is: refused here, before anything starts
                return self._enqueue(graph, name, lane, **ask)
            lane = "side" if is_side_plan(plan) and not self._waits_on_live(graph, plan, node, mode) else "main"
            if self.lanes[lane].working:   # that lane is busy: this run waits its turn there
                return self._enqueue(graph, name, lane, **ask)
            run = GraphRun(graph_id=graph.get("id"), name=name, plan=plan, lane=lane,
                           again=again and mode == "only" and not redo_try)
            self._keep(run)
            self.lanes[lane].working = True
        work = lambda: self._work(run, client, before_stage)
        if background:
            threading.Thread(target=work, daemon=True, name=f"graph-{run.id[:8]}").start()
        else:
            work()
        return run

    def _keep(self, run: GraphRun) -> None:
        """Remember a run to be read back; finished ones beyond KEEP_RUNS are let go, never a live one."""
        done = sorted((r for r in self.runs.values() if r.status not in ("running", "queued")), key=lambda r: r.started)
        live = [r for r in self.runs.values() if r.status in ("running", "queued")]
        self.runs = {r.id: r for r in [*done[-(KEEP_RUNS - 1):], *live]} | {run.id: run}

    def _making(self, graph: dict[str, Any]) -> str | None:
        """The lane a run asked for now should wait in when it cannot be planned yet: the main one
        if it is busy, else the side one if that is working on this canvas, else None."""
        if self.lanes["main"].working:
            return "main"
        side = [self.running("side"), *self.lanes["side"].queue]
        return "side" if any(r is not None and r.graph_id == graph.get("id") for r in side) else None

    def _waits_on_live(self, graph: dict[str, Any], plan: Plan, node: str | None, mode: str) -> bool:
        """Whether a run starts from, or runs, a box of the same canvas that a run going or queued
        will make: then it goes after that run, not beside it, so it works on the new file."""
        live: set[str] = set()
        for r in self.runs.values():
            if r.graph_id != graph.get("id"):
                continue
            if r.status == "running":
                live |= {n for stage in r.plan.stages for n in stage.nodes}
            elif r.status == "queued":
                live |= _request_boxes(r.request)
        reads = set(_ancestors(graph, node)) | ({node} if mode == "after" else set()) if node else set()
        return bool(live & (reads | {n for stage in plan.stages for n in stage.nodes}))

    def _enqueue(self, graph: dict[str, Any], name: str, lane: str, **request: Any) -> GraphRun:
        queue = self.lanes[lane].queue
        key = (graph.get("id"), request["node"], request["mode"], request["redo_try"], request["note"], request["again"])
        same = next((q for q in self.queue if q.request.get("key") == key), None)
        if same is not None:   # asked again: it keeps its place
            return same
        box = next((n for n in graph.get("nodes", []) if n.get("id") == request["node"]), None)
        label = LABELS.get(box["type"], "a box") if box else None
        ahead = self.running(lane)
        run = GraphRun(graph_id=graph.get("id"), name=name, plan=Plan(stages=[], exports={}, labels={}, types={}),
                       status="queued", lane=lane, request={**request, "key": key, "graph": graph, "label": label},
                       after=ahead.name if ahead else (queue[-1].name if queue else name))
        queue.append(run)
        self._number()
        self._keep(run)
        return run

    def _number(self) -> None:
        for lane in self.lanes.values():
            for i, q in enumerate(lane.queue, 1):
                q.position = i

    def _work(self, run: GraphRun | None, client: str | None, before_stage) -> None:
        """Run `run`, then each run queued in its lane in turn until that queue is empty."""
        lane = self.lanes[run.lane] if run is not None else None
        while run is not None:
            if run.status == "queued":
                self._begin(run)
            if run.status == "running":
                self._run(run, client, before_stage)
            with self.lock:
                run = lane.queue.pop(0) if lane.queue else None
                self._number()
                if run is None:
                    lane.working = False
                else:
                    client, before_stage = run.request.get("client"), run.request.get("before_stage")

    def _begin(self, run: GraphRun) -> None:
        """A queued run's turn: plan it from the canvas as it is now (with what the runs before it
        made), or say why it cannot run."""
        ask = run.request
        try:
            graph = ask["graph"]
            if run.graph_id:
                try:
                    graph = get_graph(self.output, run.graph_id)   # saved since: its latest boxes and results
                except ValueError:
                    pass   # never saved: as it was asked for
            run.plan = self.plan(graph, ask["node"], ask["mode"], redo_try=ask["redo_try"], note=ask["note"])
            run.again = ask["again"] and ask["mode"] == "only" and not ask["redo_try"]
            run.started, run.status = time.time(), "running"
        except ValueError as exc:
            run.status, run.error = "error", str(exc)

    def cancel(self, run_id: str) -> bool:
        run = self.runs.get(run_id)
        with self.lock:
            if run is not None and run in self.lanes[run.lane].queue:   # not started: it just leaves the queue
                self.lanes[run.lane].queue.remove(run)
                self._number()
                run.status = "cancelled"
                return True
        if run is None or run.status != "running":
            return False
        run.cancel_requested = True
        if run.current_chain:
            self.chains.cancel(run.current_chain)
        return True

    def _run(self, run: GraphRun, client: str | None, before_stage) -> None:
        made_by: dict[str, list[dict[str, Any]]] = {}   # stage id -> its runs: {"made", "label"}
        waiting: set[str] = set()                        # stages that wait for a picture to be picked
        failed = False
        try:
            for index, stage in enumerate(run.plan.stages):
                run.stage = index
                if before_stage:
                    before_stage(run, index)
                if run.cancel_requested:
                    break
                if stage.waits_for_pick or stage.after in waiting:
                    waiting.add(stage.id)
                    self._mark(run, stage, "waiting")   # runs once you pick (Run after on the Picture)
                    continue
                if stage.after is not None and not made_by.get(stage.after):
                    self._mark(run, stage, "skipped")   # the stage it starts from made nothing
                    continue
                made_by[stage.id] = []
                jobs = instances(stage, made_by.get(stage.after, []), lambda d: split_props(self.output, d))
                if not jobs:
                    self._mark(run, stage, "skipped")   # a split that made no props
                if not stage.steps:   # nothing to make: a picture or model you gave, handed on as it is
                    for job in jobs:
                        made_by[stage.id].append({"made": job["made"], "label": job["label"]})
                        for node_id in stage.nodes:
                            self._add(run, node_id, {"status": "done", "file": job["made"].get(MADE_KEY[run.plan.types[node_id]])})
                    continue
                for job in jobs:
                    if run.cancel_requested:
                        break
                    chain = self._chain(run, stage, job, client)
                    if chain is None:
                        break
                    self._results(run, stage, chain, job["label"], job["made"])
                    if chain.status == "done":
                        made_by[stage.id].append({"made": {k: v for k, v in chain.made.items() if v}, "label": job["label"]})
                    else:
                        failed = True
                        run.error = run.error or chain.error
            run.status = "cancelled" if run.cancel_requested else "error" if failed else "done"
        except Exception as exc:   # a graph run must end, never hang as "running"
            run.status, run.error = "error", str(exc)
        finally:
            run.current_chain = None
            _keep_run(self.output, run.graph_id, {"status": run.status, "results": run.to_dict()["results"],
                                                   "error": run.error, "finished": int(time.time())}, again=run.again,
                  redo=run.plan.redo)

    def _chain(self, run: GraphRun, stage: Stage, job: dict[str, Any], client: str | None) -> Chain | None:
        title = f"{run.name} · {job['label']}" if job["label"] else run.name
        while True:
            if run.cancel_requested:
                return None
            picture = ({**stage.picture_settings, "seed": self.random()} if "picture" in stage.steps
                       else {"seed": self.random()} if {"part", "fix"} & set(stage.steps) else {})
            made = {**job["made"], **({"picture": stage.paint_from} if stage.paint_from else {})}
            chain = Chain(title=title, steps=list(stage.steps), want=stage.want, prompt=stage.prompt,
                          engine=stage.engine, first_move=stage.first_move, picture_engine=stage.picture_engine,
                          picture_settings=picture, finish_settings=dict(stage.finish_settings),
                          split_settings=dict(stage.split_settings), rig_settings=dict(stage.rig_settings),
                          move_settings=dict(stage.move_settings), made=made, client=client,
                          video_settings=dict(stage.video_settings),
                          # a new seed each run unless the box names one: making it again is another try
                          copy_settings=({"seed": self.random(), **stage.copy_settings} if stage.copy_settings else {}),
                          part_name=job.get("part"), tool_settings=dict(stage.tool_settings),
                          gather=list(job.get("gather") or []), four_views=stage.four_views, fix_note=stage.fix_note,
                          redraw_engines=dict(stage.redraw_engines),
                          model_seed=self.random() if {"model", "repaint"} & set(stage.steps) else None)
            run.current_chain = chain.id
            try:
                self.chains.submit(chain, background=False)
            except RuntimeError:     # someone else's run is going: wait for it, as a queue would
                run.current_chain = None
                self.sleep(self.poll)
                continue
            except ValueError as exc:
                chain.status, chain.error = "error", str(exc)
            run.chains.append(chain.id)
            run.current_chain = None
            return chain

    def _results(self, run: GraphRun, stage: Stage, chain: Chain, label: str | None,
                 given: dict[str, str] | None = None) -> None:
        """What each box of the stage made in this run, or why it did not."""
        for node_id in stage.nodes:
            kind = run.plan.types[node_id]
            if kind == "views":   # the three sides it drew, each its own result
                for side in VIEW_STEPS:
                    if side in chain.done and chain.step_made.get(side):
                        self._add(run, node_id, {"status": "done", "file": chain.step_made[side], "label": f"{side} view"})
                    elif chain.status != "done" and chain.current == side:
                        self._add(run, node_id, {"status": chain.status, "error": chain.error, "label": f"{side} view"})
                continue
            step = "fix" if stage.fix_note else STEP.get(kind)
            # each box its own step's file (a remesh and an unwrap both write "model"); a box with no
            # step (a picture or model you gave) its own file
            file = chain.step_made.get(step) if step in stage.steps else (given or {}).get(MADE_KEY[kind]) or chain.made.get(MADE_KEY[kind])
            if kind == "split" and step in chain.done:
                for prop in split_props(self.output, file or ""):
                    self._add(run, node_id, {"status": "done", "file": prop, "label": PurePosixPath(prop).parent.name,
                                             "dir": file})
                continue
            if file and (step in chain.done or step not in stage.steps):
                entry = {"status": "done", "file": file}
            elif chain.status != "done" and chain.current == step:
                entry = {"status": chain.status, "error": chain.error}
            else:
                entry = {"status": "skipped"}
            if label:
                entry["label"] = label
            self._add(run, node_id, entry)

    def _mark(self, run: GraphRun, stage: Stage, status: str) -> None:
        for node_id in stage.nodes:
            self._add(run, node_id, {"status": status})

    @staticmethod
    def _add(run: GraphRun, node_id: str, entry: dict[str, Any]) -> None:
        run.results.setdefault(node_id, []).append(entry)


UPLOAD_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
UPLOAD_LIMIT = 50 * 1024 * 1024
MODEL_UPLOAD_LIMIT = 300 * 1024 * 1024


def keep_model_upload(output: Path, name: str, data: bytes) -> str:
    """A GLB dropped on a Your 3D model box, kept as `uploads/<name>__<id>/<same>.glb`: its own
    folder, so the Library lists it as a model like any other. Returns that path."""
    if Path(name or "").suffix.lower() != ".glb":
        raise ValueError("Pick a GLB model (other types can be saved as GLB in Blender).")
    if not data or len(data) > MODEL_UPLOAD_LIMIT:
        raise ValueError("That model is empty or over 300 MB.")
    if data[:4] != b"glTF":
        raise ValueError("That file is not a GLB model we can read.")
    stem = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower()).strip("-")[:40] or "model"
    folder = f"{stem}__{os.urandom(4).hex()}"
    path = output / "uploads" / folder / f"{folder}.glb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return f"uploads/{folder}/{folder}.glb"


def keep_upload(output: Path, name: str, data: bytes) -> str:
    """A picture dropped on a Picture box, kept under output/images/uploads/ (where Create keeps
    its uploads) so the run can name it by path. Returns that path."""
    import io

    from PIL import Image

    suffix = Path(name or "").suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        raise ValueError("Pick a PNG, JPG or WebP picture.")
    if not data or len(data) > UPLOAD_LIMIT:
        raise ValueError("That picture is empty or over 50 MB.")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            opened.verify()
    except Exception as exc:
        raise ValueError(f"That file is not a picture we can read: {exc}") from exc
    stem = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower()).strip("-")[:40] or "upload"
    relative = f"images/uploads/{stem}__{os.urandom(4).hex()}{suffix}"
    path = output / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return relative


def box_types() -> dict[str, Any]:
    """Every box type for agents: its name, what it takes and makes, and the settings it keeps."""
    def kind(spec: tuple) -> Any:
        if spec[0] == "choice":
            return {"one_of": list(spec[1:])}
        if spec[0] in ("int", "float"):
            return {spec[0]: [spec[1], spec[2]]}
        return spec[0]
    return {"types": {t: {"label": LABELS[t], "takes": list(TAKES[t]), "makes": MAKES[t],
                          "settings": {k: kind(v) for k, v in SETTINGS[t].items()}} for t in LABELS},
            "notes": ["A canvas starts at a picture, asset or video box; every other box has exactly one line in.",
                      ("A video box holds an uploaded video (MP4, MOV or WEBM, up to 200 MB) and makes a picture: the "
                       "first frame of the part that starts at `start`, cut out. A 3D model built from it stands as "
                       "the video starts. Parts that touch in that frame come out joined and stretch when they part: then set `pose_at`, "
                       "a second of the video where they are clear (counted from the start of the video, not of the part), and the model is built from "
                       "that moment instead. The whole part is still copied. Checking the canvas says when a hand touches, and which moment is better: "
                       "ask the user before setting it."),
                      ("A copyvideo box makes a model or a finished model move as the subject in a video moves. With "
                       "no `file` of its own it copies the video box at the head of its line, part and all. The model "
                       "must be standing like the first frame. " + COPY_VIDEO_USE_LIMIT + " That covers what it "
                       "makes: tell the user before running it."),
                      ("When a video shows two or more people, a video or copyvideo box needs `person`: 1 is the one "
                       "on the left, counting to the right, in the first frame of the part. Without it the check and "
                       "the run are refused, saying who is there. Ask the user who; never pick for them."),
                      "A Picture with count 2-4 makes options; the boxes below wait until one is picked.",
                      "A box after a split runs once for each prop.",
                      ("Save as format fbx_unreal is FBX for Unreal. Sized and turned for Unreal Engine, so moves play "
                       "at the right size. Pick it if the model goes into Unreal; fbx is for everything else."),
                      ("Save as format obj is OBJ. Shape and pictures in one zip: no rig, no moves. Pick it for a tool that "
                       "cannot read FBX. The file it makes is a .zip: the .obj, its .mtl, the pictures and a licence record.")]}
