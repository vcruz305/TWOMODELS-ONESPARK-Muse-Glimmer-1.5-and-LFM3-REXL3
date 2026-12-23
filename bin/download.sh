#!/usr/bin/env bash
# Fetch the model packs for the lead and the worker (skip either side with SKIP_MUSE=1 / SKIP_LFM3=1).
# Existing complete downloads (a config.json in the directory) are reused; FORCE_DOWNLOAD=1 re-fetches.
# Downloads go through the Hugging Face CLI (`hf` or `huggingface-cli`, whichever is on PATH) and resume.
#
#   Muse Glimmer 1.5: MUSE_VARIANT=base|metamusil, always with the DFlash-2 4.00 bpw drafter.
#   LFM3:            LFM3_VARIANT=1.7b|vl-2b, always with its bidirectional DFlash-2 drafter
#                    (all four packs are published on Hugging Face under vcruz305/, or point
#                    LFM3_MODEL_DIR / LFM3_DRAFT_DIR at packs you already have).
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/env.sh"

HF_CLI="${HF_CLI:-}"
resolve_hf() {
  if [[ -z "$HF_CLI" ]]; then
    local c
    for c in hf huggingface-cli; do
      if command -v "$c" >/dev/null 2>&1; then HF_CLI="$(command -v "$c")"; break; fi
    done
  fi
  [[ -n "$HF_CLI" ]] || die "Hugging Face CLI not found; install it (pip install -U 'huggingface_hub[cli]') and put 'hf' on PATH, or set HF_CLI"
}

hf_download() { # <repo-id> <local-dir>
  resolve_hf
  say "downloading $1 -> $2"
  "$HF_CLI" download "$1" --local-dir "$2" || die "download failed: $1 (partial files are kept; re-run to resume)"
}

# --- lead: Muse Glimmer 1.5 30B + DFlash-2 drafter --------------------------------------------
if [[ "${SKIP_MUSE:-0}" != 1 ]]; then
  if [[ -f "$MUSE_MODEL_DIR/config.json" && "${FORCE_DOWNLOAD:-0}" != 1 ]]; then
    say "Muse Glimmer 1.5 ($MUSE_VARIANT) already at $MUSE_MODEL_DIR; skipping (FORCE_DOWNLOAD=1 re-downloads)"
  else
    say "Muse Glimmer 1.5 ($MUSE_VARIANT): $MUSE_PACK_REPO"
    hf_download "$MUSE_PACK_REPO" "$MUSE_MODEL_DIR"
  fi
  if [[ -f "$MUSE_DRAFT_DIR/config.json" && "${FORCE_DOWNLOAD:-0}" != 1 ]]; then
    say "Muse Glimmer 1.5 DFlash-2 drafter already at $MUSE_DRAFT_DIR; skipping (FORCE_DOWNLOAD=1 re-downloads)"
  else
    say "Muse Glimmer 1.5 DFlash-2 drafter: $MUSE_DRAFT_REPO"
    hf_download "$MUSE_DRAFT_REPO" "$MUSE_DRAFT_DIR"
  fi
else
  say "SKIP_MUSE=1: not downloading the Muse Glimmer 1.5 packs"
fi

# --- worker: LFM3 + bidirectional DFlash-2 drafter ---------------------------------------------
if [[ "${SKIP_LFM3:-0}" != 1 ]]; then
  if [[ -f "$LFM3_MODEL_DIR/config.json" && "${FORCE_DOWNLOAD:-0}" != 1 ]]; then
    say "LFM3 ($LFM3_VARIANT) already at $LFM3_MODEL_DIR; skipping (FORCE_DOWNLOAD=1 re-downloads)"
  else
    say "LFM3 ($LFM3_VARIANT): $LFM3_HF_REPO"
    hf_download "$LFM3_HF_REPO" "$LFM3_MODEL_DIR"
  fi
  if [[ -f "$LFM3_DRAFT_DIR/config.json" && "${FORCE_DOWNLOAD:-0}" != 1 ]]; then
    say "LFM3 ($LFM3_VARIANT) DFlash-2 drafter already at $LFM3_DRAFT_DIR; skipping (FORCE_DOWNLOAD=1 re-downloads)"
  else
    say "LFM3 ($LFM3_VARIANT) DFlash-2 drafter: $LFM3_DRAFT_HF_REPO"
    hf_download "$LFM3_DRAFT_HF_REPO" "$LFM3_DRAFT_DIR"
  fi
  [[ -f "$LFM3_MODEL_DIR/config.json" && -f "$LFM3_DRAFT_DIR/config.json" ]] \
    || die "a download finished but config.json is missing; check Hugging Face auth / access for $LFM3_HF_REPO"
else
  say "SKIP_LFM3=1: not downloading the LFM3 packs"
fi
say "downloads complete"
