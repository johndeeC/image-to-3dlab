# Credits

This lab builds on other people's models and ports. Thank you.

- [raven38/pixal3d.cpp](https://github.com/raven38/pixal3d.cpp): Pixal3D in C++/GGML
  (MIT; the bundled DINOv3 encoder is under the DINOv3 License).
- [Microsoft TRELLIS.2](https://huggingface.co/microsoft/TRELLIS.2-4B) (MIT), running on
  [pedronaugusto/trellis2-apple](https://github.com/pedronaugusto/trellis2-apple) and
  Pedro Naugusto's Metal kernels.
- [ZimengXiong/Hunyuan3D-MLX](https://github.com/ZimengXiong/Hunyuan3D-MLX) (MIT) and
  [dgrauet](https://github.com/dgrauet)'s Hunyuan3D shape port, for
  [Tencent Hunyuan3D](https://huggingface.co/tencent/Hunyuan3D-2.1) (Tencent Hunyuan
  Community License).
- [Stability AI's Stable Fast 3D](https://github.com/Stability-AI/stable-fast-3d)
  (Stability AI Community License).
- [Qwen-Image 2.1](https://huggingface.co/Qwen/Qwen-Image-2.1) (Qwen Research License),
  run by [leejet/stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)
  (MIT). Built with Qwen.
- [VAST-AI SkinTokens](https://github.com/VAST-AI-Research/SkinTokens) (MIT): the
  studio's auto-rig, which gives a humanoid its skeleton and skin weights.
- [NVIDIA Kimodo](https://github.com/nv-tlabs/kimodo): the studio's preset moves were
  made with it, and the Move maker runs it on your machine. Code Apache-2.0; model
  ([Kimodo-SOMA-RP v1.2](https://huggingface.co/nvidia/Kimodo-SOMA-RP-v1.2)) under the NVIDIA
  Open Model License.
- [Meta Llama 3](https://huggingface.co/meta-llama/Meta-Llama-3-8B-Instruct) (Meta Llama 3
  Community License) reads the description for the Move maker, with
  [LLM2Vec](https://github.com/McGill-NLP/llm2vec) from McGill NLP (MIT). Built with Meta
  Llama 3.
- [Meta ActionMesh V2](https://github.com/facebookresearch/ActionMeshV2) (FAIR Noncommercial
  Research License) makes a model copy the movement in a video, running on
  [vanch007/mlx-actionmesh-v2](https://github.com/vanch007/mlx-actionmesh-v2), a pure-MLX port
  for Apple Silicon, with its weights converted by the same author. The download also holds
  [DINOv2-large](https://huggingface.co/facebook/dinov2-large) (Meta, Apache-2.0) and the shape
  reader from [TripoSG](https://huggingface.co/VAST-AI/TripoSG) (VAST-AI, MIT).
- [Apple MLX](https://github.com/ml-explore/mlx), [rembg](https://github.com/danielgatis/rembg),
  [TinyCLIP](https://huggingface.co/wkcn/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M) and
  [three.js](https://threejs.org), all MIT.

## Licences travel with the output

- Qwen-Image: the pictures you make are yours
  ([Qwen's statement](https://x.com/QwenDevs/status/2101917379785838660), 21 Sept 2026).
- The Hunyuan3D weights are **not licensed in the EU, the UK or South Korea**. dgrauet's
  shape port is Tencent-licensed code too, which is why it is cloned separately rather than
  shipped here.
- A move made with the Move maker is recorded as commercial-conditional, because of Meta
  Llama 3's licence. See [moves](moves.md).
- **Copy a video is for research and learning use only, never for money.** Meta's licence for
  ActionMesh V2 covers what the model makes as well as running it, so a model it animates may
  not be sold or used in a game you make money from. It is recorded research-only, and so is
  anything made from it. See [copy a video](copy-video.md).
- The port that runs ActionMesh V2 labels its code MIT. It is a port of Meta's code, whose
  licence covers derivative works, so we treat it as Meta's licence too. That is why none of
  it is in this repository: Setup clones it to `vendor/actionmesh/`, which git ignores, as it
  does dgrauet's Hunyuan port. Its `imageio-ffmpeg` (a GPL ffmpeg) is left out, and BRIA RMBG,
  which Meta's own code uses to cut out backgrounds, is never downloaded or loaded.
- Every run writes a `.provenance.json` saying which licences apply to that asset.
  It travels with the file, so it does not say where the file sat on your machine: a file in
  the output folder is named from that folder (`exports/knight/knight.fbx`), any other by its
  name alone. Records made before 12 Dec 2026 hold full paths, with your user name in them;
  `python scripts/clean_record_paths.py` shows what it would rewrite, and `--apply` does it,
  after saving a backup.

## Known issues

Only the ones everyone can hit:

- **Hunyuan's paint stage stalls above ~500,000 faces.** Keep `decimation_target` at or
  under 500,000.
- **TRELLIS.2 can get colours badly wrong on flat or vector-style art.** See
  [picking a picture](trellis2-flat-illustration-colour-drift.md).
- **NVIDIA: Pixal3D's ready-made build needs driver 575 or newer.** On an older driver the
  installer compiles it instead, if the CUDA toolkit is installed.
- **Animate: humanoids in an A-pose or T-pose only.** Four-legged creatures are coming.
- **Animate: some humanoids are wrongly called "not a humanoid".** Extra bones (hair, a
  cape, a sword) no longer cause it. If it happens, please attach the rigged GLB to an issue.
- **Pixel Match can look worse than the raw model on some assets.** Each step in the
  studio has its own Download GLB, so the raw model is always there. See
  [Pixel Match](pixel-match.md) for when that happens and what to check.
- **Animate: feet can slide a little, and elbows and knees can bend like rubber.**
  Generated meshes have no extra edges at the joints; a cleaner retopology helps.
- **Windows has had limited testing.** More testers wanted: tell us how it went.
