# Copy a video

Give it a 3D model and a video. The model comes back moving the way the subject in the video
moves: a hop, a dance, a wave. Its shape, its UVs and its pictures are not touched.

The engine is Meta's **ActionMesh V2**, run on a Mac by the pure-MLX port
[vanch007/mlx-actionmesh-v2](https://github.com/vanch007/mlx-actionmesh-v2). Apple Silicon only
for now: Meta's own code needs an NVIDIA card and is not set up here.

> **Research and learning use only, never for money. Meta's licence does not let you sell
> this, or use it in a game you make money from.** That covers what it makes, not only running
> it. See [the licence](#the-licence) below.

## Two ways in

**On a model you have.** Open a model in the studio. Under **Rig**, open **Copy a video**, pick
a video, and press **Copy the video**. The model should be **standing like the subject in the
first frame** of the part you pick; the engine starts from that pose and cannot guess another.
The result is a new version of the asset in the Library, playing in the 3D view.

**From a video alone.** In Create, under **Start from**, pick **A video**. The first frame of the
part you pick becomes the picture, its background is cut out, the 3D engine you choose builds
the model from it, Finish makes it game-ready, and then it copies the video. Because the model
is built from the first frame, it starts in the right pose. Finish never stands a prop upright
here, as it does elsewhere: that would tilt it out of that pose.

On the canvas it is two boxes, **Video** and **Copy a video**: see [canvas](canvas.md).

## What to give it

- **A video**: MP4, MOV or WEBM, up to 200 MB. The file is checked by what it is, not by its
  name. It should show all of one subject, the whole way through, clear of what is behind it.
- **Which part**: **Start** and **Length** in seconds. Length is 1.5 to 10 seconds; left
  blank it is 4, or what the video has. Outside that is refused, never trimmed to fit.
- **Seed**, under Advanced: the same seed gives the same result. Blank is a new try each time.

The part is read at 12 frames a second whatever the video's own rate, and the move is saved at
12, so it plays at the video's true speed. Each frame's background is cleared with the studio's
own remover (BiRefNet). The engine never opens the video and never loads a remover of its own.

A video it cannot follow is refused in seconds, in words, before the long part:

| What is wrong | What it says |
|---|---|
| Not a video | "That file is not a video we can read. Pick an MP4, MOV or WEBM." |
| Too short | "The video is 1.2 s long, so from 0 s there is 1.2 s left. The shortest part Copy a video takes is 1.5 s." |
| Nothing to follow in a frame | "No subject was found 1.3 s into the part." |
| The subject walks out | "The subject leaves the picture 2.1 s into the part (at the right)." |
| The model already moves | "That model already has a skeleton or a move. Pick it as it was before Rig." |

## How long it takes

We timed it on an M5 Max: 4 seconds of video took 70 seconds, 41 of them our own background
remover clearing 48 frames. The port's author measured 100 seconds for 46 frames on an M3 Max
without the remover. The studio says its estimate before the run, for both:

| Length | Frames | On an M5 Max | On an M3 Max |
|---|---|---|---|
| 1.5 s | 19 | 35 seconds | 1 minute and a half |
| 4 s | 49 | 1 minute and a quarter | 3 minutes |
| 10 s | 121 | 2 minutes and a half | 6 minutes |

It uses about 11 GB of memory at its peak; a 16 GB Mac is tight. Smaller Macs are untested.
From a video alone, building the 3D model comes first and takes a few minutes more.

## What you get

A new rigged version of the asset, in `output/animate/<name>__rig__<time>/`:

- `<name>_<video>.glb`: the model, moving.
- `<name>_rigged.glb`: the same model with its new skin, standing still.
- A `.provenance.json` beside each, and `input/first-frame.png`, the first frame cut out.

**Small separate parts stay on.** The engine guides a model by points spread over its surface. A
button or a buckle too small to get one used to hang in the air while the model walked off, or
slide away from what it sat on. The runner now ties each to the nearest point of the rest
(`video_copy_glb.hold_loose_parts`), in about a tenth of a second. Bigger parts, and ones that
never touched, are left alone. A move made before 2026-12-30 needs copying again to get this.

**It is not a normal skeleton.** The model moves by up to 1,024 loose joints spread over its
surface, four to a vertex, with no named bones. Ready-made moves cannot be played on it, and
the Animate step says so. **Save as** takes it: FBX, FBX for Unreal and USDZ all keep the
joints and the move. We checked that in Blender on a 1,024-joint model: bones and surface
within a thousandth of a millimetre of the source. We have not opened one in Unreal, Unity or
Quick Look.

## The licence

ActionMesh V2 is under Meta's
[FAIR Noncommercial Research License](https://github.com/facebookresearch/ActionMeshV2/blob/faa3d3c092b989f65af71afe911b18751c54abd8/LICENSE.txt).
Clause 1.b.i:

> You will not use the Research Materials or any outputs or results of the Research Materials
> in connection with any commercial uses or for any uses other than Noncommercial Research Uses

So the limit is on what the model **makes**, not only on running it. Every other engine here
leaves what you make to you; this one does not. What the studio does about it:

- Every file it makes is recorded **research-only**, whatever model it started from. The record
  names both licences and keeps the first model's own conditions.
- Anything made from that file stays research-only: saved as FBX or USDZ, put together with
  other models, a move played on it, a Roblox copy. A stricter class never becomes a softer one
  by mixing (`provenance.mixed_class`).
- The words above are shown before the button, in the canvas check, beside the result, in the
  agent tools and on the command line. They are one string in one place
  (`provenance.ACTIONMESH_USE_LIMIT`).
- The engine's download holds two more models with freer licences of their own: DINOv2-large
  (Meta, Apache-2.0) reads the video and the TripoSG shape reader (VAST-AI, MIT) reads the
  model. They change nothing above.

**The code.** The port labels itself MIT. It is a port of Meta's code, and Meta's licence
puts derivative works under the same terms, so we treat the port as Meta's licence too. None
of it, and none of Meta's, is in this repository. Setup clones it to
`vendor/actionmesh/mlx-actionmesh-v2` at one commit, and `vendor/` is git-ignored.

**What is left out.** The port's own list names `imageio-ffmpeg`, which ships a GPL ffmpeg.
It is not installed: the studio reads the video itself with OpenCV and hands the engine a
folder of pictures. Meta's code cuts backgrounds out with BRIA RMBG, which is not licensed for
this use; it is never downloaded, loaded or used. The port does not bundle it either.

## Setting it up

Setup has a card, **Copy a video (Meta ActionMesh V2)**. Or:

```bash
python scripts/bootstrap_actionmesh.py            # says what it wants, then asks
python scripts/bootstrap_actionmesh.py --check    # is it installed?
python scripts/bootstrap_actionmesh.py --verify   # is every big file the one we pinned?
```

| What | Size | Where it goes |
|---|---|---|
| Motion model (ActionMesh V2), Meta's licence | 4.25 GB | Hugging Face cache |
| Video reader (DINOv2-large), Apache-2.0 | 0.61 GB | Hugging Face cache |
| Shape reader (TripoSG), MIT | 0.49 GB | Hugging Face cache |
| The port's code, one commit | under 1 MB | `vendor/actionmesh/mlx-actionmesh-v2/` |
| MLX and 28 more Python packages, each pinned | about 0.4 GB | `vendor/actionmesh/.venv/` |

5.35 GB of weights from `vanch007/ActionMeshV2-MLX-bf16` at one pinned revision, each large
file checked against its SHA-256. Not gated: no sign-in. The repository holds another 3 GB
that nothing here reads, and it is not fetched. Nothing is downloaded until you say yes.

## By hand

```bash
vendor/actionmesh/.venv/bin/python scripts/actionmesh_generate.py \
    --model knight.glb --frames frames/ --out copied/ --seed 7
```

`--frames` is a folder of numbered PNG pictures with clear backgrounds, 16 or more, all one
size. The script never opens a video and never downloads.

## Agents

`add_video` brings a video in and says the part and the estimate. `copy_video(asset_id,
video)` says what would run and what the licence allows, and starts nothing; `confirm=true`
starts it, once you have said yes. `copy_video_status` follows it. On a canvas the boxes are
`video` and `copyvideo`. No tool downloads the engine: `install_backend("copy-video")` asks first.

## How well it follows

Checked by eye on 2026-12-30, on four runs beside their videos:

- Meta's own sample, a hopping kangaroo: the legs, body and tail keep time with the video.
- Our knight copying a video of a raised arm: the arm goes up, holds and comes down with it,
  armour, cape and pictures intact. He stood in an A-pose and the video began with arms down,
  so a near miss in the starting pose can still work. A far one is untried.
- The same kangaroo **from the video alone**, twice: body, head and tail followed both times, but
  a limb stretched both times. In the first start frame a hind foot touched the tail and was built
  joined to it; from 1.2 s in, that was clean, but the front paws were tucked against the leg and
  joined there instead. A 3D engine cannot see a gap that is not in the picture.

So a good model you already have gives the best result. From a video alone, pick a start where
every limb stands clear, as in an A-pose; seen from the side, limbs often overlap.

Not tried: a real filmed video with a busy background, or a subject that turns right round.
