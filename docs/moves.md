# Moves

A **move** is a short clip of a body moving: a walk, a wave, a kick. The Animate step plays one
on a rigged character and saves the result as a GLB.

Every move is written for the same 77-joint skeleton (SOMA, the one NVIDIA's Kimodo uses), at
30 frames a second. Fitting it onto your character's own skeleton is the Animate step's job
(`scripts/kimodo_retarget.py`), and it is the same for every move.

The Animate step shows two lists:

- **Ready-made moves**: the 30 or so that ship with AssetFurnace, in
  `image_to_3dlab/motions/`.
- **Your moves**: the ones you bring. The list is hidden until you have one.

Pick a move from either list and press **Animate**. Nothing else changes.

For now your moves are picked in the Animate step (and by agents). The "First move" menu in
Create and the Move box on a Canvas still offer the ready-made ones only.

## Where yours live

Each of your moves is one folder in the library:

```
output/moves/<name>__<stamp>/move.npz                the clip
output/moves/<name>__<stamp>/move.provenance.json    what it is, where it came from, its licence
```

The folder name is the move's id, such as `victory-spin__20261211-101500`. Agents and the
command line use that id. A ready-made id (`walk`, `run_b`) never has a dash in it and one of
yours always does, so the two can't be confused.

To remove a move, delete its folder. Characters already animated with it keep their clip.

## Bring one in

You need a Kimodo clip: a `.npz` file, as Kimodo wrote it or already packed by
`scripts/pack_kimodo_clip.py`. No model runs and nothing is downloaded.

- **Studio**: Animate step, **Add your own move**. Pick the file, name it, say what its licence
  is and where it's from, then **Add move**.
- **Command line**:
  `python scripts/import_move.py spin.npz --name "Victory spin" --licence mine`
  (`--list` shows your moves).
- **Agents**: `import_move(clip_path=..., licence=..., where_from=...)`, then
  `continue_asset(asset_id, up_to="animated", move="<the id>")`. See [agents.md](agents.md).

Two switches describe the move:

- **Repeats**: a cycle, such as a walk or an idle. It is trimmed to one clean loop.
- **In place**: it stays on the spot instead of moving forward. You can still flip this each
  time you animate.

A clip is refused, with the reason, when it isn't one Animate can play: the wrong arrays, not
77 joints, a value that is not a number, not 30 frames a second, shorter than 8 frames, longer
than 60 seconds or larger than 64 MB. Two of your moves can't share a name.

## The licence record

Every move carries its own licence record, and a character's record names the move that was
played on it.

**Ready-made moves** were made with NVIDIA Kimodo. Their record (NVIDIA Open Model License)
lives in `image_to_3dlab/motions/presets.json` and is copied into the character's
`.provenance.json` under `motion`, beside the model's own licence. This is what was recorded
before; only where the record is kept has changed.

**Your moves** carry the licence *you state* when you bring them in:

| Licence | Pick it when | Recorded as |
|---|---|---|
| Not checked | You are not sure. This is what you get if you say nothing | unverified |
| Mine | You animated or captured it yourself | commercial-clear |
| CC0 | Its maker gave it away freely. Needs "Where it's from" | commercial-clear |
| CC-BY (credit needed) | Any use, with credit to its maker. Needs "Where it's from" | commercial-conditional |

A CC0 or CC-BY clip with no "Where it's from" is recorded as not checked: nobody could check
it. AssetFurnace records what you say; it does not check it for you.

When one of your moves is played on a character, the two licences are mixed by the same rule
the repo uses for anything built from several sources: the same class stays, and two different
classes, or one that is not checked, make the character **unverified**. So a not-checked move
makes every character it touches not checked too. The model's own licence stays in the record,
marked as not verified.

`move.provenance.json` (schema 1) holds: `kind` ("move"), `id`, `label`, `description`,
`seconds`, `fps`, `frames`, `seed`, `skeleton`, `loop`, `in_place`, `engine` (what made it:
empty for a clip you brought), `licences`, `source` ("imported"), `imported_from` (the file's
name and hash as you gave it, and the link), `clip_sha256`, `made_at` and `tool`. If the clip
file is changed after it was saved, Animate refuses the move: the record would be describing
something else. Bring the clip in again.
