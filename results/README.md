# Results

Measured runs live here as `measured-<YYYY-MM-DD>.json`. The first run on one DGX Spark is expected at
`results/measured-2026-12-22.json`; when it lands, replace every `PENDING_LIVE_RUN` cell in `README.md`
with the values it records and keep the JSON as the source of truth.

Record in each file:

- the two `rexl3-serve` commits actually measured (from `--version`: `commit`, `cuda_kernel_hash`),
  the pack names/revisions and the Hermes Agent version;
- the host (`one NVIDIA DGX Spark, GB10, sm_121`) and the server flags (`--slots`, `--max-model-len`,
  `--kv-dtype`, `--spec`, `--prefill-chunk`, `REXL3_LFM3_FP8_PREFILL`);
- per-suite raw rows from `$LOG_DIR/results-<timestamp>/` (`tools.txt`, `decode-*.jsonl`,
  `concurrency.json`, `hermes*.jsonl`, `longctx.json`).

`tests/test_offline.py` reads the newest `measured-*.json`: while none exists the README must keep
`PENDING_LIVE_RUN` placeholders; once one exists the README must not contain placeholders and must
contain every string listed in the file's `readme_strings`.
