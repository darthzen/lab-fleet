# 07 — ComfyUI + filebrowser

Fleet bundle (`fleet.yaml`); no manual `kubectl apply`.

ComfyUI runs on **breetai** (AMD Ryzen AI Max+ PRO 495, gfx1151) since
2026-12-22, from AMD's Halo image `oci-registry.ryai.dev/ryai-comfyui`, pinned
by digest. ROCm torch is baked into the image. Data is a hostPath on breetai at
`/data/comfyui`.

**Fresh start.** Only `output/` was copied from sdf1. Models and custom nodes
are added when needed. The previous setup (NVIDIA image, pinned nodes and
models) is in git history before this change, and its files are still on sdf1 at
`/data/comfyui`.

**Start script (`comfyui-start`).** Runs as 1024, keeps a venv under
`run/venv-<image>` layered over the image's own, and installs each custom
node's `requirements.txt` once per change. It pins torch to the image's ROCm
build and swaps `onnxruntime-gpu` for the CPU package. A node whose requirements
fail is logged and ComfyUI still starts.

**Replicas: declared 0, owned at run time by Alice.** `fleet.yaml` ignores
`/spec/replicas`. Scale with `kubectl -n ai scale deploy/comfyui`.

**Known gaps**
- pipeline-mcp's `model_install` Job writes to `/data/comfyui/models` with no
  nodeSelector, so it lands on sdf1. It needs a pin to breetai (darthzen/tapestry).
- `comfyui-filebrowser` is parked at 0 and still points at sdf1's old tree.
- The SRV workflows use `cuda:1`. breetai has one GPU, so change them to `cuda:0`.

**WP-07 LoRA training Jobs (`train-*.yaml`).** One-off Jobs that train a
character LoRA with `registry.ash4d.com/ash4d-lab/lora-trainer` (source:
`darthzen/tapestry` `trainer/`). They read checkpoints read-only from
`models/checkpoints/` and the dataset from `/data/comfyui/training/<char>/base/`,
and write to `/data/comfyui/training/<char>/runs/<run>/`. They pin one V100 by
UUID like the Deployment, so run them only with `ai/comfyui` and
`ai/llama-server` at 0. They carry no TTL, because Fleet would recreate a reaped
Job: delete the file from git to retire one.
