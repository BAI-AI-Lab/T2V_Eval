#!/bin/bash
# Check that our patches still apply to the pinned upstream commits.
# Fetches only the patched files from GitHub, so it runs anywhere (CI or a laptop).
# To move to a newer upstream, change the commit here and in vbench/SOURCE_COMMIT.txt or
# evaluation_agent/UPSTREAM_COMMIT, then run this script.
set -euo pipefail
cd "$(dirname "$0")/.."

VBENCH_COMMIT=fd18b3d055cb0fc6f066ca90fe2c3c8cbb698490   # Vchitect/VBench master, 2026-08-21
EA_COMMIT=$(cat evaluation_agent/UPSTREAM_COMMIT 2>/dev/null || true)  # Vchitect/Evaluation-Agent

check() {  # repo commit patch_file
  local repo=$1 commit=$2 diff=$3 tmp
  [ -f "$diff" ] || { echo "skip $diff (not in this checkout)"; return 0; }
  tmp=$(mktemp -d)
  for f in $(sed -n 's#^+++ b/##p' "$diff"); do
    mkdir -p "$tmp/$(dirname "$f")"
    curl -fsSL --retry 3 "https://raw.githubusercontent.com/$repo/$commit/$f" -o "$tmp/$f"
  done
  if (cd "$tmp" && patch -p1 --dry-run --forward --quiet < "$OLDPWD/$diff"); then
    echo "ok   $diff applies to $repo@${commit:0:7}"
  else
    echo "FAIL $diff no longer applies to $repo@${commit:0:7}" >&2
    rm -rf "$tmp"
    return 1
  fi
  rm -rf "$tmp"
}

for d in vbench/PATCHES_*.diff; do check Vchitect/VBench "$VBENCH_COMMIT" "$d"; done
check Vchitect/Evaluation-Agent "$EA_COMMIT" evaluation_agent/PATCHES_SERVER.diff
