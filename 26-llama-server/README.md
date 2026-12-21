# 26 — llama.cpp server: Muse Glimmer 1.5 30B (Q8_0 + DFlash-2 drafter) on both V100s

> **2026-12-21: model changed to `bartowski/Muse-Glimmer-1.5-30B-GGUF` Q8_0,
> image to b13537, context to 524288.** See "Muse Glimmer 1.5 (2026-12-21)"
> directly below. The "Qwen4 (2026-12-11)" section after it is the record of
> the previous model, and everything after that describes the Qwen3.8-27B
> setup that ran 2026-09-22 to 2026-12-11; their numbers do not apply to
> Glimmer.

## Muse Glimmer 1.5 (2026-12-21)

- **Why:** Rick, 2026-12-21: "Let's switch to Glimmer over Qwen for now. The
  potential context window increase is very promising, and tokens per second
  isn't a barrier if it's using fewer tokens."
- **Files** in `/var/lib/models/muse-glimmer-1.5-30b/bartowski-Q8_0/`:
  `Muse-Glimmer-1.5-30B-Q8_0.gguf` (29,612,982,656 bytes, sha256
  `12d047faeace2e4f4f8869956196039ee234d8bc2c6372402038d3524ff221e9`) and
  `dflash-Muse-Glimmer-1.5-30B-Q8_0.gguf` (2,959,527,008, sha256
  `1be61a65b35fd9928ce0d54e3f5cac122f7550749739f7e8c8f8180321b9cdfd`).
  Downloaded and checksum-verified 2026-12-20. The `download.sh` beside them
  was written afterwards in the same form as the other models' and has not
  itself been run.
- **Stock build, not uncensored.** Every model served here since 2026-09-22
  was an uncensored build, and Tapestry extraction was kept on the local model
  (2026-12-07) because it had no soft refusals. This file's refusal behaviour
  is not measured. Uncensored Q8_0 builds of Glimmer exist
  (`KarlKinda/Muse-Glimmer-1.5-30B-Uncensored-GGUF`, 29.6 GB) and are not on
  disk.
- **No vision.** Qwen4 ran with its projector; Glimmer's
  (`mmproj-...-bf16.gguf`, 3.85 GB) is not on disk and `--mmproj` is not set.
- **Alias** `muse-glimmer-1.5-30b`. Clients still naming
  `qwen4-35b-a3b-uncensored` or `qwen3.8-27b-uncensored` keep working
  (single-model mode ignores the name).
- **Image** `server-cuda12-b13537`, pinned by digest. Glimmer needs a build
  from 2026-12-18 or later. Qwen4 was run on b13537 too and behaved the same
  as on b12973.
- **Changed args:** `--model`, `--alias`, `--mmproj` (removed),
  `--spec-draft-model` (the DFlash-2 drafter), `--spec-type draft-dflash` (was
  `draft-mtp`), `--spec-draft-n-max` (removed; the build's default is 3),
  `--ctx-size 524288` (was 262144).
- **Unchanged:** f16 KV, 5 slots, unified KV, 16 GiB prompt cache, layer
  split 1,1, `--reasoning-effort high`, sampling profile (temp 0.15; Meta's
  card recommends temp 1.0 / top-p 0.95 / top-k 64), memory limits, GPU pin.

### Measured on this box (2026-12-20 and 2026-12-21, b13537, these flags)

VRAM after long prompts, in MiB as DCGM reports them (each card has 32,510):

| Context pool | Card 0 | Card 1 | Total of 65,020 |
|---|---|---|---|
| 262144 | 18,855 | 20,373 | 39,228 |
| **524288 (current)** | 21,421 | 23,195 | 44,616 |
| 1048576 | 26,557 | 28,843 | 55,400 |

About 21 KiB of f16 KV per token (5,388 MiB per 262144 tokens). Readings taken
right at load are 1-4 GiB lower. Qwen4 at 262144 held 25,671 / 28,015 (53,686).

Speed and results against Qwen4 (same test set, both at 262144):

| | Glimmer 1.5 Q8_0 | Qwen4 35B-A3B Q8_0 |
|---|---|---|
| Prompt reading, ~7K / 27K / 55K tokens | 1228 / 1212 / 1132 tok/s | 2001 / 1833 / 1578 tok/s (at 8.5K / 34K / 68K: the same text is ~20 % fewer tokens for Glimmer) |
| Decode, short to 64K context | 56-63 tok/s | 83-90 tok/s |
| Graded items (math, code, extraction, instructions, long-context recall) | 22 / 22 | 21 / 22 |
| 18 shared reasoning items | 210 s, 11.8K output tokens | 113 s, 11.2K output tokens |
| Drafter | DFlash-2: 69-92 % accepted, 3.1-3.8 tokens per step | MTP n-max 2 |

Long prompts (2026-12-21, one cold prompt each, three facts planted at 20 %,
50 % and 85 % of the text, reasoning effort low):

| Pool | Prompt | Read | Decode after it | Found all three |
|---|---|---|---|---|
| 1048576 | 50,422 tokens | 48 s (1,053 tok/s) | 66 tok/s | yes |
| 1048576 | 200,952 tokens | 279 s (720 tok/s) | 27.5 tok/s | yes |
| 524288 | 50,422 tokens | 58 s (864 tok/s) | 49 tok/s | yes |
| 524288 | 200,952 tokens | 310 s (647 tok/s) | 29 tok/s | yes |

Decode figures in this table come from 77 generated tokens each.

- **Not measured:** refusal rate, tool calling through Gwen's own turn loop,
  whether `reasoning_effort: none` can be made to stop the reasoning (it did
  not in the benchmark), tensor split mode, a prompt longer than 201K tokens,
  host-RAM cost of the prompt cache at this pool size.
- **Go back:** revert this commit. The Qwen4 files are still in
  `qwen4-35b-a3b-uncensored/openuncensored-Q8_0/`, and b13537 runs Qwen4, so
  the image line can stay.

## Qwen4 (2026-12-11)

- **Files** in `/var/lib/models/qwen4-35b-a3b-uncensored/openuncensored-Q8_0/`:
  `Qwen4-35B-A3B-Uncensored-Q8_0.gguf` (59,402,710,592 bytes),
  `mtp-Qwen4-35B-A3B-Uncensored-Q8_0.gguf` (2,018,664,608),
  `mmproj-Qwen4-35B-A3B-Uncensored-BF16.gguf` (902,822,528), and the
  `download.sh` that fetches and sha256-checks them.
- **Alias** `qwen4-35b-a3b-uncensored`. Clients still naming
  `qwen3.8-27b-uncensored` keep working (single-model mode ignores the name).
- **Image** `server-cuda12-b12973`, pinned by digest.
- **Changed args:** `--model`, `--alias`, `--mmproj` (new), `--split-mode
  layer` (was tensor), `--lazy-mode auto` (new, keeps the 20B n-gram table on
  disk), `--spec-draft-model` (new, MTP head is a sidecar), `--reasoning-effort
  high` (was `reasoning_effort: medium`, which Qwen4 does not have).
- **Unchanged:** 262144 ctx, f16 KV, 5 slots, unified KV, 16 GiB prompt cache,
  MTP depth 2, sampling profile, memory limits, GPU pin.
- **Not measured on this box:** VRAM per card, KV bytes per token, decode and
  prefill speed, MTP acceptance, tensor split mode, whether
  `--spec-draft-model` is the right way to hand over a local MTP sidecar.
  Record them here after the first load.
- **Why, and what is known:** published refusals for this file are 2/100
  thinking off and 3/100 thinking on (stock 97 / 99). The 2026-12-04 Gwen
  harness (cloud, same weights, thinking on): 94 % correct first tool and 72 %
  mechanical task completion against 100 % and 92 % for the 27B, at about 3x
  the speed.
- **Go back:** revert this commit. The 27B file is still in
  `qwen3.8-27b-uncensored/mradermacher-Q8_0/`.

    kubectl apply -f llama-server.yaml

Upstream `ghcr.io/ggml-org/llama.cpp` `server-cuda12` image (pinned by digest,
build b12888 since 2026-12-01; b11058 before that) serving `mradermacher/Qwen3.8-27B-Uncensored-GGUF` at **Q8_0**
(the orcarouter abliteration of Qwen3.8-27B) from a hostPath on the 9100 PRO
NVMe (`/var/lib/models`). GPU access is by `runtimeClassName: nvidia` plus an
explicit `NVIDIA_VISIBLE_DEVICES` pair of UUIDs — **not** a device-plugin
`nvidia.com/gpu` request, which would let the plugin pick GPUs and could hand
out the GTX 1070.

OpenAI-compatible API at `http://192.168.7.165:8080/v1`; llama.cpp's own web UI
at `/`; Prometheus metrics at `/metrics`. Model alias is
`qwen3.8-27b-uncensored`.

**This displaces 04-ollama and 07-comfyui**, both declared at 0 replicas while
it runs. Decided 2026-09-20. To go back: set `replicas: 0` here, then
`replicaCount: 1` in `04-ollama/values.yaml` and `replicas: 1` in
`07-comfyui/comfyui.yaml`. Alice (through pipeline-mcp) owns the llama-server
and comfyui replica counts at run time (WP-02); the values in git are
first-install counts only. Ollama's replicaCount in 04-ollama is still
Fleet-managed.

## History

| Date | Model | Why |
|---|---|---|
| 2026-09-20 | Qwen3.8-Flash-Next (unsloth UD-Q4_K_XL → UD-IQ4_XS → mradermacher uncensored IQ4_XS) | Try the 125B MoE preview. See "Flash-Next" below — everything needed to run it again is there. |
| 2026-09-22 | Qwen3.8-27B-Uncensored Q8_0 (mradermacher) | Rick: back to the 27B, uncensored. Served here rather than by 04-ollama because llama-server can do things Ollama cannot (next section). |
| 2026-12-11 | Qwen4-35B-A3B-Uncensored Q8_0 (OpenUncensored) | Rick: replace the 27B with an uncensored Qwen4 35B. |
| 2026-12-21 | **Muse-Glimmer-1.5-30B Q8_0** (bartowski, stock) | Rick: switch to Glimmer for now, for the larger context window. Benchmarked against Qwen4 on 2026-12-20. |

## Why llama-server for the 27B and not Ollama

04-ollama already ran this model with MTP, flash attention, f16 KV, 131k
context and keep-alive forever, so raw decode speed is close. The gains are
the things Ollama has no knob for:

- **Two slots sharing one KV window** (`--parallel 2 --kv-unified`). A lone
  Hermes turn can use the whole 262k pool; two clients share it. Ollama
  reserves a full window per slot, which is why it ran one slot and queued.
- **Prompt cache in host RAM** (`--cache-ram 16384`). A slot handed to another
  client parks its KV state and restores it on the next turn. Ollama
  recomputes the prefix.
- **Tunable MTP depth** (`--spec-draft-n-max`, 1–6). Ollama fixes it in the
  tag. Low-temperature precise sampling raises acceptance.
- **Prompt-processing batch 2048/512** (Ollama: 512) — time to first token on
  a long Hermes preamble.
- **Reasoning control per request** — `reasoning_effort` via
  `chat_template_kwargs`, `--reasoning-budget`, thought/content separation.
- **Context honoured on `/v1`.** Ollama ignores per-request `num_ctx` there.

## What the model is

Qwen3.8-27B: dense 27.3B, arch `qwen35` — 64 blocks, hybrid Gated DeltaNet /
full attention at a 1:4 interval (`qwen35.full_attention_interval 4`), 4 KV
heads, native context 262144, plus a one-block multi-token-prediction head
(`qwen35.nextn_predict_layers 1`, tensors `blk.64.nextn.*`). Read from the
GGUF header on 2026-09-22; mradermacher's Q8_0 carries exactly the same 866
tensors as unsloth's, so the MTP head is present. orcarouter's own GGUF repo
is gated (`gated: auto`), which is why mradermacher's is the source.

Abliteration (orcarouter, refusal-direction orthogonalization) is the same
treatment as the Flash-Next uncensored quant. No quality evaluation has been
done on this box — the Ollama tag ran the base model.

## Memory budget (2026-09-22, derived — confirm from the load log)

- Weights: 29.0 GB decimal (Q8_0, incl. the 1.3 GB output head and the MTP
  block).
- KV: **64 KiB/token at f16** on this arch (measured from Ollama's load log,
  2026-07-30/09-03; `head_count_kv` alone cannot be used because the hybrid
  layer ratio is what sets it). 262144 ctx → 16 GiB, one unified pool.
- Compute / MTP buffers: ~5 GiB, mostly on card 0.
- Total ≈ 50 GB of 64 GiB. Ollama measured 47 GB for the same model at 262k,
  one slot.
- `--tensor-split 30,35`: card 0 ≈ 13.4 GB weights + 7.4 GiB KV + buffers;
  card 1 ≈ 15.6 GB weights + 8.6 GiB KV. Rebalance if either card sits above
  29 GiB after load.
- Host RAM: 62 GiB. The mapped file is page cache (reclaimable); the prompt
  cache is up to 16 GiB anonymous. Pod limit 40Gi.
- The GTX 1070 (8 GB, Pascal) is deliberately excluded from the pin.

## Measurements (2026-09-22, first load)

Load log: `n_slots = 2, n_ctx_slot = 262144, kv_unified = true`, MTP draft
context created against the target model. Model load is under a minute when
the file is in page cache. `nvidia-smi` after load, KV pre-allocated for the
full 262k pool: **card 0 21.3 GiB, card 1 28.3 GiB** (49.6 GiB total — the
~50 GB estimate held, but the derivation put too much on card 0; card 1 also
carries the output head, the MTP block and their compute). Both cards have
headroom, so the 30:35 split stays; move 2–3 layers to card 0 only if card 1
ever climbs past ~30 GiB.

`/v1/chat/completions` `timings`, precise sampling, `reasoning_effort: low`,
256 generated tokens, prompts of 11.7k and 39k tokens:

| Config | pp tok/s @ 11.7k | tg tok/s @ 11.7k | pp @ 39k | tg @ 39k | draft accepted |
|---|---|---|---|---|---|
| **layer split, MTP n-max 2 (current)** | **975** | **48–50** | **815** | **36.6** | 75–83 %, mean 2.5–2.7 tok/step |
| layer split, MTP n-max 4 | 950–958 | 44–50 | 731 | 24.0 | ~59 % |
| layer split, MTP off | 1111–1117 | 17.5–21.1 | 855 | 12.6 | — |
| row split, MTP n-max 2 | — | — | — | — | **does not load** on b11058: `device CUDA0 does not support split buffers` |

MTP is worth **2.4–2.9× on decode** for ~13 % of prompt-processing speed.
Depth 4 drafts more than the model accepts and loses at long context. Row
split is not available in this build's CUDA backend, so layer split is not a
choice. For scale: Flash-Next (uncensored IQ4_XS) measured 220 pp / 33–34 tg
on the same cards; Ollama was never benchmarked on this 27B tag.

## b12888 (2026-12-01)

Image bumped b11058 -> b12888 (`server-cuda12-b12888`), same args; all 32 flags
were checked against the new `--help` first. Ready 62 s after the pod started.
The benchmark tables above are b11058 numbers and were not re-run like for
like, so treat the comparison as indicative only:

| | b11058 (recorded) | b12888 |
|---|---|---|
| VRAM after load | 24.6 / 24.6 GiB (2026-12-01) | 23.9 / 23.8 GiB |
| prefill | 868-879 tok/s @ 30.9K (2026-10-28) | 981-987 tok/s @ 27.8K |
| decode, short ctx, 512 tok | 71 tok/s (2026-10-28) | 62 tok/s, 58 % draft acceptance (different prompt) |
| decode, ~28K ctx, 512 tok | 45-52 tok/s @ 30.9K | 73-76 tok/s, 95 % acceptance (repetitive synthetic prompt, flatters MTP) |

New in the load log: `Flash Attention over K/V rows not supported, set to
disabled` for layers 3 and 64 (tensor split). Whether b11058 did the same
silently is unknown. b12888 also has `--moe-cache-mib` / `--moe-cache-cpu-share`
(no use on the dense 27B; relevant to Flash-Next) and `--kv-unified-per-slot`.

## Tuning order

1. `--spec-draft-n-max` — try 1–6; the optimum is hardware-specific
   (unsloth's guidance). Watch `/metrics` draft acceptance.
2. `--split-mode row` A/B — dense model, PCIe-only cards (PHB, no NVLink).
   Keep whichever wins decode without hurting prompt processing.
3. `--tensor-split` — from the measured per-card use, not from the derivation
   above.
4. Volta flash-attention: upstream runs SM 7.0 on the generic head-256 kernel
   config; the sm70-specific one is draft PR #27997. Works, slower at long
   context.

## Sampling

Server defaults are the **precise coding profile** (temp 0.15, top_p 0.9,
top_k 20, min_p 0, presence 0, repeat 1.0) — the same numbers as the
04-ollama `qwen3.8:27b-mtp-q8-precise` tag, chosen after the fossa-mcp
hallucination incident. Chat-style callers can send unsloth's thinking
defaults (temp 1.0, top_p 0.95, top_k 20) per request. `reasoning_effort`
defaults to `medium` via `--chat-template-kwargs`; override per request
through `chat_template_kwargs` (`xhigh`, `medium`, `low`, `none`).

## Host side

Model files are pulled onto sdf1 by a `download.sh` next to each model
directory under `/var/lib/models` (resumable `curl`, logs to `download.log`
alongside). The pod's init container waits until the model file matches its
exact byte size from the Hugging Face tree API, so a pod scheduled before the
download finishes simply waits rather than CrashLooping.

The first start also JIT-compiles the image's PTX for SM 7.0 (the CUDA 12.8
image ships `70-virtual`, not a Volta binary). `CUDA_CACHE_PATH` points at a
hostPath (`/var/lib/models/.nv-cache`) so that cost is paid once, not per
restart. The startup probe allows an hour.

Host driver is 580.x (CUDA 13.0). A CUDA 13 **toolkit** cannot build for Volta;
CUDA 12.x binaries still run. Any rebuild must use a 12.x toolkit with
`-DCMAKE_CUDA_ARCHITECTURES=70`.

On disk (`/var/lib/models`, 2026-09-22):

| Directory | Contents |
|---|---|
| `qwen3.8-27b-uncensored/mradermacher-Q8_0/` | **current** — 29.0 GB, one file |
| `qwen3.8-flash-next-uncensored/mradermacher-IQ4_XS/` | Flash-Next uncensored, 98.4 GB |
| `qwen3.8-flash-next/{UD-Q4_K_XL,UD-IQ4_XS,MTP}/` | Flash-Next unsloth quants + MTP head, 194 GB |

## Flash-Next (parked, 2026-09-20 → 09-22)

Everything needed to run it again. An experimental preview of the Qwen4
architecture (`qwen4exp`): 125B MoE (512 experts per layer, 10 routed + 1
shared, ~6B active) plus a **51B n-gram embedding table** looked up by the
last two or three tokens, plus a 4B MTP head. The table does no arithmetic and
is read a few ~90-byte rows per token, so it stays on disk behind a memory map
(`--override-tensor per_layer_token_embd=CPU`); that is the whole reason a
180B-parameter model ran here.

Sizes from the GGUF headers (decimal GB):

| Quant | File | Routed experts | N-gram table | Always-on |
|---|---|---|---|---|
| unsloth UD-IQ4_XS | 93.7 | 59.5 | 28.8 | 5.3 |
| unsloth UD-Q4_K_XL | 111.3 | 77.0 | 28.8 | 5.5 |
| mradermacher IQ4_XS (uncensored) | 98.4 | 66.4 | 28.8 | 3.3 |

Placements that ran (all 2026-09-20), each an args change:

| Quant | `--n-cpu-moe` | `--tensor-split` | pp / tg tok/s |
|---|---|---|---|
| UD-Q4_K_XL | 18 | 33,15 | 102 / 22–24 |
| UD-IQ4_XS | 8 | 28,20 | 170 / 27–28 |
| mradermacher IQ4_XS | 9 | 28,20 | 220 / 33–34 |

Plus `--ctx-size 65536`, q8_0 KV, `--load-mode mmap`, memory limit 56Gi (the
CPU-side experts are file-backed), and the memory budget rule: llama.cpp splits
layers by *count*, card 0 carries ~5 GiB of KV/compute buffers, so
k ≈ N + (48 − N)/2 and then check bytes per card from the per-layer sizes in
the header (targets card 0 ≤ 27.5 GB, card 1 ≤ 30 GB). The first XL attempt
with an even split OOMed card 1 at 37.8 GiB. Flash-Next's MTP head needs the
`danielhanchen/llama.cpp` `qwen4exp/mtp` branch (draft PR #27836), i.e. a BCI
rebuild via lab-image-build — never done.
