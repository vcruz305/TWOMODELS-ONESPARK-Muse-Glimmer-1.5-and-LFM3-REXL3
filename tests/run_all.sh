#!/usr/bin/env bash
# Full side-by-side suite against running servers (bin/up.sh). Results land in $LOG_DIR/results-<time>/.
#   bash tests/run_all.sh            # all
#   bash tests/run_all.sh tools hermes
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/bin/env.sh"
export HOST MUSE_PORT LFM3_PORT MUSE_SERVED_MODEL LFM3_SERVED_MODEL MUSE_MODEL_DIR LFM3_MODEL_DIR
export TWOMODEL_LOG_DIR="$LOG_DIR"
# Preflight: refuse to run against servers that are not up (/health AND /v1/models on both ports), so a
# failed bin/up.sh can't turn into a page of misleading test failures.
lh=$(http_code "http://$HOST:$LFM3_PORT/health")
lm=$(http_code "http://$HOST:$LFM3_PORT/v1/models")
mh=$(http_code "http://$HOST:$MUSE_PORT/health")
mm=$(http_code "http://$HOST:$MUSE_PORT/v1/models")
[[ "$lh" == 200 && "$lm" == 200 && "$mh" == 200 && "$mm" == 200 ]] \
  || die "servers not ready (lfm3 health=$lh models=$lm, muse health=$mh models=$mm); run bin/up.sh first"
rc=0
O="$LOG_DIR/results-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$O"; export OUT_DIR="$O"
want="${*:-tools decode concurrency hermes longctx}"
for t in $want; do
  say "test: $t"
  case $t in
    tools)       python3 "$ROOT/tests/tools_conformance.py" muse lfm3 | tee "$O/tools.txt" || rc=1 ;;
    decode)      python3 "$ROOT/tests/batch_decode.py" "$LFM3_PORT" 1,4 lfm3 | tee "$O/decode-lfm3.jsonl" || rc=1
                 python3 "$ROOT/tests/batch_decode.py" "$MUSE_PORT" 1 muse | tee "$O/decode-muse.jsonl" || rc=1 ;;
    concurrency) python3 "$ROOT/tests/conc_sweep.py" "$O/concurrency.json" 1,2,4 | tee "$O/concurrency.jsonl" || rc=1 ;;
    hermes)      bash "$ROOT/tests/hermes_fanout.sh" 4 | tee "$O/hermes.jsonl" || rc=1
                 FANOUT_SCHEMA=1 bash "$ROOT/tests/hermes_fanout.sh" 4 | tee "$O/hermes-schema.jsonl" || rc=1 ;;
    longctx)     python3 "$ROOT/tests/longctx_side.py" "$O/longctx.json" | tee "$O/longctx.jsonl" || rc=1 ;;
    *) die "unknown test $t" ;;
  esac
done
say "results: $O"
[[ $rc == 0 ]] && say "ALL PASSED" || say "SOME TESTS FAILED (see above)"
exit $rc
