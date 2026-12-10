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

for d in "$DIR/data" "$DIR/data/clips" "$DIR/data/private" "$DIR/data/db"; do
  if [ -L "$d" ]; then echo "refused: $d is a symbolic link" >&2; exit 1; fi
done
mkdir -p "$DIR/data/db"
chown root:pairvote "$DIR/data" && chmod 750 "$DIR/data"
for d in clips private; do
  if [ -d "$DIR/data/$d" ]; then
    chown -R -h root:pairvote "$DIR/data/$d"
    find "$DIR/data/$d" -xdev \( -type l -o \! -type d \! -type f \) -print -delete
    chmod 750 "$DIR/data/$d"
    find "$DIR/data/$d" -type f -exec chmod 640 {} +
  fi
done
chown -R -h pairvote:pairvote "$DIR/data/db" && chmod 700 "$DIR/data/db"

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
