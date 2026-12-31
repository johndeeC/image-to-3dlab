# Canvas: draw the steps, then run them

The **Canvas** (in the menu, under Create and Sound) is a board where you place step boxes (*nodes* in
code), join them with lines, and run them. It is Create with the steps laid out in the
open, so a plan can branch: one picture into two 3D engines, or one sheet of nine into nine
props that each get rigged.

Nothing new makes anything. Every box is a step the studio already runs, and a canvas
runs as ordinary runs through the same runner Create uses (`viewer/activity_api.py`).
Each run lands in the Library and the activity history like any other.

## The boxes

| Box | Takes | Makes | Runner step |
|-----|-------|-------|-------------|
| Picture | nothing: a description, or a picture you upload or pick from the Library | a picture | `picture` (skipped for one you gave) |
| Your 3D model | nothing: a model picked from the Library, or a GLB you upload | a 3D model | none; it starts the run with that file |
| Video | nothing: a video you upload (MP4, MOV or WEBM) | a picture: its first frame, cut out | `frame` (`/api/tool/frame`) |
| Front + back | a picture | a front and back picture | `back`; only the Best detail engine uses the back |
| Pick out parts | a picture | each part you name, redrawn on its own | `part`, once per name (`/api/image/part`) |
| Four views | a picture | its left, back and right drawn too | `left`, `back`, `right` (the back-view job, per side) |
| Cut out background | a picture | the picture with its background taken off | `cutout` (the background remover; `/api/tool/cutout`) |
| Repaint | a model, a game-ready model, or props | the same shape, painted again from a picture | `repaint`: the Hunyuan3D-MLX paint stage (`scripts/hunyuan_mlx_retexture.py`) |
| Quad remesh | a model, a game-ready model, or props | the shape rebuilt as tidy four-sided faces, texture carried over | `remesh` (`scripts/blender_retopo_bake.py`) |
| UV unwrap | a model, a game-ready model, or props | the texture laid out in large clean pieces | `unwrap` (`scripts/blender_reunwrap_bake.py`) |
| Put together | every model coming in | one file with each model side by side | `combine`, once with everything (`scripts/blender_combine_parts.py`) |
| Save as | any model | an FBX, FBX for Unreal or USDZ file, or an OBJ in a zip, to download | `export` (`scripts/blender_convert.py`) |
| 3D model | a picture, or a front and back | a 3D model | `model`, with the box's engine |
| Split into props | a 3D model of a sheet | finished props, named if you name them | `split` |
| Finish | a 3D model | a game-ready model | `finished`, with the box's choices |
| Rig | a 3D model, a game-ready model, or props | a rigged model | `rigged` |
| Move | a rigged model | a moving model | `animated`, with the box's move |
| Copy a video | a 3D model or a game-ready model | a moving model | `copied` (`/api/copy-video`); research and learning use only |
| Export | anything with a 3D model | nothing new: lists the files to take | none |

**Drawn by.** A Picture box's menu names the engine it would pick ("Pick for me: Quick
pictures · FLUX.2 [klein] 4B"): the suggested one if it is set up, else the first that is.
Front + back, Pick out parts and Four views have the menu too, listing only engines that
can redraw a picture. Left on Pick for me, they keep the engine that drew the picture, so
one model's pictures match; a choice is an ask (`engine`), and a fix of their tries uses it
as well (`Stage.redraw_engines`).

Each box keeps the choices Create and an asset's own steps offer, the main one on show and the
rest under **More settings** (`viewer/studio/canvas-settings.js`):

- **Picture**: what to draw, what it is for (a character, one prop, a sheet of nine, just a
  picture), how many options to draw (1–4), its shape, and which picture engine draws it.
  What it is for picks the wording added (`image_to_3dlab/prompt_recipes.json`) and
  Finish's defaults: a character is 1.8 m tall, and a prop stands upright.
- **3D model**: the engine, named by what it does and then by its own name ("Best detail ·
  Pixal3D", "Fastest, rough · Stable Fast 3D"), with a line under the menu on what the chosen
  one is good for. The picture engine menu works the same way.
- **Finish**: detail (triangles), texture size, surface maps, Pixel Match, clean-up, height
  and standing upright. Create puts triangle count and texture size on Finish, not on the
  3D model, so the canvas does too.
- **Split into props**: the props' names, one each, in reading order.
- **Rig**: bone names (numbered, or Unity Humanoid). **Move**: the move, speed, on the spot.

The server keeps the same list (`graph_api.SETTINGS`) and drops any value that does not
fit. A test checks the two lists agree, key for key and choice for choice.

## How a box looks

Each box is a **tile**: what it made, large, with a small coloured tag on top naming it (a
Picture's tag is its first words), as on Tripo's canvas. The colour says what kind of step
it is: drawing (blue), shape (purple), finishing (teal), moving (orange), files you bring
(grey). Before it has made anything, a tile shows its own words. Lines meet the tiles
side-on, thin and dashed.

**Prompt → 4 pictures → carry on from each.** A box with several tries (a Picture asked for
4, or Make another) lays each try out as a **tile of its own** in a column beside it, joined
to it by faint lines, each with its own dot. Draw a line from any one's dot, or drag the
picture itself, to make the next step from that one: one 3D model from picture 2, another
from picture 4. The box shows its words, or the one picked. When the tries arrive, the
boxes after it move right to make room. A box whose results all carry on together (a
Split's props, and every box below a Split) shows them as a mosaic instead.

Click a box to open the **side panel**: its settings, **Run this box**, **Make another**,
**Run from here**, and every try. The tile itself stays a picture. On a phone the panel slides up
from the bottom; **Taller** gives it more room.

## Getting about and editing

- **Zoom**: wheel, pinch, Cmd + / Cmd −, or the − 100% + buttons. **Fit** (Cmd 0) shows
  everything. **Pan**: hold Space and drag, drag with the middle button, scroll with two
  fingers, or pick the **Hand** (H). **Pointer** (V) picks and moves boxes.
- **Add a box**: double-click the board, press Tab, or **Add**. The same menu adds a
  ready-made line of boxes (Moving character, Nine props, Parts by name, Two engines). An empty
  canvas offers those first.
- **Drop a line on empty board** to get a menu of only the boxes that take what that box
  makes. The one you pick arrives already joined.
- **Choose**: click, Shift/Cmd-click, or drag a rectangle; Cmd A for all. Delete removes;
  Cmd C / Cmd V copy and paste with the lines between them; Cmd Z / Cmd Shift Z undo and
  redo (one drag, or one word typed, is one step).
- **Cmd L** joins the chosen boxes left to right where they fit. **Cmd G** puts them in a
  named frame, Cmd Shift G takes it off; drag a frame by its name bar to move it all.
- The **⋯** menu has the rest: how it will run, **Tidy the layout** (Alt Shift F), **Hide the
  lines**, a new canvas, and deleting this one. **?** lists every shortcut (`viewer/studio/canvas-keys.js`; the panel is drawn from that table).
- **On a phone**: one finger moves the board, two zoom it.

## The format

Saved in `output/.graphs.json`, beside the run history (`.activity.jsonl`) and the kits
(`.kits.json`). It only names steps and files, never copies them.

```json
{"graphs": [{
  "schema": 2, "id": "graph-1a2b3c4d", "name": "Knight and gear", "updated": 1763190000,
  "nodes": [
    {"id": "n1", "type": "picture", "x": 40, "y": 80, "settings": {"prompt": "a rune knight", "goal": "character", "count": 3},
     "picked": "images/rune-knight__b2.png"},
    {"id": "n2", "type": "model",   "x": 300, "y": 80, "settings": {"engine": "pixal3d"}},
    {"id": "n3", "type": "finish",  "x": 560, "y": 80, "settings": {"detail": "hero", "texture_size": 1024}}
  ],
  "edges": [{"from": "n1", "to": "n2", "file": "images/rune-knight__b2.png"}, {"from": "n2", "to": "n3"}],
  "groups": [{"id": "g1", "label": "Body", "nodes": ["n2", "n3"]}],
  "last_run": {"status": "done", "results": {"n2": [{"file": "pixal3d/.../model.glb", "status": "done"}]}}
}]}
```

- Every box has at most one line in; a Picture or Your 3D model has none. A box may have any
  number of lines out: that is the branching.
- `picked` is the try that carries on from a box with several. A line's own `file`, when it
  has one, wins: it is the try dragged onto that line.
- `groups` are the frames. Where you left the board (zoom and pan) is kept in each browser, not
  here: two tabs on one board would otherwise refuse each other's saves over a pan. `view`
  is still read if present, and ignored.
- `last_run` is what each box made last time. Running one box replaces only that box's part.
- A half-drawn canvas saves fine; it is checked in full when it runs.
- `updated` is the version. A save that brings an older one is refused (409), so the studio
  tab and an agent never overwrite each other's change: the tab then shows the newer one.
- Schema 1 (round one) still reads. Schema 2 only added `groups`, `picked`, `view` and typed
  settings.

## From a canvas to runs

`viewer/graph_api.py` turns a canvas into **stages**: one stage is one ordinary run, a
`Chain` with a list of steps. `plan_graph()` applies these rules:

1. Start at each Picture or Your 3D model box and walk down the lines.
2. While a box has exactly one line out to a step box, the next box joins the same stage.
   Picture → 3D model → Finish → Rig → Move is **one** run, as Create would send it.
3. A box with two or more lines out ends its stage. Each line starts a stage that begins
   from what the first one made (the runner's `made`), so the shared part runs once.
4. A Split ends its stage, and the stages after it run **once per prop**.
5. A Picture asked for 2–4 options ends its stage too, and draws that many. The stages after
   it **wait for a pick**.
6. Export boxes are not steps. They hang off a box and list its files.

Stages run one after another, a parent before its children (the studio makes one thing at
a time). A failed stage skips what hangs off it; other branches still run. Stop ends the
running step and skips the rest. The run lives on the server (`GraphRunner`): closing the
tab does not stop it.

### Tries: look, make another, carry on from one

Each box shows what it made as thumbs. **Click** one for a quick view over the canvas: a
picture large, or a 3D model you can turn (`viewer/studio/canvas-peek.js`). **Make
another** in a box's ▶ menu adds a new try beside the old ones instead of replacing them.
A Picture with 2–4 options gives you tries from the start.

**Drag** a try out of its box to carry on from it:

- onto empty board, for a menu of only the boxes that take it (3D model, Front + back…).
  The new box arrives joined, and its line carries that try. From a mosaic this takes one
  part: a Rig dragged out of a Split's sword rigs the sword alone, even after Run all splits
  the sheet again (the line keeps the part by its name);
- onto a box that takes it, to join them, or to change which try that line carries.

So one Picture box can feed Option 1 to one 3D model box and Option 3 to another. The try
lives on the line (`"file"` on the edge), not the box, so each branch keeps its own.
**Use this one** in the quick view sets the box's pick for lines that carry none. A new box
is not run on its own; press its ▶. Run all makes everything fresh, so it does not use the
tries on the lines.

### Fix one try

A try that came out wrong is done over **in its place**, from its quick view:

- **What's wrong?** (pictures): say it ("make the cape dark red", "add a visor"), then **Fix
  it**. The picture is drawn again from itself with that change, the rest kept
  (`/api/image/fix`, the picture engine's edit). It works on any picture a box made: an
  option, a picked-out part, a side view, a cut-out.
- **Make this one again** (Picture, Pick out parts, 3D model, Repaint): the same box makes
  that one try again with a new seed, for that part or prop alone.

A 3D engine reads no words, so a 3D try only gets the second. To change how it looks, fix
the picture it came from, then make it again, or pick another engine in the box. A tool box
(Quad remesh, Cut out…) makes the same file each time, so only its pictures take a fix.

The new try keeps the old one's name and place; the lines and the pick that carried the old
one carry the new one, and the boxes below keep what they made until you run them. A fix
that fails leaves the old try. The try remembers what it replaced (`"was"`). The run is
`{"node", "mode": "only", "try": file, "note"?}` (`graph_api.plan_redo`).

### One box at a time

Each box has a **▶** with **Run this box** and **Run from here**. `plan_from(graph, box,
mode)` starts from what the boxes above it made last time: their only result, or the one
picked. Those boxes don't run again, so their own settings aren't checked. Below a Split it
runs once for each prop that got that far. Picking a Picture option shows **Carry on with
this one**, which runs everything below it (mode `after`).

### The queue

One canvas run goes at a time. A run asked for while another goes (a ▶, Run all, a fix, an
agent's `run_canvas`) joins a **queue** and starts by itself when the one before it ends.
It is planned only at its turn, from the canvas as saved then, so a 3D model box queued
behind the Pick out parts run above it starts from the parts that run made. A box in line
shows **Queued (2)**, dashed; only boxes a run will reach show **Waiting**. The line above
the board counts the queue, and a queued box's ▶ menu has **Take out of the queue**. Asking
for the same run twice keeps one place. One that cannot run at its turn says why, and the
next still goes. `GET /api/graph-runs` lists `running`, `side` and `queued`.

**The side lane.** A run of tool boxes only (Cut out background, Quad remesh, UV unwrap,
Save as, Put together: `activity_api.SIDE_STEPS`) does not wait behind a model run: it goes
**beside** it, in a second lane with its own queue. Blender and the background remover
barely touch what a picture or 3D engine needs, while two big models at once would share
one graphics chip and the memory, and neither would finish sooner. A tool run that starts
from a box a run is still making (or will make, queued) waits behind that run instead, so
it works on the new file. The line above the board names both runs ("· beside it: Quad
remesh → Save as") and can stop either. The studio's chain runner takes one main chain and
one tool chain at once (`ChainRunner.can_start`); a picture flip (the right of Four views)
never waits behind a tool job.

### Fan-out: one sheet, many props

```
Picture (sheet of nine) → 3D model → Split into props ─┬→ Rig
                                                       └→ Export
```

Run 1 is Picture → 3D model → Split; the split's props land under
`output/props/<run>/finished/`, and the runner records that folder as `made["split"]`.
Run 2 rigs each prop, once per prop. Export lists every prop.

### Pick out parts (element extraction)

```
Picture (a knight) → Pick out parts (helmet, sword, left hand) → 3D model → Finish
```

**Pick out parts** takes a picture and a list of names. For each name the picture engine
that draws backs from fronts redraws just that part of your picture, on its own, plain
background (`image_api.part_prompt`, `start_part`). Each part lands as its own picture in
the Library (`images/<part>__part__<time>/`), and on the canvas as its own tile beside the
box. The boxes after it run once for each part, so a 3D model box makes one model per part;
drag one part's tile onto a box to carry on from that part alone (the line keeps the part
by name, so Run all redraws it and still carries on from it). Names on a Split still work
too, for a sheet drawn as nine parts.

## Video and Copy a video

Two boxes make a model move the way the subject in a video moves ([copy-video.md](copy-video.md)).
**What they make is for research and learning use only, never for money**: Meta's licence
does not let you sell it, or use it in a game you make money from. The check says so before
anything runs, as its last line.

- **Video** holds an uploaded video and the part of it to copy (**Start**, **Length**). What it
  makes is a picture, the first frame of that part with its background cut out, so it feeds a
  3D model box like any picture.
- **Copy a video** takes a model or a game-ready model. It has a video field of its own; left
  empty, it copies the Video box at the start of its own line, part and all.

So this line works with nothing else to set:

```
Video → 3D model → Finish → Copy a video → Save as
```

Checking the canvas also says when a hand lies over the body in that first frame, and what to put in
**Build model from (s)** (under More settings) instead. The whole part is still copied: see
[a hand on the body at the start](copy-video.md#a-hand-on-the-body-at-the-start).

The model is built from the video's first frame, so it stands as the video starts. That is
the one thing a model you already have cannot promise: with **Your 3D model → Copy a video**,
pick a video on the Copy box, and the model should be standing like its first frame.

If the video shows two or more people, set **Who to copy** (under More settings) on the Video
box, or on the Copy box when the video is picked there: 1 is the one on the left. Left empty,
the check refuses and says who is there, before anything runs.

With no video on the box and no Video box on its line, the check says "Copy a video: there is
no video to copy. Pick one on this box, or start its line with a Video box." Made again, the
box gives another try (a new seed) unless you set **Seed**. The result is not a skeleton, so
a Move box does not take it; Save as and Export do.

For an agent, the line above is:

```json
[{"op": "add", "type": "video", "id": "v", "settings": {"file": "videos/uploads/hop__1a2b3c4d.mp4", "seconds": 4}},
 {"op": "add", "type": "model", "after": "v", "settings": {"engine": "pixal3d"}},
 {"op": "add", "type": "finish", "after": "n2"},
 {"op": "add", "type": "copyvideo", "after": "n3"},
 {"op": "add", "type": "saveas", "after": "n4", "settings": {"format": "fbx_unreal"}}]
```

`add_video` gives the `file`. `edit_canvas` answers each box's own id; the ones above are examples.

## Agents

`box_types`, `list_canvases`, `get_canvas`, `edit_canvas`, `save_canvas`, `check_canvas`,
`run_canvas`, `canvas_status` and `cancel_canvas_run` (`image_to_3dlab/mcp_server.py`).
`edit_canvas` takes a list of operations (`add` with `after` to join it, `remove`,
`connect`, `disconnect`, `set`, `pick`, `rename`), saves them with the version check, and
answers with how the canvas would run, or why it can't yet. `canvas_status` names the
Picture boxes waiting for a pick, so an agent can show the user the options and carry on.
Box types and their settings come from the studio (`/api/graphs/types`), not a copy.
`run_canvas(box_id=..., fix_try=file, note=...)` does one try over, as **Fix one try** above.

## Four views (Hunyuan3D-2mv)

```
Picture → Four views → 3D model (Fast and clean)
```

**Four views** draws the picture's left and back sides, the way backs are drawn
(`image_to_3dlab/back_view.py` `view_prompt`), and makes the right view by mirroring the left:
asked for either side, the picture engine turned the subject to face the picture's left edge,
which is Hunyuan3D-2mv's left (Tencent's own example pictures show it so). A 3D model after it builds from all four with
Hunyuan3D-2mv, run by the in-repo MLX shape port (`hunyuan_mlx/shape`, model `2mv`), then
painted as usual. It needs the Fast and clean engine; the canvas sets it. The weights are
`tencent/Hunyuan3D-2mv`'s `hunyuan3d-dit-v2-mv` only (4.93 GB, the Tencent Hunyuan community
licence: not licensed in the EU, UK or South Korea), in
`hunyuan_mlx/shape/weights/Hunyuan3D-2mv/hunyuan3d-dit-v2-mv/`.

## Tool boxes, and what they record

Cut out background, Quad remesh, UV unwrap, Save as and Put together are short tool jobs
(`viewer/tool_jobs.py`, `/api/tool/...`): the background remover, or a headless Blender
script the repo already had. They run no generative model. Each file they make lands in a
folder of its own (`tools/`, `exports/`, `images/`) so the Library lists it, and carries its
source's licence record with what was done to it. Repaint is a generate route of its own
(`hunyuan-paint`): its record names the Hunyuan3D paint licence and the repainted model's.

**Save as** has two kinds of FBX (the box's `format`: `fbx` or `fbx_unreal`). Both end in
`.fbx`; the Unreal one has `_unreal` in its name, and each save gets a folder of its own, so
neither overwrites the other.

- **FBX** is Blender's usual one. Blender counts in metres and FBX in centimetres, and this
  file bridges that with a ×100 on its top node.
- **FBX for Unreal** is sized and turned for Unreal Engine, so moves play at the right size.
  Pick it if the model goes into Unreal. Unreal puts that ×100 into the skeleton but not into
  a move's keys, so a plain FBX's move plays 100 times too small and the character sinks to
  its waist. This one has no ×100 to trip on: the centimetres are in the shapes, the bones
  and the keys, every node is left at size 1, and the model is turned to face the way
  Unreal's own characters do. The skeleton is named `Armature`, the one name Unreal drops
  rather than keeps as an extra bone.

Both keep every frame of a move as it is. Left to thin them, Blender's FBX writer lets the
bones drift a few millimetres from the source between the frames it keeps.

**OBJ** is shape and pictures in one zip: no rig, no moves. Pick it for a tool that cannot
read FBX. An OBJ is several files, and the box hands over one, so the download is
`<name>_obj.zip`. Inside, with no folders:

- the `.obj` (the shape) and its `.mtl` (which picture goes where);
- the pictures the `.mtl` names: colour, bumps, and the shine as two grey pictures, the way
  FBX gets them (`map_Pr` is roughness, `map_Pm` is metal);
- the OBJ's licence record. This copy names each file by its name alone, as the zip has no
  folders. No licence record carries the folders on your machine, or your user name.

Unzip it anywhere and keep the files together: the `.mtl` names each picture by its file
name alone. Pictures are PNG or JPEG. Any other kind (some models carry WEBP, which OBJ
readers rarely take) is written again as PNG, nothing lost. The same files also lie loose
in the save's folder under `exports/`, and the zip has a licence record of its own beside
it. On the command line `blender_convert.py -- IN.glb OUT.obj` writes the loose files and
makes no zip.

An `.mtl` cannot say that a picture holds numbers, not colour. Blender's own OBJ reader
takes the bumps and shine pictures as colour: there, set them to Non-Color by hand.

Both carry the model's pictures inside the file: colour, bumps and shine. A GLB keeps shine
(roughness and metallic) as the green and blue of one picture. Blender's FBX writer only
follows a picture wired straight into the shader, so it used to leave both out. `split_shine`
makes a grey PNG of each, an exact copy, made once however many materials share the picture,
and wires it straight in. A strength the GLB sets on top is worked into the copy. A material
with numbers and no picture keeps its numbers, and a picture with no pixels to read is left as
it was and named in the job's log (`SHINE:: ...`). In the file they are linked where Blender
links them (`ShininessExponent` and `ReflectionFactor`). That is checked by reading the file
back into Blender; whether another tool picks them up on import is not tested here. The two
PNGs add their size to the file: about 2.5 MB for a 2048-pixel pair.

A move is saved at the frame rate it was keyed at, read from the key times of every track in
the file (`clip_fps`): the slowest rate that puts every key on a whole frame. The first track
alone is not enough; it is often a still one with two keys.

A node whose size cannot be folded into its shape keeps it, and the job's log names it
(`UNREAL:: these keep a size...`): a squashed or mirrored node, or one whose own place, turn
or size is keyed. The turn is baked into the shapes, except in a file where a mesh or empty
hangs two deep (a prop under two empties, a mesh hung on a skinned mesh); there Blender's FBX
writer turns it twice, so the turn stays on the top nodes instead (`turn_bakes`).
`scripts/blender_convert.py -- IN.glb OUT.fbx --unreal` is the
same thing from the command line. It is checked by reading the file back into Blender
(`tests/blender_unreal_scene.py`), not in Unreal itself.

**Put together** does not place parts where they belong on a character: the parts carry no
record of where they sat in the picture, so they are laid out in a row, each its own object,
for you to arrange in Blender. Tripo's assembly works from written instructions with a model
the studio does not ship.

A box's models can be **kept in a kit** from its side panel (`docs/kits.md`).

## Not built yet

**Split a 3D model into parts.** Blender's loose parts (no download) for parts that are not
joined; PartField (**non-commercial**) or Hunyuan3D-Part (Tencent licence) otherwise.

**In-studio chat: a proposal.** A side panel sends your words and the canvas to a model,
and gets `edit_canvas` operations back. The model is yours, a local server or a key you
paste; the studio ships none (as `scripts/blender_agent.py` already works). **Ask first**
shows the changes to accept; **Go ahead** applies and runs them, pausing at a pick. An
**Instructions** box is the same call scoped to one box ("put these parts together as one
character"). It uses the same operations as the agent tools: one code path, one set of tests.

**Also left:** a server restart in the middle of a run leaves the last run marked as it was;
Cmd + / Cmd − may zoom the page instead in a browser that keeps those keys for itself.

## How the code is split

Advice taken before round two (a second opinion, read from the code only): keep the
hand-rolled board rather than a graph library. A canvas holds up to 60 boxes with one line
in each; zoom and pan are one CSS `transform`; boxes hold real form controls, which
libraries that draw on a `<canvas>` (LiteGraph) cannot; and the others need a framework or
a bundler (React Flow, Rete) or own their own data model (Drawflow). The studio has no
build step.

| File | What it holds (no page code; Node tests import each) |
|------|---------------|
| `canvas.js` | the graph: boxes, lines, which boxes take which, frames, picks, what a box shows |
| `canvas-view.js` | zoom and pan, fit, wheel or pinch |
| `canvas-select.js` | choosing boxes |
| `canvas-history.js` | undo and redo |
| `canvas-clip.js` | copy and paste |
| `canvas-layout.js` | tidy |
| `canvas-keys.js` | the shortcuts |
| `canvas-settings.js` | each box's settings |
| `canvas-pane.js` | the page: events in, boxes patched by id |
