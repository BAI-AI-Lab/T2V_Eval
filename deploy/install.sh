#!/bin/bash
# Install this repo's files into the server layout. Safe to re-run.
#   deploy/install.sh --check    show what differs from what is deployed; changes nothing
#   deploy/install.sh            copy changed files (old versions go to /var/backups/t2v_eval/<time>/),
#                                apply the upstream patches if missing, link ea-webui into /usr/local/bin
# Only files tracked by git are installed. Upstream code (VBench, Evaluation Agent), Python envs and model
# weights are not part of this repo; see vbench/USAGE_SERVER.md for how they were set up.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$(pwd)
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1
BACKUP=/var/backups/t2v_eval/$(date +%Y%m%d-%H%M%S)
# repo dir -> install dir
MAP="vbench:/opt/VBench vbench_demo:/opt/vbench_demo evaluation_agent:/opt/Evaluation-Agent models:/opt/models"

changed=0
webui_changed=0
for pair in $MAP; do
  src=${pair%%:*} dst=${pair#*:}
  [ -d "$src" ] || continue
  if [ ! -d "$dst" ]; then echo "missing install dir $dst (set up upstream first, see vbench/USAGE_SERVER.md)" >&2; exit 1; fi
  while read -r mode _ _ path; do
    rel=${path#"$src"/}
    target=$dst/$rel
    if [ -f "$target" ] && cmp -s "$path" "$target"; then continue; fi
    changed=$((changed + 1))
    case "$src/$rel" in evaluation_agent/webui/*) webui_changed=1 ;; esac
    if [ -f "$target" ]; then state=changed; else state=new; fi
    echo "$state  $target"
    [ $CHECK = 1 ] && continue
    if [ -f "$target" ]; then mkdir -p "$BACKUP$(dirname "$target")"; cp -p "$target" "$BACKUP$target"; fi
    if [ "$mode" = 100755 ]; then perm=755; else perm=644; fi
    install -D -m "$perm" "$path" "$target"
  done < <(git ls-files -s -- "$src")
done
[ $changed = 0 ] && echo "files: all up to date"
[ $CHECK = 0 ] && [ $changed -gt 0 ] && echo "replaced files backed up under $BACKUP"

# VBench-I2V patches (originals kept in /opt/VBench/.orig_upstream/)
diff=$REPO/vbench/PATCHES_I2V.diff
if [ -f "$diff" ]; then
  if (cd /opt/VBench && patch -p1 -R --dry-run -s -f < "$diff" > /dev/null); then
    echo "patches: VBench-I2V already applied"
  elif (cd /opt/VBench && patch -p1 --dry-run -s -f < "$diff" > /dev/null); then
    echo "patches: VBench-I2V not applied yet"
    if [ $CHECK = 0 ]; then
      for f in $(sed -n 's#^+++ b/##p' "$diff"); do
        [ -e "/opt/VBench/.orig_upstream/$f" ] || install -D -m 644 "/opt/VBench/$f" "/opt/VBench/.orig_upstream/$f"
      done
      (cd /opt/VBench && patch -p1 -s < "$diff") && echo "patches: VBench-I2V applied"
    fi
  else
    echo "patches: VBench-I2V neither applies nor is applied; upstream files differ from the pinned commit" >&2
    exit 1
  fi
fi

# Evaluation Agent patches (apply_patches.py is idempotent and keeps originals in .orig_upstream/)
if [ -f /opt/Evaluation-Agent/apply_patches.py ]; then
  if [ $CHECK = 0 ]; then
    EA_ROOT=/opt/Evaluation-Agent python3 /opt/Evaluation-Agent/apply_patches.py && echo "patches: Evaluation Agent ok"
  else
    echo "patches: Evaluation Agent is checked when installing (apply_patches.py is idempotent)"
  fi
fi

if [ -f /opt/Evaluation-Agent/ea_webui.sh ]; then
  if [ "$(readlink /usr/local/bin/ea-webui 2>/dev/null)" != /opt/Evaluation-Agent/ea_webui.sh ]; then
    echo "link:  /usr/local/bin/ea-webui -> /opt/Evaluation-Agent/ea_webui.sh"
    [ $CHECK = 0 ] && ln -sf /opt/Evaluation-Agent/ea_webui.sh /usr/local/bin/ea-webui
  fi
fi

if [ $webui_changed = 1 ] && [ $CHECK = 0 ] && curl -sf -m 3 http://127.0.0.1:"${EA_WEBUI_PORT:-7860}"/api/ping > /dev/null; then
  echo "the web UI is running old code; restart it when no one is using it: ea-webui stop && ea-webui start"
fi
