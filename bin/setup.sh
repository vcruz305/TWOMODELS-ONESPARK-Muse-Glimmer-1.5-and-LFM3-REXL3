#!/usr/bin/env bash
# Build the two rexl3-serve binaries for one DGX Spark from REXL3/REXL3's experimental production PRs:
#   lead   (Muse Glimmer 1.5): branch engine/muse-glimmer-1-5  (PR #238) -> $MUSE_BIN
#   worker (LFM3-1.7B / VL):   branch engine/lfm3-family       (PR #250) -> $LFM3_BIN
# One shared clone of REXL3/REXL3 with two git worktrees; each branch head is fetched fresh on every
# run, so nothing is pinned. Re-run any time to pick up new commits. Never touches running servers.
#
# Overrides:
#   MUSE_REXL3_REF= / LFM3_REXL3_REF=   build a specific commit (or branch) instead of the branch head
#   MUSE_BIN= / LFM3_BIN=               point at binaries you already built; that build is skipped
#   SKIP_BUILD=1                        build nothing; only verify the installed binaries
#   CLEAN_BUILD_TARGET=0                keep the ~12 GB cargo target dirs (default: 1 = remove them)
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/env.sh"

mkdir -p "$TWOMODEL_HOME" "$(dirname "$MUSE_BIN")" "$(dirname "$LFM3_BIN")" "$(dirname "$REXL3_SRC")" "$LOG_DIR"

check_toolchain() {
  [[ -n "$CUDA_HOME" && -x "$CUDA_HOME/bin/nvcc" ]] || die "nvcc not found at ${CUDA_HOME:-<unset>}/bin/nvcc; install CUDA $CUDA_TAG or set CUDA_HOME"
  local rel
  rel=$("$CUDA_HOME/bin/nvcc" --version | sed -n 's/.*release \([0-9][0-9.]*\),.*/\1/p' || true)
  say "nvcc ${rel:-unknown} ($CUDA_HOME/bin/nvcc)"
  [[ -n "$rel" ]] || die "$CUDA_HOME/bin/nvcc --version did not report a release"
  if [[ -n "$CUDA_TAG" && "$rel" != "$CUDA_TAG" ]]; then
    say "note: nvcc release $rel differs from CUDA_TAG=$CUDA_TAG; continuing with $CUDA_HOME"
  fi
  [[ "$(command -v nvcc || true)" == "$CUDA_HOME/bin/nvcc" ]] || die "nvcc resolves to $(command -v nvcc || echo none), not $CUDA_HOME/bin/nvcc; fix PATH so an older system nvcc does not shadow it"
  command -v cargo >/dev/null || die "cargo not found (install Rust $RUST_TOOLCHAIN with rustup and put \$HOME/.cargo/bin on PATH)"
  command -v rustc >/dev/null || die "rustc not found (install Rust $RUST_TOOLCHAIN with rustup)"
  command -v git >/dev/null || die "git is required"
  command -v cc >/dev/null || die "a C compiler is required (sudo apt install build-essential)"
  local cargo_bin rustc_bin want
  cargo_bin="$(command -v cargo)"; rustc_bin="$(command -v rustc)"
  if command -v rustup >/dev/null 2>&1 && rustup toolchain list 2>/dev/null | grep -q "^$RUST_TOOLCHAIN"; then
    cargo_bin="$(rustup which --toolchain "$RUST_TOOLCHAIN" cargo 2>/dev/null || echo "$cargo_bin")"
    rustc_bin="$(rustup which --toolchain "$RUST_TOOLCHAIN" rustc 2>/dev/null || echo "$rustc_bin")"
  fi
  want="${RUST_TOOLCHAIN%.*}"
  local have
  have=$("$rustc_bin" --version 2>/dev/null | awk '{print $2}')
  case "$have" in
    "$want".*) : ;;
    *) die "rustc is '${have:-unknown}', expected ${want}.x (RUST_TOOLCHAIN=$RUST_TOOLCHAIN)" ;;
  esac
  say "rustc $have (RUST_TOOLCHAIN=$RUST_TOOLCHAIN)"
}

# sync_worktree <label> <branch> <ref-or-empty> <dir>: fetch, check out <ref> or the branch head
# detached, print the resolved 40-char commit. Refuses to clobber local changes.
sync_worktree() {
  local label="$1" branch="$2" ref="$3" dir="$4" target sha
  if [[ ! -d "$REXL3_SRC/.git" && ! -f "$REXL3_SRC/HEAD" ]]; then
    say "cloning $REXL3_REPO -> $REXL3_SRC"
    git clone -q "$REXL3_REPO" "$REXL3_SRC" || die "git clone $REXL3_REPO failed"
  fi
  git -C "$REXL3_SRC" fetch -q origin "$branch" || die "$REXL3_REPO does not serve branch $branch"
  if [[ -n "$ref" ]]; then
    if ! git -C "$REXL3_SRC" cat-file -e "${ref}^{commit}" 2>/dev/null; then
      git -C "$REXL3_SRC" fetch -q origin "$ref" || die "$REXL3_REPO does not serve $ref"
    fi
    target="$ref"
  else
    target="origin/$branch"
  fi
  sha="$(git -C "$REXL3_SRC" rev-parse --verify "${target}^{commit}" 2>/dev/null)" || die "cannot resolve $target in $REXL3_SRC"
  if [[ ! -e "$dir" ]]; then
    git -C "$REXL3_SRC" worktree add -q --detach "$dir" "$sha" || die "git worktree add $dir failed"
  elif [[ -f "$dir/.git" || -d "$dir/.git" ]]; then
    [[ -z "$(git -C "$dir" status --porcelain)" ]] || die "$dir has local changes; refusing to update it"
    git -C "$dir" checkout -q --force --detach "$sha" || die "failed to check out $sha in $dir"
  else
    die "$dir exists but is not a REXL3 git worktree; move it aside"
  fi
  [[ "$(git -C "$dir" rev-parse HEAD)" == "$sha" ]] || die "$dir is not at $sha"
  say "$label: $(git -C "$dir" log -1 --format='%h %s' "$sha") ($branch${ref:+ @ $ref})"
  echo "$sha"
}

build_one() { # <label> <src> <sha> <out>
  local label="$1" src="$2" sha="$3" out="$4" cargo_bin rustc_bin
  cargo_bin="$(command -v cargo)"
  rustc_bin="$(command -v rustc)"
  if command -v rustup >/dev/null 2>&1 && rustup toolchain list 2>/dev/null | grep -q "^$RUST_TOOLCHAIN"; then
    cargo_bin="$(rustup which --toolchain "$RUST_TOOLCHAIN" cargo 2>/dev/null || echo "$cargo_bin")"
    rustc_bin="$(rustup which --toolchain "$RUST_TOOLCHAIN" rustc 2>/dev/null || echo "$rustc_bin")"
  fi
  say "building $label rexl3-serve at ${sha:0:12} for REXL3_CUDA_ARCH=$REXL3_CUDA_ARCH (slow the first time)"
  (
    cd "$src"
    env -u REXL3_NO_CUDA -u GB_NO_CUDA -u GB_CUDA_ARCH \
      RUSTC="$rustc_bin" RUSTUP_TOOLCHAIN="$RUST_TOOLCHAIN" \
      REXL3_CUDA_ARCH="$REXL3_CUDA_ARCH" REXL3_COMMIT="$sha" \
      "$cargo_bin" build --release --locked --bin rexl3-serve
  ) || die "$label cargo build --release --locked --bin rexl3-serve failed"
  mkdir -p "$(dirname "$out")"
  cp -f "$src/target/release/rexl3-serve" "$out"
  chmod 0755 "$out"
  if [[ "$CLEAN_BUILD_TARGET" == 1 ]]; then
    rm -rf "$src/target"
    say "$label: removed $src/target (CLEAN_BUILD_TARGET=1)"
  fi
}

# verify_runtime <label> <bin> <sha-or-empty>: require cuda_arch, real nvcc, real kernel_hash, and the
# expected commit when one is known. A CPU-only stub is a failure.
verify_runtime() {
  local label="$1" bin="$2" sha="${3:-}" ver=""
  [[ -x "$bin" ]] || die "$label binary not found or not executable: $bin"
  ver=$(CUDA_VISIBLE_DEVICES=-1 "$bin" --version 2>&1 || true)
  [[ -n "$ver" ]] || die "$label: $bin --version printed nothing"
  local problems=""
  if [[ -n "$sha" ]] && ! grep -qF -- "$sha" <<<"$ver"; then
    problems="${problems} - does not report commit $sha"$'\n'
  fi
  grep -Eq "cuda_arch[[:space:]]+$REXL3_CUDA_ARCH([[:space:]]|\$)" <<<"$ver" \
    || problems="${problems} - does not report cuda_arch $REXL3_CUDA_ARCH"$'\n'
  if grep -Eq 'nvcc[[:space:]]+none' <<<"$ver"; then
    problems="${problems} - built without nvcc (CPU-only stub)"$'\n'
  fi
  if grep -Eq 'kernel_hash[[:space:]]+none' <<<"$ver"; then
    problems="${problems} - no CUDA kernel_hash (CPU-only stub)"$'\n'
  fi
  if [[ -n "$problems" ]]; then
    printf 'RUNTIME CHECK FAIL (%s)\n%s %s\n' "$label" "$problems" "$ver" >&2
    exit 1
  fi
  say "$label: $(awk '$1=="version"||$1=="commit"||$1=="cuda_arch"||$1=="kernel_hash"{printf "%s=%s ", $1, $2}' <<<"$ver")"
}

muse_sha=""
lfm3_sha=""

if [[ "$SKIP_BUILD" == 1 ]]; then
  say "SKIP_BUILD=1: verifying installed binaries only"
  muse_sha="$(cat "$TWOMODEL_HOME/src/rexl3-muse.commit" 2>/dev/null || true)"
  lfm3_sha="$(cat "$TWOMODEL_HOME/src/rexl3-lfm3.commit" 2>/dev/null || true)"
else
  check_toolchain
  min_free_gb="${BUILD_MIN_FREE_GB:-$([[ "$CLEAN_BUILD_TARGET" == 1 ]] && echo 10 || echo 25)}"
  free_gb=$(df -Pk "$TWOMODEL_HOME" | awk 'NR==2 {print int($4 / 1048576)}')
  (( free_gb >= min_free_gb )) || die "need about ${min_free_gb} GB free under $TWOMODEL_HOME for a REXL3 release build, have ${free_gb} GB"
  export PATH="$CUDA_HOME/bin:$PATH" CUDA_HOME

  if [[ -n "$MUSE_BIN_EXPLICIT" ]]; then
    say "MUSE_BIN provided; skipping the Muse Glimmer 1.5 build"
  else
    muse_sha="$(sync_worktree 'muse-glimmer-1-5' "$MUSE_REXL3_BRANCH" "$MUSE_REXL3_REF" "$MUSE_SRC")"
    build_one 'muse-glimmer-1-5' "$MUSE_SRC" "$muse_sha" "$MUSE_BIN"
    echo "$muse_sha" > "$TWOMODEL_HOME/src/rexl3-muse.commit"
  fi

  if [[ -n "$LFM3_BIN_EXPLICIT" ]]; then
    say "LFM3_BIN provided; skipping the LFM3 build"
  else
    lfm3_sha="$(sync_worktree 'lfm3-family' "$LFM3_REXL3_BRANCH" "$LFM3_REXL3_REF" "$LFM3_SRC")"
    build_one 'lfm3-family' "$LFM3_SRC" "$lfm3_sha" "$LFM3_BIN"
    echo "$lfm3_sha" > "$TWOMODEL_HOME/src/rexl3-lfm3.commit"
  fi
fi

verify_runtime 'rexl3-serve-muse (Muse Glimmer 1.5, PR #238)' "$MUSE_BIN" "$muse_sha"
verify_runtime 'rexl3-serve-lfm3 (LFM3, PR #250)' "$LFM3_BIN" "$lfm3_sha"
say "both binaries ready: $MUSE_BIN  $LFM3_BIN. Next: bin/download.sh, then bin/up.sh"
