#!/usr/bin/env bash
# Start both rexl3-serve servers side by side on one DGX Spark: LFM3 (worker/subagents) first on
# :$LFM3_PORT, then Muse Glimmer 1.5 (lead/main agent) on :$MUSE_PORT. Prints memory headroom.
# Any failure stops whatever this invocation started (no orphan server is left holding unified memory).
set -euo pipefail
BIN="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$BIN/env.sh"
mkdir -p "$LOG_DIR"
export PATH="$CUDA_HOME/bin:$PATH" CUDA_HOME
UP_WAIT_TRIES="${UP_WAIT_TRIES:-450}"
UP_WAIT_SLEEP="${UP_WAIT_SLEEP:-2}"

port_busy() { (exec 3<>"/dev/tcp/$HOST/$1") 2>/dev/null; }
for p in "$LFM3_PORT" "$MUSE_PORT"; do
  if port_busy "$p"; then die "port $p on $HOST is already in use; run bin/down.sh or pick another port"; fi
done
[[ -x "$LFM3_BIN" ]] || die "missing $LFM3_BIN; run bin/setup.sh (or set LFM3_BIN)"
[[ -x "$MUSE_BIN" ]] || die "missing $MUSE_BIN; run bin/setup.sh (or set MUSE_BIN)"
[[ -f "$LFM3_MODEL_DIR/config.json" ]] || die "missing LFM3 pack at $LFM3_MODEL_DIR; run bin/download.sh or set LFM3_MODEL_DIR"
[[ -f "$LFM3_DRAFT_DIR/config.json" ]] || die "missing LFM3 drafter at $LFM3_DRAFT_DIR; set LFM3_DRAFT_DIR"
[[ -f "$MUSE_MODEL_DIR/config.json" ]] || die "missing Muse Glimmer 1.5 pack at $MUSE_MODEL_DIR; run bin/download.sh or set MUSE_MODEL_DIR"
[[ -f "$MUSE_DRAFT_DIR/config.json" ]] || die "missing Muse Glimmer 1.5 drafter at $MUSE_DRAFT_DIR; run bin/download.sh or set MUSE_DRAFT_DIR"

wait_up() { # name base-url: waits for /health == 200 AND /v1/models == 200 while the PID stays alive
  local name="$1" base="$2"
  for _ in $(seq 1 "$UP_WAIT_TRIES"); do
    [[ -n "$(live_pid "$name")" ]] || { tail -40 "$LOG_DIR/$name.log" >&2 || true; die "$name server exited during startup"; }
    if [[ "$(http_code "$base/health")" == 200 && "$(http_code "$base/v1/models")" == 200 ]]; then return 0; fi
    sleep "$UP_WAIT_SLEEP"
  done
  tail -40 "$LOG_DIR/$name.log" >&2 || true
  die "$name did not become ready at $base"
}

# --- worker command: LFM3 ----------------------------------------------------------------------
LFM3_CMD=(
  "$LFM3_BIN"
  --model "$LFM3_MODEL_DIR"
  --draft "$LFM3_DRAFT_DIR"
  --host "$HOST"
  --port "$LFM3_PORT"
  --slots "$LFM3_SLOTS"
  --spec "$LFM3_SPEC"
  --prefill-chunk "$LFM3_PREFILL_CHUNK"
  --prefix-cache "$LFM3_PREFIX_CACHE"
  --request-timeout "$LFM3_REQUEST_TIMEOUT"
  --queue-timeout "$LFM3_QUEUE_TIMEOUT"
  --allow-unvalidated-pack
  --served-model-name "$LFM3_SERVED_MODEL"
)
if [[ -n "$LFM3_MAX_MODEL_LEN" ]]; then LFM3_CMD+=(--max-model-len "$LFM3_MAX_MODEL_LEN"); fi
if [[ "$LFM3_VARIANT" == "vl-2b" ]]; then
  LFM3_CMD+=(--vision-cache-mib "$LFM3_VISION_CACHE_MIB"
             --image-preparation-workers "$LFM3_IMAGE_WORKERS"
             --max-images-per-request "$LFM3_MAX_IMAGES")
fi

# --- lead command: Muse Glimmer 1.5 -------------------------------------------------------------
MUSE_CMD=(
  "$MUSE_BIN"
  --model "$MUSE_MODEL_DIR"
  --draft "$MUSE_DRAFT_DIR"
  --host "$HOST"
  --port "$MUSE_PORT"
  --slots "$MUSE_SLOTS"
  --max-model-len "$MUSE_MAX_MODEL_LEN"
  --kv-dtype "$MUSE_KV_DTYPE"
  --default-thinking "$MUSE_THINKING"
  --prefix-cache "$MUSE_PREFIX_CACHE"
  --request-timeout "$MUSE_REQUEST_TIMEOUT"
  --queue-timeout "$MUSE_QUEUE_TIMEOUT"
  --allow-unvalidated-pack
  --served-model-name "$MUSE_SERVED_MODEL"
)

# Any failure from here on stops whatever this invocation started, so no server is left running unsupervised.
started=0
cleanup() { local rc=$?; if (( rc != 0 && started )); then say "startup failed (exit $rc); stopping servers started by this run"; bash "$BIN/down.sh" >&2 || true; fi; }
trap cleanup EXIT
started=1

say "starting LFM3 ($LFM3_VARIANT: $LFM3_SERVED_MODEL) on :$LFM3_PORT  slots=$LFM3_SLOTS spec=$LFM3_SPEC prefill_chunk=$LFM3_PREFILL_CHUNK fp8_prefill=$LFM3_FP8_PREFILL"
# Start each server detached and in the background of THIS shell (a "( ... & )" subshell would block
# until the server exits).
REXL3_LFM3_FP8_PREFILL="$LFM3_FP8_PREFILL" \
  setsid nohup "${LFM3_CMD[@]}" > "$LOG_DIR/lfm3.log" 2>&1 < /dev/null &
record_pid lfm3 $!
wait_up lfm3 "http://$HOST:$LFM3_PORT"
ma="$(mem_avail_mib)"
say "LFM3 ready; MemAvailable $ma MiB"
# Muse Glimmer 1.5 needs ~28 GB more; refuse to load it if that would cross the floor.
(( ma - MUSE_NEED_MIB > MEM_FLOOR_MIB )) || die "only $ma MiB free after LFM3; Muse Glimmer 1.5 needs ~$MUSE_NEED_MIB MiB plus the $MEM_FLOOR_MIB MiB floor"

say "starting Muse Glimmer 1.5 ($MUSE_VARIANT: $MUSE_SERVED_MODEL) on :$MUSE_PORT  slots=$MUSE_SLOTS ctx=$MUSE_MAX_MODEL_LEN kv=$MUSE_KV_DTYPE thinking=$MUSE_THINKING"
setsid nohup "${MUSE_CMD[@]}" > "$LOG_DIR/muse.log" 2>&1 < /dev/null &
record_pid muse $!
wait_up muse "http://$HOST:$MUSE_PORT"
ma="$(mem_avail_mib)"
say "both servers ready; MemAvailable $ma MiB (floor $MEM_FLOOR_MIB)"
(( ma > MEM_FLOOR_MIB )) || die "memory below floor after load"

setsid nohup bash "$BIN/guard.sh" > "$LOG_DIR/guard.log" 2>&1 < /dev/null &
record_pid guard $!
cat >&2 <<EOF
Muse Glimmer 1.5 (lead):      http://$HOST:$MUSE_PORT/v1   model $MUSE_SERVED_MODEL   (no key on localhost)
LFM3 ($LFM3_VARIANT, subagents): http://$HOST:$LFM3_PORT/v1   model $LFM3_SERVED_MODEL
EOF
