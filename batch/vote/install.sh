#!/usr/bin/env bash
# Install the vote server as the systemd service "pairvote", running as its own unprivileged user. Run as root:
#   batch/vote/install.sh DIR PORT [PIP_INDEX_URL]
# DIR/app    copy of this repo's batch/ (root-owned, read-only to the service)
# DIR/venv   Python environment with aiohttp and numpy (root-owned)
# DIR/data   prepare.py's output, root-owned and read-only to the service (clips/, private/), plus db/, the only
#            directory the service user owns and the only one it can write (votes.sqlite)
# The service starts once DIR/data/private/mapping.json exists (run prepare.py first, then this script again).
# The firewall is left alone: open PORT yourself.
set -euo pipefail
DIR=${1:?usage: install.sh DIR PORT [PIP_INDEX_URL]}
PORT=${2:?usage: install.sh DIR PORT [PIP_INDEX_URL]}
INDEX=${3:-}
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
BATCH=$(dirname "$HERE")

id pairvote >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin pairvote
mkdir -p "$DIR/app" "$DIR/data"
rm -rf "$DIR/app/batch.new"
cp -a "$BATCH" "$DIR/app/batch.new"
rm -rf "$DIR/app/batch.new/tests" "$DIR/app/batch.new/runs"
find "$DIR/app/batch.new" -name __pycache__ -prune -exec rm -rf {} +
rm -rf "$DIR/app/batch"
mv "$DIR/app/batch.new" "$DIR/app/batch"

if [ ! -x "$DIR/venv/bin/python" ]; then
  python3 -m venv "$DIR/venv"
fi
"$DIR/venv/bin/pip" install -q ${INDEX:+--index-url "$INDEX"} -r "$HERE/requirements.txt"
chown -R root:root "$DIR/app" "$DIR/venv"
chmod -R go-w "$DIR/app" "$DIR/venv"
chmod 755 "$DIR"

# The service may hold data/ open and, before 2026-12-10, owned it: stop it and take data/ back before any check, so
# nothing can be swapped in between a check and the change it guards.
systemctl stop pairvote 2>/dev/null || true
if [ -L "$DIR/data" ]; then echo "refused: $DIR/data is a symbolic link" >&2; exit 1; fi
chown -h root:pairvote "$DIR/data" && chmod 750 "$DIR/data"
if [ -e "$DIR/data/votes.sqlite" ]; then
  echo "refused: $DIR/data/votes.sqlite is the old layout; the database now lives in $DIR/data/db/ (move it there" \
       "only if it was created by this version, else keep it aside)" >&2
  exit 1
fi
for d in clips private db; do
  if [ -L "$DIR/data/$d" ]; then echo "refused: $DIR/data/$d is a symbolic link" >&2; exit 1; fi
done
for d in clips private; do
  [ -d "$DIR/data/$d" ] || continue
  chown -h root:pairvote "$DIR/data/$d" && chmod 750 "$DIR/data/$d"
  # prepare.py writes only regular files with one link; anything else was not made by it
  odd=$(find "$DIR/data/$d" -mindepth 1 \( \! -type f -o -links +1 \) -print -quit)
  if [ -n "$odd" ]; then echo "refused: $odd is not a plain file written by prepare.py" >&2; exit 1; fi
  find "$DIR/data/$d" -mindepth 1 -type f -exec chown -h root:pairvote {} + -exec chmod 640 {} +
done
mkdir -p "$DIR/data/db"
chown -h pairvote:pairvote "$DIR/data/db" && chmod 700 "$DIR/data/db"  # its files are the service's own

sed -e "s#@DIR@#$DIR#g" -e "s#@PORT@#$PORT#g" "$HERE/pairvote.service" > /etc/systemd/system/pairvote.service
systemctl daemon-reload
if [ -f "$DIR/data/private/mapping.json" ]; then
  systemctl enable pairvote >/dev/null 2>&1
  systemctl restart pairvote
  sleep 2
  systemctl --no-pager --lines=5 status pairvote || true
else
  echo "no $DIR/data/private/mapping.json yet: run prepare.py, then this script again"
fi
