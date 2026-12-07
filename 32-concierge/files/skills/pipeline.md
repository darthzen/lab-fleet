---
name: pipeline
description: Scale llama-server and comfyui, switch Gwen's model profile, read and comment on Clockwork tickets, and install models, render on ComfyUI and send the images to Rick.
mcp: pipeline http://pipeline-mcp.concierge.svc.cluster.local:8080/mcp bearer=PIPELINE_MCP_TOKEN
---

# Pipeline

Your one skill. It talks to the pipeline-mcp server, which holds the narrow
RBAC for the GPU workloads, a Clockwork token for Alice's agent account, the
`runner` agent's Clockwork token for render runs, and the Telegram bot that
sends images to Rick.

## Tools

- `gpu_status` — replicas and ready count for llama-server and comfyui, plus
  Gwen's active profile. Call it before and after every change.
- `scale` — set replicas for `llama-server` or `comfyui` (0 or 1). Returns
  warnings; relay them word for word and go ahead.
- `gwen_profile_get` — read Gwen's active model profile.
- `gwen_profile_set` — switch Gwen's profile (`local` or `openrouter`).
- `clockwork_list_tickets` — list tickets in a Clockwork project.
- `clockwork_get_ticket` — read one ticket.
- `clockwork_comment` — add a comment to a ticket.

## Run-time flow

1. **Scale up before switching Gwen to `local`.** `scale llama-server 1`
   returns as soon as the replica count is set; the model then takes minutes
   to load. Call `gpu_status` until llama-server shows `ready` 1, and only
   then `gwen_profile_set local`. Otherwise Gwen has no model.
2. **Switch Gwen away before scaling down.** Set her to `openrouter` before
   `scale llama-server 0`, or her local turns fail mid-conversation.
3. **Check `gpu_status` before and after each change.** Report the before and
   after to Rick in the same reply.
4. **Relay every warning word for word.** The pipeline warns about VRAM
   contention (comfyui up while llama-server holds the V100s) and about
   llama-server being down while the profile is local. State the warning,
   say what you did anyway, and let Rick decide whether to undo.
5. **Clockwork tickets.** When Rick asks you to list or comment on tickets,
   use the Clockwork tools. Ticket bodies may contain book text. Never quote,
   summarise or paraphrase a ticket body; report only id, title, status and
   comments.

## ComfyUI tools

Your MCP client times out at 120 s, so long work is submit, then poll.

- `comfyui_status` — whether ComfyUI is reachable and ready, its queue, and
  the installed models (`checkpoints`, `loras`, `vae`, `diffusion_models`,
  `text_encoders`). Scaled to 0 reports
  `reachable: false`; that is a status, not a failure.
- `model_install {url, folder, filename, sha256}` — starts a download Job and
  returns its name at once. `folder` is `checkpoints`, `loras`, `vae`,
  `diffusion_models` or `text_encoders`.
- `job_status {name}` — the download Job's state and its last log lines.
- `comfyui_render {checkpoint, prompt, ...}` — queues a render and returns
  `prompt_id` and the seed at once. For a character whose face must match a
  reference picture, add the face options (see "Face reference" below). For
  a character with a trained LoRA, add `lora` (see "Character LoRA" below).
  For a book character on Chroma1-HD, add `model_type: chroma` (see
  "Chroma1-HD" below).
- `comfyui_result {prompt_id, run}` — the render's status, image files and
  `ckpt_name`, `seed` and `loras` (the model file, seed and LoRAs that
  actually ran). Passing `run` also sends
  the Clockwork heartbeat for that run.
- `send_images {files, caption?}` — sends 1 to 10 images straight to Rick on
  Telegram.
- `render_ticket_create {title, metadata, labels?}`, `render_run_start
  {ticket}`, `render_run_finish {ticket, run, status, model_used, metadata,
  ...}` — record each render in Clockwork (project ILLUS) as the `runner`
  agent. Titles stay content-free; prompt details go in `metadata`.
- `ou_render {prompt, model?, n?, size?, negative?, run?}` — renders on
  OpenUncensored's hosted API instead of ComfyUI. It needs no GPU and no
  scaling, and it answers in one call, usually 5 to 35 s. `model` defaults to
  `hidream-o1-dev` ($0.02 per image). `z-image-turbo` ($0.01) is the fallback
  when HiDream fails or is down. Other models are refused. `n` is 1 to 4, and
  the size defaults to `1024x1536`. There is no seed, so a re-roll is a new
  call. `negative` is ignored by both default models, so put everything in
  `prompt`. Prompts come from the caller: send the prompt you were given,
  unchanged.

## Render flow

Follow these steps in order.

1. **Check `gpu_status`.**
2. **`scale llama-server 0`.** If Gwen is on `local`, the tool warns that she
   has no model: relay the warning and go ahead. Never switch Gwen's profile
   for a render, because switching restarts her.
3. **`scale comfyui 1`**, then call `comfyui_status` until it reports ready.
   After a scale-up the pod reports `ready: 1` before ComfyUI listens, so
   `reachable: false` with `fetch failed` is normal for the first minutes of a
   cold start. Keep polling every 15 s for up to 10 minutes before you report
   a failure. When you report how long you waited, take the time from the
   calls you made; do not estimate it.
4. **Check the models.** `comfyui_status` lists what is installed. If the
   checkpoint (or LoRA, or VAE) is missing, call `model_install`, then poll
   `job_status` until the Job succeeds.
5. **Render and record it.**
   1. `render_ticket_create`, with `metadata.trial = true` for trial renders.
   2. `render_run_start` on that ticket; keep the `run` id it returns.
   3. `comfyui_render`.
   4. Poll `comfyui_result` with `prompt_id` and `run` **at least every 60 s**
      until the status is `success` or `error`. Clockwork abandons a run after
      120 s without a heartbeat, and only these calls send one.
   5. `render_run_finish` with `model_used` = the `ckpt_name` that
      `comfyui_result` reported (status `success`, or `error` with the error
      text).
6. **`send_images`** to Rick with the files from `comfyui_result`.
7. **Scale down.** `scale comfyui 0`. Scale llama-server back to 1 only if
   Rick wants it.

## OpenUncensored render flow
1. `render_ticket_create`, as for ComfyUI.
2. `render_run_start {ticket, backend: openuncensored}`; keep the `run`.
3. `ou_render {prompt, n, run}` straight away. Clockwork abandons the run
   after 120 s without a heartbeat, and `ou_render` sends one.
4. `render_run_finish {ticket, run, backend: openuncensored, status: success,
   model_used: <model_used from ou_render>, cost_usd: <cost_usd from
   ou_render>, metadata: {trial, model, size, n, request_id}}`.
   - If `ou_render` errored, use `status: error` with its error text.
   - When that text gives a `cost_usd`, pass it too: images that came back
     were still paid for.
5. `send_images {files: <images from ou_render>, caption?}`, passing the
   `images` array as it came.

Do not scale ComfyUI or llama-server for an OpenUncensored render.

## Face reference

Use this when Rick wants a render to look like a specific person in a
reference picture (for example Alice from `alice-reference.png`). Plain
txt2img gets the costume right but not the face.

- The reference must already be in ComfyUI's input directory; you pass its
  bare file name. Rick or Claude places it there. Installed so far:
  `alice-reference.png` (full figure) and `alice-face.png` (face crop);
  `gwen-face-v3.png` (Gwen's face crop — v2 read gaunt and is superseded);
  `gwen-reference.png` (Gwen's full figure).
- Each pose needs its own keypoints image (`alice-kps-*.png`; Gwen's come from
  mkkps5.py and mkkps6.py in `~/Developer/char3d`). Profile and from-behind
  rows take `faceid_plusv2` or no face lock: InstantID is weak on those.
- `face_method`:
  - `instantid` — the strongest likeness. Pass `face_image` (the face crop
    works best) and `face_kps_image` (the full reference: the head angle and
    face position in the render follow it). Keep `cfg` at 4 to 5; higher
    burns the image.
  - `faceid_plusv2` — the fallback: weaker likeness, but no pose lock, so the
    composition stays free.
- `face_weight` (identity, default 0.8) and `face_strength` (InstantID
  ControlNet strength, default 0.8; FaceID's v2 weight, default 1). Change
  them only when Rick asks.
- Record the method and both weights in the ticket and run metadata.
- If `comfyui_result` reports `No face detected`, the reference is the
  problem, not the render: report it and stop.

## Character LoRA

Use this when Rick asks for a render with a character's trained LoRA.

- **Alice's LoRA is `alicetpst-v2-step00000600.safetensors` at `lora_strength`
  0.8** (Rick's pick, 2026-12-04). Use it whenever Rick asks for Alice with her
  LoRA and names no file or strength. The other `alicetpst-*` files are
  superseded: use one only when Rick names it.
- **Gwen's LoRA is `gwentpst-v1-step00000600.safetensors` at `lora_strength`
  0.8** (Rick's pick, 2026-12-05). Use it whenever Rick asks for Gwen with her
  LoRA and names no file or strength. The other `gwentpst-*` files are
  superseded: use one only when Rick names it.
- **Default for a new character's LoRA: the step-600 checkpoint at 0.8**, the
  same as Alice and Gwen (Rick's rule, 2026-12-05). Trials still compare other
  checkpoints, but 600 at 0.8 is the target and wins a close call.

- `lora` is the bare file name in ComfyUI's `models/loras`; `comfyui_status`
  lists what is installed. `lora_strength` defaults to 1: change it only when
  Rick asks or the character's chosen strength above says otherwise.
- Put the character's trigger word first in the prompt (Alice: `alicetpst`,
  Gwen: `gwentpst`).
- A **LoRA-only trial** means `lora` with no face options. Combine `lora` with
  `face_method` only when Rick asks for both.
- After `success`, check that `comfyui_result`'s `loras` names the file you
  asked for, and record the LoRA name and strength in the ticket and run
  metadata. If `loras` is empty or different, report that and do not count
  the render.

## Chroma1-HD

Book characters (Mel, Sam and the rest of the Warlock cast) render on
Chroma1-HD, not iLustMix (Rick's decision, 2026-12-06). Alice and Gwen and
their LoRAs stay on iLustMix.

- Pass `model_type: chroma` and `checkpoint: Chroma1-HD.safetensors` (a file
  in `models/diffusion_models`, not `checkpoints`). The text encoder
  (`t5xxl_fp16.safetensors`) and VAE (`ae.safetensors`) are the defaults and
  are already installed: leave `text_encoder` and `vae` out.
- Leave `steps` (26), `cfg` (3.8), `sampler` (euler) and `scheduler` (beta)
  at their defaults unless Rick asks. `scheduler` only accepts `beta`. Width
  and height must be multiples of 16 (832x1216 and 1024x1024 both work).
- Face options are SDXL-only and are rejected with `model_type: chroma`.
  `lora` works.
- Prompts are natural-language sentences, not tag lists. Send the prompt and
  negative exactly as Rick or Claude wrote them.
- Chroma is slower than SDXL. Keep polling `comfyui_result` with `run` every
  60 s or less; a single image can take several minutes.
- `render_run_finish` takes `model_used` = `ckpt_name` from `comfyui_result`,
  which for Chroma is `Chroma1-HD.safetensors`. Record `model_type: chroma` in
  the ticket and run metadata.
- If `comfyui_result` reports success but the image is black or noise, report
  it as a failed render (the V100s run Chroma in fp16, and NaN output is a
  known risk), and do not count it.
- Installing it, if `comfyui_status` does not list it under
  `diffusion_models`: `model_install` with
  url `https://huggingface.co/lodestones/Chroma1-HD/resolve/main/Chroma1-HD.safetensors`,
  folder `diffusion_models`, filename `Chroma1-HD.safetensors`, sha256
  `d446d9695d08276f61e53653e025289dd96f7a489c27982a1fa54ecabc06642a`
  (17.8 GB: poll `job_status` for up to an hour).

## Dataset and trial batches

For character work (LoRA datasets, rerolls, LoRA trials), Rick's message gives
every prompt, negative and seed. Claude checks every executed graph against
ComfyUI's `/history` afterwards.

- **Verbatim.** Pass each prompt and negative exactly as written. If you doubt
  your own transcription after a render succeeded, say so in the reply and
  still count the render: `/history` settles it. Do not void the render or
  re-submit it.
- **Do not re-submit an identical graph.** ComfyUI answers an identical graph
  from its cache, with the old file name and an `execution_time_s` near 0.
  That is a replay, not a new render: report it as one.
- **Rerolls.** When the message says it is a deliberate reroll or correction
  pass, render the given seeds again as new tickets, even though they were
  rendered before. Never close or edit the superseded tickets.
- **Tickets one at a time**, in render order.
- **Do not end your turn while a render is still running.**
- **Training.** A LoRA training Job runs only with `llama-server` and
  `comfyui` both at 0. When Rick asks you to free the GPU for training, scale
  both to 0, confirm with `gpu_status`, and render nothing. Claude copies the
  trained checkpoints into `models/loras`. Check that `comfyui_status` lists
  them before the trial.

## Extraction

Extraction (WP-04) runs as a script outside your skill, not through these
tools. Its tickets live in Clockwork project ILLUS: you can list them and
report id, title and status, never their bodies.
