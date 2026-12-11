# Moves

A **move** is a short clip of a body moving: a walk, a wave, a kick. The Animate step plays one
on a rigged character and saves the result as a GLB.

Every move is written for the same 77-joint skeleton (SOMA, the one NVIDIA's Kimodo uses), at
30 frames a second. Fitting it onto your character's own skeleton is the Animate step's job
(`scripts/kimodo_retarget.py`), and it is the same for every move.

The Animate step shows two lists:

- **Ready-made moves**: the 30 or so that ship with AssetFurnace, in
  `image_to_3dlab/motions/`.
- **Your moves**: the ones you bring, and the ones you make from a description. The list is
  hidden until you have one.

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

## Make one from a description

**Describe a move** makes a new move from words, on your own machine. It needs the **Move
maker** from Setup (see below).

- **Studio**: Animate step, **Describe a move**. Type who does what ("a person waves hello with
  the right hand"), pick a **Length** from 1 to 10 seconds, press **Make move**. It shows up
  under Your moves, picked. Press **Animate** to play it on the character.
- **Command line**:
  `vendor/moves/.venv/bin/python scripts/moves_generate.py --description "a person jumps up and lands" --seconds 3`
- **Agents**: `make_move(description=...)`, then `move_status(job_id)`. See [agents.md](agents.md).

The same four choices everywhere:

- **Length**: 1 to 10 seconds.
- **Repeats**: loops round and round, like a walk. Leave off for a one-off like a jump.
- **In place**: stays on the spot instead of moving forward.
- **Tries**: up to four. Each try is saved as its own move ("Wave", "Wave 2", ...), and try n
  uses the seed plus n - 1, so any try can be made again.

It makes people moving: walking, gestures, fighting, dancing, everyday things. It does not
know about objects, and it cannot do cartoon moves. Plain descriptions work best.

About 4 seconds a move on a Mac's graphics chip, after about 20 seconds of loading. It used
about 23 GB of memory at its peak on our Mac (64 GB); smaller Macs are untested. Without that
chip it runs on the processor, about six times slower, and says so. One heavy job runs at a
time, so it waits its turn like a rig does.

### The Move maker

Setup installs it, and names every part before you say yes. 17.5 GB in all:

| Part | What it does | Size | Licence |
|---|---|---|---|
| Move model (NVIDIA Kimodo-SOMA-RP v1.2) | Makes the move | 1.13 GB | NVIDIA Open Model License |
| Text reader (Meta Llama 3 8B Instruct) | Reads your description | 16.06 GB | Meta Llama 3 Community License |
| Reader add-on 1 and 2 (LLM2Vec, McGill NLP) | Turn Llama 3 into a reader | 0.35 GB | MIT |
| NVIDIA's kimodo code | Runs the models | about 0.1 GB | Apache-2.0 |
| Python packages (PyTorch and others) | What the code needs | about 0.8 GB | no GPL package |

**The text reader is gated.** Meta has to give your Hugging Face account access to Llama 3
first: ask on [its page](https://huggingface.co/meta-llama/Meta-Llama-3-8B-Instruct), wait for
the email, then sign in under **Hugging Face sign-in** on the Setup page. Setup asks for the
reader before anything else, and tells you what to do if the answer is no.

Good to know:

- Every part is pinned to one version and the big files are checked (SHA-256). What is
  already on your disk is not fetched again. `scripts/bootstrap_moves.py --verify` checks it
  all without downloading.
- NVIDIA's code is cloned, not installed: its foot-slide fixer is written for Intel chips and
  does not build on Apple ones. It is left off, and Animate plants the feet itself.
- Making a move never downloads anything. The runner reads only the pinned files, offline.
- Apple Silicon only, for now. That is the one machine it has been run on.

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

**Moves you make** carry the Move maker's licence, read from each part's own licence file. It
is recorded as **commercial-conditional**, and it is never "Not checked":

- The move model alone would be commercial-clear: NVIDIA says it is ready for commercial use
  and claims no ownership of what it makes.
- The text reader is Meta Llama 3, and no move is made without it. Meta's licence asks a
  product or service that uses Llama 3 to show "Built with Meta Llama 3" and to follow its
  Acceptable Use Policy, and a company with more than 700 million monthly users needs its own
  licence from Meta. A credit and a threshold are what make a model conditional here, so the
  strictest part sets the class for the whole.
- Whether a game that only ships the move counts as "using Llama 3" is for you to check. We
  record the condition; we do not rule on it.

The record lists the licence once, and every part with its own licence under `parts`.

When one of your moves is played on a character, the two licences are mixed by the same rule
the repo uses for anything built from several sources: the same class stays, and two different
classes, or one that is not checked, make the character **unverified**. So a not-checked move
makes every character it touches not checked too. The model's own licence stays in the record,
marked as not verified.

So a move you make (commercial-conditional) keeps a commercial-conditional character as it is,
and makes a commercial-clear one **unverified**: two different classes. The move's own licence,
with its conditions, is in the character's record under `motion`.

`move.provenance.json` (schema 1) holds: `kind` ("move"), `id`, `label`, `description`,
`seconds`, `fps`, `frames`, `seed`, `skeleton`, `loop`, `in_place`, `engine` (what made it:
empty for a clip you brought), `licences`, `source` ("imported" or "made here"), `imported_from`
(the file's name and hash as you gave it, and the link), `clip_sha256`, `made_at` and `tool`. A
move made here also has `made_from` ("words only"), `making` (the length asked, the steps, the
batch's seed, which try it was, whether it ran on Metal, and that the foot-slide fixer was off)
and `parts` (the move model, the text reader, its two add-ons and the code, each with its
revision and licence). If the clip
file is changed after it was saved, Animate refuses the move: the record would be describing
something else. Bring the clip in again.
