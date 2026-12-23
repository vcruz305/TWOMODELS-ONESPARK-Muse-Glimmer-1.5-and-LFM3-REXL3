#!/usr/bin/env bash
# One snapshot of both servers: HTTP status, MemAvailable, GPU compute apps, and each binary's
# --version fingerprint plus the commit line from its log.
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/env.sh"
lh=$(http_code "http://$HOST:$LFM3_PORT/health")
lm=$(http_code "http://$HOST:$LFM3_PORT/v1/models")
mh=$(http_code "http://$HOST:$MUSE_PORT/health")
mm=$(http_code "http://$HOST:$MUSE_PORT/v1/models")
printf 'lfm3    :%s  health=%s models=%s\n' "$LFM3_PORT" "$lh" "$lm"
printf 'muse    :%s  health=%s models=%s\n' "$MUSE_PORT" "$mh" "$mm"
echo "MemAvailable $(mem_avail_mib) MiB  (guard floor $MEM_FLOOR_MIB)"
nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader 2>/dev/null || true
for n in lfm3 muse; do
  if [[ "$n" == muse ]]; then bin="$MUSE_BIN"; else bin="$LFM3_BIN"; fi
  ver=""
  if [[ -x "$bin" ]]; then
    ver=$(CUDA_VISIBLE_DEVICES=-1 "$bin" --version 2>/dev/null | awk '$1=="version"||$1=="commit"||$1=="cuda_arch"||$1=="kernel_hash"{printf "%s=%s ", $1, $2}')
  fi
  echo "$n binary: ${ver:-n/a}"
  echo "$n log: $(grep -a -m1 -E 'commit=|kernel_hash=' "$LOG_DIR/$n.log" 2>/dev/null | cut -c1-240 || true)"
done
