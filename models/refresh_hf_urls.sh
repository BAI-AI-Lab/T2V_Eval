#!/bin/bash
# Run on a computer that can reach huggingface.co while fetch_hf_cdn.py downloads EA-3B on the server.
# The server can't reach huggingface.co but can reach the HF CDN, and the CDN's signed URLs expire after
# about an hour, so this re-resolves them every 40 min and writes them to <dest>/.urls/ on the server.
# Only redirect lookups run locally; the files go straight from the CDN to the server.
#
#   EA_SSH="ssh -p <port> <user>@<server>" models/refresh_hf_urls.sh
#
# EA_SSH is run once per file per refresh, so use key auth or an SSH ControlMaster connection.
set -uo pipefail
EA_SSH="${EA_SSH:?set EA_SSH, e.g. EA_SSH=\"ssh -p 22 root@server\"}"
REPO=open-ea/ea-3b-tab
REV=2d78a1c3366e70d876c0550d46cdf7f6c92b4ae8
D=/opt/models/ea-3b-tab
FILES="model-00001-of-00002.safetensors model-00002-of-00002.safetensors tokenizer.json"

remote() { $EA_SSH "$1"; }

refresh() {
  for f in $FILES; do
    u=$(curl -sS -m 30 -o /dev/null -w '%{redirect_url}' "https://huggingface.co/$REPO/resolve/$REV/$f")
    if [ -n "$u" ]; then
      for t in 1 2 3 4 5; do
        echo "$u" | remote "mkdir -p $D/.urls && cat > $D/.urls/$f.url.tmp && mv $D/.urls/$f.url.tmp $D/.urls/$f.url" && break
        sleep 20
      done
    fi
  done
  echo "$(date '+%H:%M:%S') refreshed"
}

while true; do
  refresh
  for i in 1 2 3 4 5 6 7 8; do
    sleep 300
    if remote "test -e $D/.lfs.done" 2>/dev/null; then echo "$(date '+%H:%M:%S') LFS_DONE"; exit 0; fi
  done
done
