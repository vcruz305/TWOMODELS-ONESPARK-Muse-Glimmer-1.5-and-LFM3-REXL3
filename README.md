# TWOMODELS-ONESPARK: Muse Glimmer 1.5 + LFM3 on one DGX Spark

[![Follow @vic305 on X](https://img.shields.io/badge/Follow-%40vic305-000000?style=for-the-badge&logo=x&logoColor=white)](https://x.com/vic305)

Run **Muse Glimmer 1.5 30B SAGE REXL3 4.38 bpw** (or **METAMUSIL-1.5**) as the main agent and **LFM3-1.7B SAGE REXL3 8.00 bpw**
(or **LFM3-VL-2B**) either as a **single high-speed subagent (`LFM3_SLOTS=1`)** or as **up to 4 parallel subagents (`LFM3_SLOTS=4`)**
on **one** DGX Spark (GB10, `sm_121`), the lead at full **262,144-token** context, built directly from the two open experimental
production PRs on [REXL3](https://github.com/REXL3/REXL3) (`rexl3-serve`) with DFlash-2 speculative decoding on both models.
Includes a tested [Hermes Agent](https://github.com/NousResearch/hermes-agent) configuration where every
`delegate_task` call runs on LFM3.

| One DGX Spark, both models loaded | Muse Glimmer 1.5 (lead) | LFM3-1.7B (1 subagent · single stream) | LFM3-1.7B (4 parallel subagents) |
|---|---:|---:|---:|
| Slots (`bin/up.sh` + `hermes/install.sh`) | `MUSE_SLOTS=1` or `4` (`:8899`) | `LFM3_SLOTS=1` (`:8898`) | `LFM3_SLOTS=4` (`:8898`, default) |
| Memory footprint / free RAM left | 52.0 GiB GPU (4-slot) | **32 GiB** total / **89 GiB free** (`1`-slot pair) | 23.9 GiB GPU / **39.6 GiB free** (worst case) |
| Decode, other model idle | 57.3 tok/s (coding) · 28.9 tok/s (prose, `xhigh`) | **1,062.1 tok/s** (code patch) · **316.1 tok/s** (prose) | **278.5 tok/s** agg (`74.1 tok/s` each, C=4) |
| Decode, both generating (6.1K prompts) | 29.2 / 20.7 tok/s (C=1 / C=4) | **140.4 tok/s** (0.72 s TTFT) | **86.9 tok/s** agg (`27.6 tok/s` each, 2.38 s TTFT) |
| Cold prefill, other model loaded | 60K: **1,751.1 tok/s** (34.1 s TTFT, 37.9 tok/s dec) | 4K: **24,421.9 tok/s** (0.17 s TTFT) · 32K: **18,727.0 tok/s** (1.7 s TTFT, 229.5 tok/s dec) | Concurrent 32K: **8,105.0 tok/s** (3.9 s TTFT, 98.3 tok/s dec) |
| Needle retrieval (60K / 32K / concurrent) | 2/2 | 1/1 (32K) | 1/1 (concurrent 32K) |
| Tool calling (7 checks, non-stream + stream) | 7/7 | 7/7 | 7/7 |
| Hermes delegation (`0` cross-routed) | Lead planner | **18/18** coding tests (`22.3 s` prompt-to-tests) | **8/8 subagents** (plain + forced schema) |

## Required repositories and model links

| Artifact | Link | Notes |
|---|---|---|
| Runtime engine (REXL3) | <https://github.com/REXL3/REXL3> | lead branch `engine/muse-glimmer-1-5` ([PR #238](https://github.com/REXL3/REXL3/pull/238)); worker branch `engine/lfm3-family` ([PR #250](https://github.com/REXL3/REXL3/pull/250)); both track the latest branch heads |
| Lead pack, base (`4.38 bpw`, default) | <https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw> | `MUSE_VARIANT=base` |
| Lead pack, `METAMUSIL-1.5` (`4.38 bpw`) | <https://huggingface.co/vcruz305/METAMUSIL-1.5-SAGE-REXL3-4.38bpw> | `MUSE_VARIANT=metamusil` |
| Lead DFlash-2 drafter (`4.00 bpw`, required) | <https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw> | shared by both lead variants |
| Upstream lead base | <https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B> | BF16 reference |
| Worker pack, 1.7B (`8.00 bpw`, default) | <https://huggingface.co/vcruz305/LFM3-1.7B-SAGE-REXL3-8.00bpw> | `LFM3_VARIANT=1.7b` |
| Worker pack, VL-2B (`8.00 bpw`) | <https://huggingface.co/vcruz305/LFM3-VL-2B-SAGE-REXL3-8.00bpw> | `LFM3_VARIANT=vl-2b` |
| Worker drafter, 1.7B (`4 bpw`) | <https://huggingface.co/vcruz305/LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir> | bidirectional DFlash-2, required |
| Worker drafter, VL-2B (`6 bpw`) | <https://huggingface.co/vcruz305/LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir> | bidirectional DFlash-2, required |

SAGE is our own mixed-precision quantization method for EXL3. The method is not published.

## Models

| Role | Quantized checkpoint (what runs) | Base model |
|---|---|---|
| Lead (main agent) | [`Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw`](https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw) (or [`METAMUSIL-1.5-SAGE-REXL3-4.38bpw`](https://huggingface.co/vcruz305/METAMUSIL-1.5-SAGE-REXL3-4.38bpw)) plus the [`DFlash-2 4.00 bpw`](https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw) drafter | [meta-models/Muse-Glimmer-1.5-30B](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) |
| Subagents | [`LFM3-1.7B-SAGE-REXL3-8.00bpw`](https://huggingface.co/vcruz305/LFM3-1.7B-SAGE-REXL3-8.00bpw) + [`LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir`](https://huggingface.co/vcruz305/LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir) (default), or [`LFM3-VL-2B-SAGE-REXL3-8.00bpw`](https://huggingface.co/vcruz305/LFM3-VL-2B-SAGE-REXL3-8.00bpw) + [`LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir`](https://huggingface.co/vcruz305/LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir) (`LFM3_VARIANT=vl-2b`) | [LiquidAI/LFM3-1.7B](https://huggingface.co/LiquidAI/LFM3-1.7B) / [LiquidAI/LFM3-VL-2B](https://huggingface.co/LiquidAI/LFM3-VL-2B) |

`bin/download.sh` fetches both the Muse Glimmer 1.5 packs and the LFM3 packs (plus both DFlash-2
drafters) directly from Hugging Face, resuming interrupted downloads. Point `MUSE_MODEL_DIR` /
`LFM3_MODEL_DIR` (and `*_DRAFT_DIR`) at packs you already have to skip the download.

This repo contains only orchestration, configuration and tests. It builds both binaries itself from the
two REXL3 experimental production PR branches; nothing is pinned (`MUSE_REXL3_REF` / `LFM3_REXL3_REF` override
the branch heads for a specific test). See also the standalone single-model recipe
[Meta-Muse-Glimmer-1.5-SAGE-REXL3-recipe](https://github.com/vcruz305/Meta-Muse-Glimmer-1.5-SAGE-REXL3-recipe).

## Quick start

On the Spark, with CUDA 13 (`/usr/local/cuda-13.0`) and Rust 1.89:

```bash
git clone https://github.com/vcruz305/TWOMODELS-ONESPARK-Muse-Glimmer-1.5-and-LFM3-REXL3.git
cd TWOMODELS-ONESPARK-Muse-Glimmer-1.5-and-LFM3-REXL3

bash bin/setup.sh      # builds rexl3-serve from PR #238 + PR #250 for sm_121 (~2 min each)
bash bin/download.sh   # Muse Glimmer 1.5 (~21 GB) + LFM3 (~2.5 GB) + both DFlash-2 drafters
bash bin/up.sh         # LFM3 :8898 (3.6 s), then Muse Glimmer 1.5 :8899 (7.5 s)
bash bin/status.sh
bash bin/down.sh
```

Want **maximum single-stream subagent speed** (`24,421.9 tok/s` 4K FP8 prefill, `1,062.1 tok/s` code-patch
decode, `89 GiB` free RAM) instead of 4-way fan-out? Launch with one slot on the worker (and optionally one
slot on the lead):

```bash
MUSE_SLOTS=1 LFM3_SLOTS=1 bash bin/up.sh
LFM3_SLOTS=1 bash hermes/install.sh
```

Point `MUSE_MODEL_DIR` / `LFM3_MODEL_DIR` (and their `*_DRAFT_DIR` companions) at packs you already have to
skip the download. `bin/setup.sh` can be re-run any time to pick up new branch heads; it never touches
running servers. Operators who already built the binaries can skip the build with `MUSE_BIN=...` /
`LFM3_BIN=...` or `SKIP_BUILD=1`.

## How the two models share the Spark

| | Muse Glimmer 1.5 (lead) | LFM3 (1 subagent · single stream) | LFM3 (4 parallel subagents) |
|---|---|---|---|
| Port | 8899 (localhost, no key) | 8898 (localhost, no key) | 8898 (localhost, no key) |
| REXL3 PR branch | `engine/muse-glimmer-1-5` ([PR #238](https://github.com/REXL3/REXL3/pull/238)) | `engine/lfm3-family` ([PR #250](https://github.com/REXL3/REXL3/pull/250)) | `engine/lfm3-family` ([PR #250](https://github.com/REXL3/REXL3/pull/250)) |
| Context per request | 262,144 (`--max-model-len`) | `65536`–`128000` (pack max `262,144`) | `128000` in Hermes (pack max `262,144`) |
| KV cache | Q4 (`--kv-dtype q4`, `1,048,576`-token pool) | BF16 (single slot, minimal RAM) | BF16 (4-slot pool) |
| Slots | `4` (or `MUSE_SLOTS=1`) | `LFM3_SLOTS=1` | `LFM3_SLOTS=4` (default) |
| Speculative decoding | DFlash-2 drafter (`4.00 bpw`) | `--spec auto` (DFlash-2, up to `1,062.1 tok/s`) | `--spec auto` (DFlash-2, `278.5 tok/s` C=4 agg) |
| Thinking | `--default-thinking template` (`xhigh`) | off by default (`enable_thinking: false`) | off by default (`enable_thinking: false`) |
| Prefix cache | on | on (or `off` for cold prefill benches) | on (4096-token prefill chunks) |
| Prefill | hybrid FP8/NVFP4 (PR #238) | FP8 (`REXL3_LFM3_FP8_PREFILL=1`, up to `24,421.9 tok/s`) | FP8 (`REXL3_LFM3_FP8_PREFILL=1`, `8,105.0 tok/s` concurrent 32K) |

- **Start LFM3 first.** `bin/up.sh` brings up the worker on `:8898` (`3.6 s` boot, `94.7 GiB` still free),
  waits for `/health` and `/v1/models`, then loads the lead on `:8899` (`7.5 s` boot) only if
  `MemAvailable - MUSE_NEED_MIB > MEM_FLOOR_MIB` (`28,672` MiB needed, `6,144` MiB floor), and checks the
  floor again once both are loaded (`41,170 MiB` free after boot). If any step fails, it stops whatever
  servers it started.
- **Low-memory guard.** `bin/up.sh` starts `bin/guard.sh`, which stops both servers cleanly if free memory
  drops below the floor. It never tripped in testing (minimum observed `40,584 MiB` / `39.6 GiB` free).
- **VL-2B vision.** With `LFM3_VARIANT=vl-2b`, `bin/up.sh` adds `--vision-cache-mib 256
  --image-preparation-workers 4 --max-images-per-request 4` and `hermes/install.sh` sets
  `supports_vision: true` and `agent.image_input_mode: native`.

Overrides (all in [bin/env.sh](bin/env.sh)): `MUSE_VARIANT`, `LFM3_VARIANT`, `MUSE_PORT`, `LFM3_PORT`,
`HOST`, `MUSE_SLOTS`, `MUSE_MAX_MODEL_LEN`, `MUSE_KV_DTYPE`, `MUSE_THINKING`, `MUSE_PREFIX_CACHE`,
`LFM3_SLOTS`, `LFM3_SPEC`, `LFM3_PREFILL_CHUNK`, `LFM3_PREFIX_CACHE`, `LFM3_FP8_PREFILL`,
`LFM3_MAX_MODEL_LEN`, `MUSE_MODEL_DIR`, `MUSE_DRAFT_DIR`, `LFM3_MODEL_DIR`, `LFM3_DRAFT_DIR`,
`LFM3_HF_REPO`, `LFM3_DRAFT_HF_REPO`, `MUSE_NEED_MIB`, `MEM_FLOOR_MIB`, `MUSE_REXL3_REF`, `LFM3_REXL3_REF`,
`MUSE_BIN`, `LFM3_BIN`, `TWOMODEL_HOME`, `LOG_DIR`, `CUDA_HOME`, `REXL3_CUDA_ARCH`, `RUST_TOOLCHAIN`.

## Hermes: Muse Glimmer 1.5 main agent, LFM3 subagents

[hermes/config.yaml](hermes/config.yaml) defines both servers as
[named custom providers](https://hermes-agent.nousresearch.com/docs/integrations/providers) and points
[delegation](https://hermes-agent.nousresearch.com/docs/user-guide/features/delegation) at LFM3:

```yaml
model:     {provider: muse-spark, default: Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw, context_length: 262144}
providers:
  muse-spark: {api: http://127.0.0.1:8899/v1, transport: chat_completions}
  lfm3-spark: {api: http://127.0.0.1:8898/v1, transport: chat_completions}
delegation:
  provider: lfm3-spark
  model: LFM3-1.7B-SAGE-REXL3-8.00bpw
  reasoning_effort: none
  max_concurrent_children: 4        # = LFM3_SLOTS; larger delegate_task batches get a tool error
  oneshot_max_children: 0           # default 2 would cap one-shot runs at two subagents
  worktree_isolation: true
  compression_threshold_tokens: 65536
auxiliary:
  title_generation: {enabled: false}
```

Install it into a dedicated Hermes profile (your main `~/.hermes` is not touched) and run:

```bash
bash bin/up.sh
bash hermes/patch_hermes.sh               # upstream fix NousResearch/hermes-agent#135354 (see below)
bash hermes/install.sh                    # -> ~/.hermes-twomodel-rexl3: config, delegation guidance
HERMES_HOME=~/.hermes-twomodel-rexl3 hermes
```

`hermes/install.sh` substitutes the ports, served model names and `LFM3_SLOTS` from `bin/env.sh`, flips
`supports_vision` / `agent.image_input_mode` for `LFM3_VARIANT=vl-2b`, and adds
[hermes/delegation-guidance.md](hermes/delegation-guidance.md) to the profile's `SOUL.md` (between markers,
so re-running replaces it and your own text is kept).

**Verified routing.** Across the measured fan-out runs, Hermes's session database recorded 4 parent sessions
(all on `Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw` at `:8899`) and 16 subagent sessions (all on
`LFM3-1.7B-SAGE-REXL3-8.00bpw` at `:8898`), with **0 cross-routed** sessions.

## Single-stream vs parallel subagent performance

### Single-stream subagent (`LFM3_SLOTS=1`)

When a single Hermes subagent owns LFM3-1.7B (`MUSE_SLOTS=1 LFM3_SLOTS=1`, both models resident at **32 GiB**
used / **89 GiB** free of 121 GiB), DFlash-2 speculative decoding and FP8 prefill hit full single-stream speed
end-to-end inside a real coding dispatch (`run 20261222T223340Z`):

| Single-stream LFM3-1.7B step (Muse Glimmer 1.5 resident) | Prompt (cached=0) | Output | TTFT | Engine prefill | Single-stream decode | Outcome |
|---|---:|---:|---:|---:|---:|---|
| 4K cold log trace (`TRACE`) | 4,096 tok | 10 tok | 0.17 s | **24,421.9 tok/s** | 342.5 tok/s | Located failing ID |
| Code patch synthesis (`PATCH`) | 591 tok | 713 tok | 0.05 s | 12,771.6 tok/s | **1,062.1 tok/s** (`655/1,431` draft acc) | **18/18** tests (was 12/18) in `22.3 s` |

### Parallel subagent accuracy and fan-out (`LFM3_SLOTS=4`)

Each fan-out has Muse Glimmer 1.5 delegate 4 parallel file-summing tasks to LFM3-1.7B and checks **every
subagent's own final answer** in Hermes's session database against ground truth:

| Run (4 parallel LFM3-1.7B subagents) | Subagents correct | Wall time | Median / max child | Lead reqs | LFM3 reqs | Parent did work |
|---|---:|---:|---:|---:|---:|---|
| Plain fan-out (`tests/hermes_fanout.sh 4`) | **4/4** | 21.3 s | 6.33 s / 8.48 s | 2 | 37 | false |
| Forced `output_schema` (`FANOUT_SCHEMA=1`) | **4/4** | 32.0 s | 13.83 s / 14.33 s | 2 | 49 | false |
| Combined (`tests/run_all.sh hermes`) | **8/8 subagents** | — | — | 4 | 86 | false |

Notes:
- `hermes/patch_hermes.sh` applies [NousResearch/hermes-agent#135354](https://github.com/NousResearch/hermes-agent/pull/135354)
  so schema-retry turns keep the subagent's conversation history.
- LFM3-1.7B is a 1.7B model: in an earlier pre-fix run, 2 of 4 subagents wrote a wrong `awk -F'\t'` command
  on space-separated rows and looped; giving precise tool instructions in `SOUL.md` (`hermes/delegation-guidance.md`)
  and checking results matters.

**Agent-sized prompts** (~6,080 tokens with tool schemas, `tool_choice: none`, 300 tokens out) on LFM3-1.7B
while Muse Glimmer 1.5 keeps decoding continuously:

| Concurrent subagents | Each, tok/s | Combined, tok/s | First token (p50) | Lead meanwhile | Min free memory |
|---:|---:|---:|---:|---:|---:|
| 1 | 140.4 | 105.0 | 0.72 s | 29.2 tok/s | 40,584 MiB |
| 2 | 63.4 | 101.4 | 1.01 s | 26.1 tok/s | 40,592 MiB |
| 4 | 27.6 | 86.9 | 2.38 s | 20.7 tok/s | 40,589 MiB |

Short prompts without tools (`batch_decode.py`, 256 tokens out, lead idle): LFM3-1.7B reaches **316.1 tok/s**
at C=1 (`316.5` engine metrics) and **278.5 tok/s** aggregate at C=4 (`74.1 tok/s` per stream).

## Long prompts side by side

| Run | Prompt | First token | Engine prefill | Decode | Needles |
|---|---:|---:|---:|---:|---:|
| Muse Glimmer 1.5, 60K cold, LFM3 loaded | 59,659 | 34.1 s | 1,751.1 tok/s | 37.9 tok/s | 1/1 |
| LFM3-1.7B, 32K cold, lead loaded | 31,670 | **1.7 s** | **18,727.0 tok/s** | 229.5 tok/s *(metrics)* | 1/1 |
| Both at once: LFM3-1.7B | 31,673 | 3.9 s | **8,105.0 tok/s** | 94.9 tok/s (`98.3` metrics) | 1/1 |
| Both at once: Muse Glimmer 1.5 | 29,888 | 17.6 s | 1,699.4 tok/s | 60.1 tok/s | 1/1 |

Prefill is computed from `rexl3_prefill_tokens_processed_total / rexl3_engine_prefill_slice_seconds_sum`
across each request's window; TTFT is client-side. In the solo 32K LFM3 run, the needle answer took ~8
tokens (`<50 ms`), so engine `/metrics` decode (`229.5 tok/s`) is shown.

## Tests

With both servers up:

```bash
bash tests/run_all.sh                      # tools decode concurrency hermes longctx
bash tests/run_all.sh tools hermes         # a subset
```

| Test | What it checks |
|---|---|
| `tools` | Single tool call, auto zero calls, parallel calls (stream + non-stream), tool-result round trip, on both servers (7 checks each) |
| `decode` | LFM3 decode at C=1 and C=4, lead decode at C=1; client tok/s plus `/metrics` prefill-slice and decode deltas |
| `concurrency` | LFM3 agent-sized requests at C=1,2,4 while Muse Glimmer 1.5 decodes; per-request and aggregate tok/s, TTFT, lead tok/s, minimum MemAvailable |
| `hermes` | Real Hermes one-shot runs: Muse Glimmer 1.5 fans 4 tasks out to LFM3, plain and with a forced `output_schema`; every subagent's own answer and the lead's summary are checked against ground truth, and requests are counted per server |
| `longctx` | Cold ~60K on Muse Glimmer 1.5 with LFM3 loaded, 32K on LFM3 with the lead loaded, then 32K on both at once, with planted needles (generated from the local CPython stdlib) |

Offline checks (no GPU, macOS or Linux): `python3 -m unittest discover -s tests -p "test_*.py" -v` (30 tests).

## How these numbers were measured

One NVIDIA DGX Spark (GB10 `sm_121`, 121.68 GiB unified RAM, Ubuntu 24.04.5 LTS, kernel `7.0.0-1019-nvidia`,
driver `580.178.04`, CUDA `13.0.88`, Rust `1.89.0`), 22 Dec 2026, `rexl3-serve` over localhost HTTP, greedy
decoding (`temperature: 0`), `REXL3_LFM3_FP8_PREFILL=1` on LFM3.

- **Lead binary (`rexl3-serve-muse`):** `REXL3/REXL3` PR #238 (`engine/muse-glimmer-1-5`), commit `2395bf032ade3e61f669b7af009532cd0e3b5c2f`, `fp_2395bf032ade_b0b7db45_cb1311`, `7.5 s` boot.
- **Worker binary (`rexl3-serve-lfm3`):** `REXL3/REXL3` PR #250 (`engine/lfm3-family`), commit `b212188476e69c6c75d4996a48e2bdea8dd23d9b`, `fp_b212188476e6_a5c2f927_cb1311`, `3.6 s` boot.
- **Hermes Agent:** `v0.22.0` (`d97007c`). Raw JSON: [results/measured-2026-12-22.json](results/measured-2026-12-22.json).

**Not yet measured in this suite:** multi-hour soak runs, `LFM3_SLOTS > 4`, and `LFM3_VARIANT=vl-2b` in
`tests/run_all.sh` (`LFM3-VL-2B` + `METAMUSIL-1.5` vision delegation was validated separately on the same
Spark with both models resident).

## Credits

Meta Superintelligence Labs: Muse Glimmer 1.5. LiquidAI: LFM3-1.7B and LFM3-VL-2B. REXL3 engine: its
upstream authors. Nous Research: Hermes Agent. Victor Cruz (`vcruz305`): SAGE REXL3 packs, DFlash-2
conversions, recipes and measurements.

Recipe code: MIT. Models and runtimes keep their own licenses.
