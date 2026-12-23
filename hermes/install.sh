#!/usr/bin/env bash
# Install the two-model config into a Hermes profile (default: a dedicated HERMES_HOME so your main
# ~/.hermes is untouched). Safe to re-run: an existing config.yaml is backed up and replaced, and the
# delegation guidance is kept between markers in SOUL.md (your own text outside the markers is kept).
#   bash hermes/install.sh                         # -> ~/.hermes-twomodel-rexl3
#   HERMES_HOME=~/.hermes bash hermes/install.sh   # into your main profile (backs up config.yaml first)
#
# Ports, served model names and delegation.max_concurrent_children follow bin/env.sh (MUSE_PORT,
# LFM3_PORT, MUSE_SERVED_MODEL, LFM3_SERVED_MODEL, LFM3_SLOTS). With LFM3_VARIANT=vl-2b the LFM3
# provider gets supports_vision: true and agent.image_input_mode: native.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/bin/env.sh"
H="${HERMES_HOME:-$HOME/.hermes-twomodel-rexl3}"
mkdir -p "$H"
if [[ -f "$H/config.yaml" ]]; then cp "$H/config.yaml" "$H/config.yaml.bak-$(date +%Y%m%d%H%M%S)"; fi

sed_args=(
  -e "s|127.0.0.1:8899|127.0.0.1:$MUSE_PORT|g"
  -e "s|127.0.0.1:8898|127.0.0.1:$LFM3_PORT|g"
  -e "s|max_concurrent_children: 4|max_concurrent_children: $LFM3_SLOTS|g"
  -e "s|Muse-Glimmer-1.5-30B-SAGE-REXL3-4.38bpw|$MUSE_SERVED_MODEL|g"
  -e "s|LFM3-1.7B-SAGE-REXL3-8.00bpw|$LFM3_SERVED_MODEL|g"
)
if [[ "$LFM3_VARIANT" == "vl-2b" ]]; then
  sed_args+=(-e "s|supports_vision: false|supports_vision: true|g")
  sed_args+=(-e "s|image_input_mode: text|image_input_mode: native|g")
fi
sed "${sed_args[@]}" "$ROOT/hermes/config.yaml" > "$H/config.yaml"

# Delegation guidance for the main agent, kept between markers in the profile's SOUL.md so re-running this
# script replaces it instead of appending a second copy. Your own SOUL.md text outside the markers is kept.
begin="<!-- twomodels-onespark:delegation:begin -->"; end="<!-- twomodels-onespark:delegation:end -->"
soul="$H/SOUL.md"; touch "$soul"
python3 - "$soul" "$ROOT/hermes/delegation-guidance.md" "$begin" "$end" <<'PY'
import re, sys
soul, guide, b, e = sys.argv[1:5]
text = open(soul, encoding="utf-8").read()
text = re.sub(re.escape(b) + r".*?" + re.escape(e) + r"\n?", "", text, flags=re.S).rstrip()
block = f"{b}\n{open(guide, encoding='utf-8').read().strip()}\n{e}\n"
open(soul, "w", encoding="utf-8").write((text + "\n\n" if text else "") + block)
PY

say "Hermes profile ready at $H"
echo "  main model : muse-spark  http://127.0.0.1:$MUSE_PORT/v1  $MUSE_SERVED_MODEL   (262144 ctx)"
echo "  subagents  : lfm3-spark  http://127.0.0.1:$LFM3_PORT/v1  $LFM3_SERVED_MODEL  (children=$LFM3_SLOTS, variant=$LFM3_VARIANT)"
echo "Run:  HERMES_HOME=$H hermes"
