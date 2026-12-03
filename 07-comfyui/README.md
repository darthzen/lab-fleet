# 07 — ComfyUI + filebrowser

Fleet bundle (`fleet.yaml`); no manual `kubectl apply`.

`mmartial/comfyui-nvidia-docker`, **pinned by digest**, with its basedir on a
**hostPath** at `/data/comfyui` (the /data btrfs pool), not Longhorn — it moved
off a 150Gi Longhorn PVC on 2026-08-28. GPU access is by
`runtimeClassName: nvidia` plus an explicit `NVIDIA_VISIBLE_DEVICES` list of
**both** Tesla V100 UUIDs (cuda:0 = SeedVR2 DiT, cuda:1 = VAE) — **not** a
device-plugin `nvidia.com/gpu` request, which would let the plugin pick
whichever GPU it liked and override the pin. Ollama (`04-ollama/values.yaml`)
pins the same two cards; the two take turns.

**Replicas: declared 0, owned at run time by Alice.** The pod has been parked
since 2026-09-20 (26-llama-server holds both V100s). The `replicas:` value in
git is the count on first install only: `fleet.yaml` sets
`diff.comparePatches` to ignore `/spec/replicas`, so Fleet does **not**
reconcile a hand-scale or Alice's patch (WP-02, via pipeline-mcp) back to 0.
Scale with `kubectl scale` / the sdf1-toggle skill, not by editing git.

**Torch and the V100s (sm_70).** Torch is not baked into the image. The
image's init script installs it at start into the venv on the hostPath
(`/data/comfyui/run/venv`), pinned to `torch==2.6.0` from the cu124 index for
the `ubuntu22_cuda12.4.1` build base. The image digest pin stops a rebuilt
`-latest` tag from changing that logic; the `comfyui-torch-pin` ConfigMap
(`UV_CONSTRAINT` / `PIP_CONSTRAINT`) stops a custom node's requirements from
upgrading torch. Verify without a GPU through the filebrowser pod — the
output is what `torch.cuda.get_arch_list()` returns and must include `sm_70`:

    kubectl -n ai exec deploy/comfyui-filebrowser -- grep -aoE 'sm_[0-9]+( sm_[0-9]+)+' \
      /srv/run/venv/lib/python3.10/site-packages/torch/lib/libtorch_python.so

The filebrowser deployment (always on, no GPU) mounts the same hostPath at
`/srv` for model/workflow management; its own config is on a small Longhorn
PVC (`comfyui-filebrowser-config`) rather than an emptyDir, because
`filebrowser.db` holds the auth state. `glm-model-pvc` (Longhorn) holds large
model files.

`comfyui-user-script.yaml.txt` is **reference only, not applied** — a pip
dep-persistence hook that was committed but never reached the cluster. Apply and
verify it by hand before folding it back into `comfyui.yaml`.

**Pinned custom nodes and models (`comfyui-addons`).** An init container
(`addons`, SUSE BCI base by digest) reads the `comfyui-addons` ConfigMap and
makes the hostPath match it before ComfyUI starts: custom-node repos at a
fixed commit (GitHub tarball) and model files at a fixed sha256 (Hugging Face
URLs pinned to a repo commit). A verified file is recorded under
`/data/comfyui/run/.addons` and is not re-hashed while its size and mtime
hold; a mismatch or download failure fails the init container rather than
start ComfyUI with a bad file. It installs no Python packages, so the torch
constraints are untouched. Added for WP-07 trial 2 (face likeness):
ComfyUI_InstantID + ComfyUI_IPAdapter_plus, the InstantID ControlNet and
adapter, IP-Adapter FaceID PlusV2 SDXL (+ LoRA, ViT-H encoder), and the
insightface antelopev2 / buffalo_l packs. To add one, append a line and commit.

**WP-07 LoRA training Jobs (`train-*.yaml`).** One-off Jobs that train a
character LoRA with `registry.ash4d.com/ash4d-lab/lora-trainer` (source:
`darthzen/tapestry` `trainer/`). They read checkpoints read-only from
`models/checkpoints/` and the dataset from `/data/comfyui/training/<char>/base/`,
and write to `/data/comfyui/training/<char>/runs/<run>/`. They pin one V100 by
UUID like the Deployment, so run them only with `ai/comfyui` and
`ai/llama-server` at 0. They carry no TTL, because Fleet would recreate a reaped
Job: delete the file from git to retire one.
