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
- **Who should it copy?** Shown only when the first frame of the part has two or more people
  in it: a small picture of each, numbered from the left. Pick one. See below.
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
| Two people, nobody picked | "There are 2 people in the picture: 1 on the left, 2 on the right. Pick which one to copy: it can only follow one." |
| The picked person goes missing | "The person you picked could not be found from 2.4 s into the part. Pick a part where they stay in view, or pick someone else." |
| The picked person is stuck to someone | "The person you picked is too close to someone else to tell them apart, from 1.8 s into the part for over 0.5 s. Pick a part where they stand apart more, or pick someone else." |

## A hand on the body at the start

Only for **From a video**, where the model is built from the first frame. A 3D engine cannot see a
gap that is not in the picture, so a hand hanging against the thigh is built joined to it, and
stretches like chewing gum when it moves away.

- **It says so, and offers one button**: "A hand overlaps the body at the start, so it may stretch
  when it moves away. Both hands are clear at 3.9 s. The 3D model can be built from there, and the
  whole part is still copied." and **Build the model from 3.9 s**. Leave it and nothing changes. Press
  it and there is a button back.
- **Nothing is skipped.** The model rests as the person stands at 3.9 s; the move still starts where
  you said. The engine works back from that moment to the start of the part, and on from it to
  the end, and the two are joined there.
- **Where it looks**: the whole part, or 4 seconds if that is longer, and 1.5 seconds before it, ten times a second.
  The nearest moment wins, not the prettiest, and in it the picture where the hands move least,
  since a blurred hand builds badly. Moments where someone else touches the person are passed
  over. With none good, it says that instead.
- **How it tells**: the Mac finds the elbows and wrists (Apple Vision, macOS 14 or newer), and a
  ring is drawn round each hand. A hand held out has only its forearm crossing the ring; a hand
  on the body has body most of the way round. Only a hanging, nearly straight arm counts: a fist
  held up in front of the chest overlaps too, but the 3D engine builds the air behind it.
- **It is a hint, not a verdict.** We built 12 models from fight clips to check it. Of the 5 it
  warned about, 3 had a hand on or almost on the thigh, and 2 were fine (both in the middle of a high kick). None
  of the 7 it let through had a hand stuck to the body.
- **When it cannot tell** (a hand hidden behind the body, an animal, a thing) it says nothing.
- **It takes about 5 seconds**, only when a hand is over the body, and you can start meanwhile.
- **The person stays the same** even if two have swapped sides by then: you pick who at the start of
  the part, and they are followed to that moment.
- On a **canvas**, checking it says what to put in **Build model from (s)** on the Video box. It counts
  from the start of the video, like Start. You can type a moment of your own, inside the part or
  within 5 seconds of it. **Agents** get `clear_moment` from `add_video` and are told to ask you, never
  to set it for you.
- **Copying onto a model made this way** later, or another part of the same video, works by itself:
  the studio finds in the model's records which moment of which video it was built from, and says so.

## More than one person

It can only follow one. With two people in the picture it used to copy one and leave the other
standing frozen beside them, without a word. Now it asks.

- **Who is there** is read from the first frame of the part, counted from the left: 1, 2, up to
  4. Someone far off in the background is not counted. Change Start and it looks again, and
  your pick is cleared, since people can swap sides.
- **Only that person reaches the engine.** They are followed frame by frame and everyone else
  is cut away, with the same clean edge as before. For "From a video" the model is built from
  that person alone too.
- **Someone who walks in later** is cut away too: only the person who was there from the start
  is copied, and the result says so. If the two cannot be told apart both stay in, and it warns.
- **What they hold is left out**: a sword, a stick, a racket. A thin thing is the first to
  flicker in and out, so it goes in every frame alike. A short stub at the hand can stay.
- **Crossing and touching** is bridged for up to half a second, from where each person was
  before and after. Longer than that is refused with the time, as above. Two people in the
  same clothes are split by position alone, which is rougher.
- **It is the Mac's own people finder** (Apple Vision, macOS 14 or newer). Nothing is
  downloaded and nothing leaves the machine. The record beside the result says who was picked
  and that this was used. Where it is missing, Copy a video works as it did before: it does
  not ask, and takes the whole subject.
- With one person, or a video of an animal or a thing, nothing changes.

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
- A `.provenance.json` beside each, and `input/first-frame.png`, the frame the model stands like, cut out.

**Small separate parts stay on.** The engine guides a model by points spread over its surface. A
button or a buckle too small to get one used to hang in the air while the model walked off, or
slide away from what it sat on. The runner now ties each to the nearest point of the rest
(`video_copy_glb.hold_loose_parts`), in about a tenth of a second. Bigger parts, and ones that
never touched, are left alone. A move made before 2026-12-30 needs copying again to get this.

**The inside of a hollow model stays with its outside.** Models built from a picture are often thin
shells: a second skin sits just inside the first, facing the hollow. The engine does not know the two
belong together. It moved the arms and left their inner skin behind, so a figure could end up with
four hands. The runner now ties the inner side of a wall to its outer side wherever the move pulls them
apart (`video_copy_glb.hold_inner_skin`), in about a second. Solid models and characters in layers
of clothes are left alone. A move made on a hollow model before 2027 needs copying again to get this.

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

The model must stand like the first picture. If it stands like another one, say which with
`--pose 47` (the first picture is 0). `--keep 12 60` copies only those pictures into the move; the
others just lead from the pose to them.

## Agents

`add_video` brings a video in and says the part and the estimate. `copy_video(asset_id,
video)` says what would run and what the licence allows, and starts nothing; `confirm=true`
starts it, once you have said yes. `copy_video_status` follows it. On a canvas the boxes are
`video` and `copyvideo`. No tool downloads the engine: `install_backend("copy-video")` asks first.

With two or more people in the video, `add_video` and `copy_video` answer `people` (a number
and where each stands) and `ask_user`. The agent asks you which one, then passes `person`. It
never picks for you, and nothing starts without it.

`copy_video` also takes `pose_at`: the second of the video the model stands like, when that is not
the start of the part.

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
every limb stands clear, as in an A-pose; seen from the side, limbs often overlap. Or keep your
start and [build the model from a clear moment](#a-hand-on-the-body-at-the-start).

Not tried: a real filmed video with a busy background, or a subject that turns right round.

**Picking one of two people**, checked on 2026-12-30 on five 6-second parts of two fencers
(73 frames each), both people each time: the pick was followed to the last frame in all ten.
Against outlines drawn by hand on four of the videos, the cut-out agreed 93 to 98% on average,
and 81% on the worst single frame (most of the gap is the hand-drawn edge being looser). What is left to see by eye:
the other fencer's blade across the picked one's back for a few frames, and a stub of their
own sword at the hand. Then through the engine: two of those parts copied onto a game
character came out as close to the video as with outlines cut by hand (within 1 cm of it, on a
body 180 cm tall). A whole run from the video alone worked too: head, body and legs followed, but
the hands rested on the thighs in the first frame and stretched as they left. Someone walking in later was checked on three of the
films, changed so the second fencer appears part-way: the first was followed to the end each
time, with at most 0.5% of the other left in. Not tried: two people dressed alike on film.
