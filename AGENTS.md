# Agent instructions

Orchestration-only recipe: two `rexl3-serve` servers on one DGX Spark (GB10, `sm_121`) — **Muse Glimmer
1.5 30B** as the lead/main agent on `:8899` and **LFM3-1.7B / LFM3-VL-2B** as subagents on `:8898` — plus
a Hermes Agent profile that routes every `delegate_task` subagent to LFM3. Both servers are built from
experimental production PR branches of `REXL3/REXL3`.

## Required repositories and model links

| Artifact | URL | Notes |
|---|---|---|
| Lead engine (Muse Glimmer 1.5) | <https://github.com/REXL3/REXL3> | branch `engine/muse-glimmer-1-5`, [PR #238](https://github.com/REXL3/REXL3/pull/238) (`MUSE_REXL3_REF` overrides) |
| Worker engine (LFM3) | <https://github.com/REXL3/REXL3> | branch `engine/lfm3-family`, [PR #250](https://github.com/REXL3/REXL3/pull/250) (`LFM3_REXL3_REF` overrides) |
| Lead pack, base (`4.38 bpw`, default) | <https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw> | `MUSE_VARIANT=base` |
| Lead pack, `METAMUSIL-1.5` (`4.38 bpw`) | <https://huggingface.co/vcruz305/METAMUSIL-1.5-SAGE-REXL3-4.38bpw> | `MUSE_VARIANT=metamusil` |
| Lead DFlash-2 drafter (`4.00 bpw`, required) | <https://huggingface.co/vcruz305/Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw> | shared by both lead variants |
| Worker pack, 1.7B (`8.00 bpw`, default) | <https://huggingface.co/vcruz305/LFM3-1.7B-SAGE-REXL3-8.00bpw> | `LFM3_VARIANT=1.7b` |
| Worker pack, VL-2B (`8.00 bpw`) | <https://huggingface.co/vcruz305/LFM3-VL-2B-SAGE-REXL3-8.00bpw> | `LFM3_VARIANT=vl-2b` |
| Worker DFlash-2 drafter, 1.7B (`4 bpw`) | <https://huggingface.co/vcruz305/LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir> | bidirectional, required |
| Worker DFlash-2 drafter, VL-2B (`6 bpw`) | <https://huggingface.co/vcruz305/LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir> | bidirectional, required |

SAGE is our own mixed-precision quantization method for EXL3. The method is not published.

## One-command bring-up

On the Spark, with CUDA 13 (`/usr/local/cuda-13.0`) and Rust 1.89 (`RUST_TOOLCHAIN=1.89.0`):

```bash
bash bin/setup.sh        # clones REXL3/REXL3 once, builds both PR branches as sm_121, installs
                         #   $TWOMODEL_HOME/bin/rexl3-serve-muse and rexl3-serve-lfm3 (drops target dirs)
bash bin/download.sh     # fetches Muse Glimmer 1.5 + LFM3 + both DFlash-2 drafters from HF (resumable)
bash bin/up.sh           # LFM3 :8898 first, then Muse Glimmer 1.5 :8899, then bin/guard.sh
bash bin/status.sh
bash bin/down.sh
```

`bin/setup.sh` re-runs any time to pick up new branch heads and never touches running servers.
`MUSE_BIN=` / `LFM3_BIN=` point at binaries you already built (that build is skipped);
`SKIP_BUILD=1` only verifies the installed ones; `CLEAN_BUILD_TARGET=0` keeps the target dirs.

## Definition of done

1. `bin/setup.sh` exits `0`; both binaries' `--version` report `cuda_arch sm_121`, a non-`none` `nvcc`
   and `kernel_hash` (CPU stubs are rejected), and the commit each was built from.
2. `bin/up.sh` exits `0` and prints `both servers ready`; `/health` and `/v1/models` return `200` on
   both `:8898` and `:8899` (`bin/status.sh`).
3. `python3 -m unittest discover -s tests -p "test_*.py" -v` passes offline (no GPU, macOS or Linux).
4. Live suites pass against the running pair: `bash tests/run_all.sh`
   (`tools decode concurrency hermes longctx`).
5. Every number in `README.md` comes from `results/measured-<date>.json` produced by a real run.

## Traps

- **Do NOT build REXL3 from `main`.** `muse_glimmer` lives on `engine/muse-glimmer-1-5` (PR #238) and
  `lfm3` on `engine/lfm3-family` (PR #250); `bin/setup.sh` fetches the branch heads fresh and builds each
  in its own worktree off one clone. Record measured commits in `results/`, never as defaults.
- **Keep `REXL3_CUDA_ARCH=sm_121`.** Building with `REXL3_NO_CUDA=1` produces a CPU stub that the
  `--version` check rejects (`nvcc none` / `kernel_hash none`).
- **Keep `--allow-unvalidated-pack` while building from the PR branches.** Neither branch has a sealed
  runtime tree under `runtimes/` yet; `bin/up.sh` passes it automatically.
- **Start order is LFM3 then Muse Glimmer 1.5.** After LFM3 is up, `bin/up.sh` loads the lead only if
  `MemAvailable - MUSE_NEED_MIB > MEM_FLOOR_MIB` (`28672` MiB needed, `6144` MiB floor), and checks the
  floor again once both are loaded. `bin/guard.sh` stops both servers if free memory drops below it.
- **LFM3 FP8 prefill is opt-in and on here** (`REXL3_LFM3_FP8_PREFILL=1`, set by `bin/up.sh` from
  `LFM3_FP8_PREFILL`). `LFM3_FP8_PREFILL=0` selects the exact FP16 prefill arm.
- **VL-2B adds vision flags automatically:** `--vision-cache-mib 256 --image-preparation-workers 4
  --max-images-per-request 4`; `hermes/install.sh` then sets `supports_vision: true` and
  `agent.image_input_mode: native`.
- **Keep `delegation.max_concurrent_children` equal to `LFM3_SLOTS` (default 4).** `hermes/install.sh`
  syncs it, plus both ports and served model names, from `bin/env.sh`.
- **Never use `pkill` / `fuser -k`.** `bin/down.sh` only signals PIDs recorded by `bin/up.sh` whose
  process start time still matches (`/proc/<pid>/stat` field 22 on Linux, `ps -o lstart=` on macOS).
- **No API key on localhost.** `rexl3-serve` binds `127.0.0.1` keyless; never print, log or commit
  `HF_TOKEN`.
- **Never invent results.** README numbers come from `results/measured-*.json`.

## Tests

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v   # offline, no GPU (macOS or Linux)
bash tests/run_all.sh                                     # live, both servers up
bash tests/run_all.sh tools hermes                        # a subset
```
