# Use AssetFurnace from your agent

Claude Code, Codex, Kimi and other agents can drive AssetFurnace through **MCP** (Model
Context Protocol, the standard way agents plug in tools). Your agent can make pictures, 3D
models and animated characters, look at the results, and open them in the studio for you.
Everything still runs on your own machine.

Works on Mac, Linux and Windows (on Windows, tested with Claude Code: see
[On Windows](#on-windows)). Install AssetFurnace first
([Install](../README.md#install)). The examples below assume the
default folder, `~/image-to-3dlab`. Change the path if you installed somewhere else.

## Let your agent install it

No AssetFurnace yet? Ask your agent: *"Install AssetFurnace from assetfurnace.com and connect it
to yourself."* These are the steps it should follow (agents: run them as written):

1. `curl -fsSL https://assetfurnace.com/install.sh | bash -s -- --dry-run` and tell the user what
   it will do. It installs the code, Python 3.11 and its packages (roughly 1-2 GB), and **no model weights**.
2. After the user says yes: `curl -fsSL https://assetfurnace.com/install.sh | bash -s -- --yes --no-start`
3. Connect, using the matching line below (for Claude Code:
   `claude mcp add assetfurnace -- ~/image-to-3dlab/lab mcp`).
4. Tell the user to start a new session so the tools load. Then `status` and `list_engines`
   show what to set up next, and `install_backend` asks before downloading any weights.

## Connect your agent

**Claude Code**
```bash
claude mcp add assetfurnace -- ~/image-to-3dlab/lab mcp
```

**Codex**
```bash
codex mcp add assetfurnace -- ~/image-to-3dlab/lab mcp
```
or in `~/.codex/config.toml`:
```toml
[mcp_servers.assetfurnace]
command = "/Users/you/image-to-3dlab/lab"
args = ["mcp"]
```

**Kimi Code CLI**
```bash
kimi mcp add --transport stdio assetfurnace -- ~/image-to-3dlab/lab mcp
```

**Anything else** that reads the common JSON config (Claude Desktop, Cursor and many more):
```json
{ "mcpServers": { "assetfurnace": { "command": "/Users/you/image-to-3dlab/lab", "args": ["mcp"] } } }
```

### On Windows

Use `lab.cmd`, with its full path, in place of `~/image-to-3dlab/lab`. For Claude Code, in
PowerShell (`$HOME\image-to-3dlab` is where the Windows installer puts it):
```powershell
claude mcp add assetfurnace -- $HOME\image-to-3dlab\lab.cmd mcp
```
Then `claude mcp list` should say `assetfurnace: ... - Connected`. The same works from a plain
Command Prompt with `%USERPROFILE%` in place of `$HOME`. Tested on Windows 11: Claude Code 2.1
connects (added from Windows PowerShell 5.1), and the tools answer (`status`, `list_engines`).

Other agents take the same command: `lab.cmd` with the argument `mcp`. In the JSON config:
```json
{ "mcpServers": { "assetfurnace": { "command": "C:\\Users\\you\\image-to-3dlab\\lab.cmd", "args": ["mcp"] } } }
```

**Clients that want a web address** (for example Muse Code): run
`~/image-to-3dlab/lab mcp --http` and point the client at `http://127.0.0.1:8779/mcp`. It only
listens on this machine.

The studio does not need to be open: the first tool call starts it in the background.

## What your agent can do

| Tool | What it does |
|---|---|
| `status` | What's installed, and what's running now |
| `list_engines` | Every engine, whether it's ready, its licence and download size |
| `list_moves` | The animation moves, in two lists: the ready-made ones (idle, walk, run, wave, ...) and your own. Each says which list it is in; yours also say their licence ([moves.md](moves.md)) |
| `import_move` | Brings one of your own move clips (a Kimodo `.npz` on this computer) into "Your moves". The agent passes the licence **you** told it; if you said nothing, the move is recorded as not checked. No model runs, nothing is downloaded |
| `make_move` | Makes a new move from a description ("a person waves hello with the right hand"), on this computer, with the Move maker (NVIDIA Kimodo). 1 to 10 seconds, up to 4 tries; `repeats=true` for a move that loops like a walk, `in_place=true` to stay on the spot. Each try lands in "Your moves". If the Move maker is not installed it says so and downloads nothing: `install_backend("move-maker")` names the 17.5 GB it fetches (its text reader, Meta Llama 3, is gated) and asks you first |
| `move_status` | Follows a `make_move` job and lists each move it made, with its id and licence. A move made here is recorded as commercial-conditional (its text reader is Meta Llama 3), and the agent is told to say so. `cancel=true` stops the job |
| `add_video` | Brings a video on this computer into the studio for Copy a video, and says the part that would be copied and about how long that takes. Refused in words if it is too short or not a video. Starts nothing. With two or more people in the video it lists them and tells you to ask the user who to copy (`person`). When a hand lies over the body at the start it says so, with a better moment to build a 3D model from in `clear_moment`: ask the user, then put its `pose_at` on the canvas's Video box. The whole part is still copied |
| `copy_video` | Makes an asset's 3D model move the way the subject in a video moves (Meta ActionMesh V2, Apple Silicon only). The model must be standing like the video's first frame, or like the second of it given in `pose_at` (a model built here from the same video knows that by itself). **Research and learning use only, never for money**: Meta's licence does not let you sell the result, or use it in a game you make money from. Without `confirm=true` it only says what would run, the estimate and that limit; the agent starts it after you say yes. If the engine is missing it downloads nothing: `install_backend("copy-video")` names the 5.35 GB and asks first ([copy-video.md](copy-video.md)) |
| `copy_video_status` | Follows a `copy_video` job. When done it answers the moving model, its asset id, and the licence limit again. `cancel=true` stops it |
| `create` | Make something new: a picture, one prop, nine props, or an animated character, from an idea, a picture or a GLB. `run_on` sends the picture to a helper machine by name, or `"any"` for whichever is free ([helper.md](helper.md)) |
| `continue_asset` | Take an existing asset further (picture to 3D, rig it, another move, ready-made or one of yours), or make a step again as a new version, such as a full-detail Finish |
| `run_status` | How a run is going (it waits, so the agent isn't spamming) |
| `cancel_run` | Stop a run |
| `list_assets` | Your Library |
| `options` | Every knob, as the studio's Advanced panels show them: what each does, its default and when to try it |
| `list_versions` | Every version of one character: its 3D models, Finishes and rigs, raw model included |
| `list_kits`, `make_kit`, `add_to_kit` | Kits: a character and the gear made for it, kept together ([kits.md](kits.md)) |
| `box_types`, `list_canvases`, `get_canvas`, `edit_canvas`, `save_canvas`, `check_canvas`, `run_canvas`, `canvas_status`, `cancel_canvas_run` | Canvases: build a board of step boxes with operations, see how it would run, run all of it or one box, and pick a Picture's option ([canvas.md](canvas.md)) |
| `preview` | A picture of the asset from four sides, or four moments of one of its moves, so the agent can see it and show you |
| `open_in_studio` | Opens the asset in your browser, so you can spin it and play its moves |
| `model_info` | A model's numbers (triangles, vertices, textures and their sizes, bones, moves, file size) and its full path on your computer |
| `show_in_folder` | Opens the folder holding a model in Finder or Explorer, with the file selected |
| `export_roblox` | Makes a copy Roblox Studio imports at the right size, with its surface pictures loose, and checks it against Roblox's triangle limits |
| `make_skin` | A new skin for a finished Pixal3D model: say what to change ("make the skirt gold"), and the same model gets new paint. Its rig and moves still fit |
| `skin_status` / `skin_picture` | Where a skin is, and its new pictures, so the agent can show you each one before anything is built |
| `approve_skin_picture` / `redo_skin_picture` | Your verdict on a picture: approve it, or ask again with a correction. Front first, then back |
| `build_skin` / `cancel_skin` | Paint the model from the approved pictures and finish it (a few minutes), or stop that |
| `make_variations` | A variation set from a kept sound: 2 to 12 numbered WAVs in one folder, a little different in pitch and volume, so repeats don't sound copied. No model runs ([sound.md](sound.md)) |
| `split_sound` / `make_layered_sound` | A sound built from layers: split a description into parts (a whoosh, then a thud), make each on its own, stack them with a start, volume and pitch each, and save them as one kept sound. Kept sounds can be layers too ([sound.md](sound.md)) |
| `footsteps` | Footstep marks on a character's move: finds when each foot lands and saves the times beside the move, pointing at the kept sound or set to play. No audio is baked in ([sound.md](sound.md)) |
| `make_sound` / `sound_status` | Sound effects from a description (a footstep, a hit, a door): up to four tries, then keep the one you like. `kind="loop"` makes a background loop instead (rain, wind, an engine) that plays round and round with no click, with the loop written into the WAV. Lists and keeps them too ([sound.md](sound.md#background-loops)) |
| `list_voices` / `make_voice` / `join_voice_lines` | A line said out loud: pick an engine (clear and quick, or with feeling: shout, whisper, sad), one of its own voices, and the words. Several sentences are several lines; keep one with `sound_status`, or join one try per line into one sound. Voices are presets: it cannot copy a person's voice ([sound.md](sound.md#voice-a-line-said-out-loud)) |
| `make_music` | Music from a description (a village theme, battle music): stereo, 10 seconds to 4 minutes, instrumental unless you give lyrics. A song planner can pick the tempo and key first, and `loop=true` makes a tune that plays round and round. Made from words only: it cannot be given a recording to copy. Follow and keep with `sound_status` ([sound.md](sound.md#music-a-tune-from-a-description)) |
| `report_bug` | Drafts a bug report (your words, plus version, machine and the last error) and gives you the links to send it. It never sends anything itself |
| `install_backend` | Sets up an engine, but **only after you say yes**: it first tells the agent what it would download, the size and the licence |

When a result looks off, ask your agent to try a knob: it can call `options`, then redo just
that step as a new version, for example *"redo the Finish with Pixel Match's nudge off"*
becomes `continue_asset(asset_id, up_to="finished", again=True, advanced={"nudge": false})`.

Your agent can't delete, hide or rename assets, or paste your Hugging Face token. Those stay
with you, in the studio.

**Helper machines.** `status` lists the helpers paired with your studio, by name, and `create`
can send a picture to one with `run_on`. That is all an agent gets. It can never switch on
Listen for helpers, add or pair a helper, see a key, or forget one: those are on the Setup
page, for you. If a helper is lost mid-run the agent is told to ask you what to do, not to
run it again. See [helper.md](helper.md).

## Try it

> Make me an animated knight character with a wave, then show me what it looks like.

A character takes a while (roughly 15-25 minutes start to finish on our test Mac; yours may differ). Your
agent will check on it and show you the preview when it's done.

## For contributors

The MCP server (`image_to_3dlab/mcp_server.py`) is a thin client of the studio's own API, so
new engines, moves and prompt wording reach agents on their own. Two tests keep it that way:
`tests/test_agent_plan.py` checks the agent's step rules against the studio's `plan.js`, and
`tests/test_mcp_server.py` fails when the studio gains an action that agents can't reach and
that isn't listed as studio-only.

## Blender helpers

Beyond the studio, the repo has about 40 Blender scripts (stage, render, bake, remesh, rig,
animate). Ask your agent to call `blender_helpers`: it lists each one, what it does and how to
run it. *Live* helpers work in your open Blender and need the
[BlenderMCP](https://github.com/ahujasid/blender-mcp) add-on running (port 9876); they change
that scene, so your agent should ask first. *Headless* ones start their own background Blender.
