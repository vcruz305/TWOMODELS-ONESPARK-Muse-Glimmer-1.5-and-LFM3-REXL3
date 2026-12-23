#!/usr/bin/env bash
# Shared settings for running Muse Glimmer 1.5 30B (lead agent) and LFM3-1.7B / LFM3-VL-2B (subagents)
# side by side on one DGX Spark (GB10, sm_121) through rexl3-serve. Everything here can be overridden
# from the environment. The two binaries are built from experimental production PR branches of
# REXL3/REXL3 (PR #238 for Muse Glimmer 1.5, PR #250 for LFM3) and track the latest branch heads;
# nothing is pinned. Set MUSE_REXL3_REF / LFM3_REXL3_REF to a commit to test a specific head.

say() { printf '==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# --- paths -------------------------------------------------------------------------------------
TWOMODEL_HOME="${TWOMODEL_HOME:-$HOME/twomodel-onespark-rexl3}"
LOG_DIR="${LOG_DIR:-$TWOMODEL_HOME/logs}"
REXL3_SRC="${REXL3_SRC:-$TWOMODEL_HOME/src/REXL3}"          # one shared clone, two git worktrees
MUSE_SRC="${MUSE_SRC:-$TWOMODEL_HOME/src/rexl3-muse}"
LFM3_SRC="${LFM3_SRC:-$TWOMODEL_HOME/src/rexl3-lfm3}"
# MUSE_BIN / LFM3_BIN can point at binaries an operator already built; bin/setup.sh then skips that build.
MUSE_BIN_EXPLICIT="${MUSE_BIN:-}"
LFM3_BIN_EXPLICIT="${LFM3_BIN:-}"
MUSE_BIN="${MUSE_BIN:-$TWOMODEL_HOME/bin/rexl3-serve-muse}"
LFM3_BIN="${LFM3_BIN:-$TWOMODEL_HOME/bin/rexl3-serve-lfm3}"
MODELS_DIR="${MODELS_DIR:-$HOME/models}"

# --- REXL3 runtime -----------------------------------------------------------------------------
REXL3_REPO="${REXL3_REPO:-https://github.com/REXL3/REXL3.git}"
MUSE_REXL3_BRANCH="${MUSE_REXL3_BRANCH:-engine/muse-glimmer-1-5}"   # PR #238
LFM3_REXL3_BRANCH="${LFM3_REXL3_BRANCH:-engine/lfm3-family}"        # PR #250
MUSE_REXL3_REF="${MUSE_REXL3_REF:-}"        # optional commit/branch override; empty = branch head
LFM3_REXL3_REF="${LFM3_REXL3_REF:-}"
REXL3_CUDA_ARCH="${REXL3_CUDA_ARCH:-sm_121}"
RUST_TOOLCHAIN="${RUST_TOOLCHAIN:-1.89.0}"
CUDA_TAG="${CUDA_TAG:-13.0}"
CUDA_HOME="${CUDA_HOME:-/usr/local/cuda-13.0}"
# Drop per-worktree cargo target dirs once the two binaries are installed (frees ~2 x 12 GB).
CLEAN_BUILD_TARGET="${CLEAN_BUILD_TARGET:-1}"
# SKIP_BUILD=1: build nothing, only verify the installed binaries (bin/setup.sh).
SKIP_BUILD="${SKIP_BUILD:-0}"

# --- lead pack: Muse Glimmer 1.5 30B (SAGE REXL3 4.38 bpw) + DFlash-2 drafter -------------------
MUSE_VARIANT="${MUSE_VARIANT:-base}"        # base | metamusil
case "$MUSE_VARIANT" in
  base)      MUSE_PACK_REPO="vcruz305/Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw"
             MUSE_PACK_NAME="Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw" ;;
  metamusil) MUSE_PACK_REPO="vcruz305/METAMUSIL-1.5-SAGE-REXL3-4.38bpw"
             MUSE_PACK_NAME="METAMUSIL-1.5-SAGE-REXL3-4.38bpw" ;;
  *) die "bad MUSE_VARIANT=$MUSE_VARIANT (base or metamusil)" ;;
esac
MUSE_DRAFT_REPO="${MUSE_DRAFT_REPO:-vcruz305/Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw}"
MUSE_DRAFT_NAME="${MUSE_DRAFT_NAME:-Muse-Glimmer-1.5-30B-DFlash2-SAGE-REXL3-4.00bpw}"
MUSE_MODEL_DIR="${MUSE_MODEL_DIR:-$MODELS_DIR/$MUSE_PACK_NAME}"
MUSE_DRAFT_DIR="${MUSE_DRAFT_DIR:-$MODELS_DIR/$MUSE_DRAFT_NAME}"

# --- worker pack: LFM3 (SAGE REXL3 8.00 bpw) + bidirectional DFlash-2 drafter --------------------
LFM3_VARIANT="${LFM3_VARIANT:-1.7b}"        # 1.7b | vl-2b
case "$LFM3_VARIANT" in
  1.7b)  LFM3_PACK_REPO="vcruz305/LFM3-1.7B-SAGE-REXL3-8.00bpw"
         LFM3_PACK_NAME="LFM3-1.7B-SAGE-REXL3-8.00bpw"
         LFM3_DRAFT_REPO="vcruz305/LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir"
         LFM3_DRAFT_NAME="LFM3-1.7B-DFlash2-EXL3-4bpw-h3-bidir" ;;
  vl-2b) LFM3_PACK_REPO="vcruz305/LFM3-VL-2B-SAGE-REXL3-8.00bpw"
         LFM3_PACK_NAME="LFM3-VL-2B-SAGE-REXL3-8.00bpw"
         LFM3_DRAFT_REPO="vcruz305/LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir"
         LFM3_DRAFT_NAME="LFM3-VL-2B-DFlash2-EXL3-6bpw-h4-bidir" ;;
  *) die "bad LFM3_VARIANT=$LFM3_VARIANT (1.7b or vl-2b)" ;;
esac
LFM3_HF_REPO="${LFM3_HF_REPO:-$LFM3_PACK_REPO}"
LFM3_DRAFT_HF_REPO="${LFM3_DRAFT_HF_REPO:-$LFM3_DRAFT_REPO}"
LFM3_MODEL_DIR="${LFM3_MODEL_DIR:-$MODELS_DIR/$LFM3_PACK_NAME}"
LFM3_DRAFT_DIR="${LFM3_DRAFT_DIR:-$MODELS_DIR/$LFM3_DRAFT_NAME}"

# Names the servers advertise in /v1/models and accept in the request "model" field.
MUSE_SERVED_MODEL="${MUSE_SERVED_MODEL:-$MUSE_PACK_NAME}"
LFM3_SERVED_MODEL="${LFM3_SERVED_MODEL:-$LFM3_PACK_NAME}"

# --- ports -------------------------------------------------------------------------------------
HOST="${HOST:-127.0.0.1}"
MUSE_PORT="${MUSE_PORT:-8899}"              # lead (main agent)
LFM3_PORT="${LFM3_PORT:-8898}"              # worker (subagents)

# --- serving settings --------------------------------------------------------------------------
# Lead (Muse Glimmer 1.5): 262,144-token context, Q4 KV, template-default thinking, DFlash-2 draft.
MUSE_SLOTS="${MUSE_SLOTS:-4}"
MUSE_MAX_MODEL_LEN="${MUSE_MAX_MODEL_LEN:-262144}"
MUSE_KV_DTYPE="${MUSE_KV_DTYPE:-q4}"
MUSE_THINKING="${MUSE_THINKING:-template}"      # --default-thinking off|template
MUSE_PREFIX_CACHE="${MUSE_PREFIX_CACHE:-on}"    # on|off|pool
MUSE_REQUEST_TIMEOUT="${MUSE_REQUEST_TIMEOUT:-3600}"
MUSE_QUEUE_TIMEOUT="${MUSE_QUEUE_TIMEOUT:-3600}"

# Worker (LFM3): 4 slots, DFlash-2 auto spec decode, 4096-token prefill chunks, prefix cache on.
LFM3_SLOTS="${LFM3_SLOTS:-4}"
LFM3_SPEC="${LFM3_SPEC:-auto}"                  # auto|none|mtp|dflash2
LFM3_PREFILL_CHUNK="${LFM3_PREFILL_CHUNK:-4096}"
LFM3_PREFIX_CACHE="${LFM3_PREFIX_CACHE:-on}"
LFM3_REQUEST_TIMEOUT="${LFM3_REQUEST_TIMEOUT:-3600}"
LFM3_QUEUE_TIMEOUT="${LFM3_QUEUE_TIMEOUT:-3600}"
LFM3_MAX_MODEL_LEN="${LFM3_MAX_MODEL_LEN:-}"    # optional; empty = the pack's configured window
# 1 = fast FP8 prefill (default), 0 = exact FP16 prefill (bit-identical reference arm).
LFM3_FP8_PREFILL="${LFM3_FP8_PREFILL:-1}"
# Vision flags, added automatically when LFM3_VARIANT=vl-2b.
LFM3_VISION_CACHE_MIB="${LFM3_VISION_CACHE_MIB:-256}"
LFM3_IMAGE_WORKERS="${LFM3_IMAGE_WORKERS:-4}"
LFM3_MAX_IMAGES="${LFM3_MAX_IMAGES:-4}"

# --- memory ------------------------------------------------------------------------------------
# Refuse to load the lead if less than this much memory would remain (MiB), and stop both servers
# below the floor at runtime.
MUSE_NEED_MIB="${MUSE_NEED_MIB:-28672}"
MEM_FLOOR_MIB="${MEM_FLOOR_MIB:-6144}"

# --- helpers -----------------------------------------------------------------------------------
# `setsid` exists on Linux; macOS does not ship it, and the offline lifecycle tests run bin/up.sh there.
if ! command -v setsid >/dev/null 2>&1; then
  setsid() { "$@"; }
fi

# HTTP status of a URL, "000" if nothing is listening yet. Never fails, so it is safe under "set -e".
http_code() { local url="$1" hdr="${2:-}" c
  if [[ -n "$hdr" ]]; then c=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "$hdr" "$url" 2>/dev/null || true)
  else c=$(curl -s -m 5 -o /dev/null -w '%{http_code}' "$url" 2>/dev/null || true); fi
  echo "${c:-000}"; }

# Start-time token for a PID: field 22 of /proc/<pid>/stat on Linux, `ps -o lstart=` on macOS.
# PID records are "<pid> <start-time>", so a stale record whose PID was reused by an unrelated
# process is never signalled.
proc_start() { local pid="$1" s=""
  if [[ -r "/proc/$pid/stat" ]]; then
    s=$(awk '{print $22}' "/proc/$pid/stat" 2>/dev/null || true)
  else
    s=$(ps -o lstart= -p "$pid" 2>/dev/null | tr -d ' ' || true)
  fi
  printf '%s\n' "$s"; }
record_pid() { echo "$2 $(proc_start "$2")" > "$LOG_DIR/$1.pid"; }
# Prints the recorded PID only if that exact process (same start time) is still alive.
live_pid() { local f="$LOG_DIR/$1.pid" p s; [[ -f "$f" ]] || return 0; read -r p s < "$f" || true
  [[ -n "${p:-}" && -n "${s:-}" && "$(proc_start "$p")" == "$s" ]] && echo "$p" || true; }

# MemAvailable in MiB. Linux reads /proc/meminfo; macOS (offline tests only) sums free+inactive+
# speculative pages from vm_stat.
mem_avail_mib() {
  if [[ -r /proc/meminfo ]]; then
    awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo
  else
    local pages m
    pages=$(sysctl -n hw.pagesize 2>/dev/null || echo 4096)
    m=$(vm_stat 2>/dev/null | awk -v ps="$pages" '
      /Pages free:/ {gsub(/\./,"",$3); f=$3}
      /Pages inactive:/ {gsub(/\./,"",$3); i=$3}
      /Pages speculative:/ {gsub(/\./,"",$3); s=$3}
      END { printf "%d\n", ((f+0)+(i+0)+(s+0))*ps/1048576 }' || true)
    echo "${m:-0}"
  fi
}
