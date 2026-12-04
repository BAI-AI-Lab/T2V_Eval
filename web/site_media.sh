#!/bin/bash
# site_media.sh: web copies of one model's scored videos for the results site (web/build.py). Run it on the evaluation
# machine, then copy <out dir> into the site repository (BAI-AI-Lab/video-eval).
#
#   web/site_media.sh <model id> <T2V run dir> <I2V run dir> <out dir>
#
# The run dirs are the scored runs (the ones the model's report reads, e.g. the _pool runs of Kling 4.0). Writes
#   <out>/v/<model id>/{t2v,i2v}/<prompt>-<sample>.mp4   480p H.264 CRF 28, AAC 64 kbit/s, faststart (~0.6 MB each)
#   <out>/v/<model id>/{t2v,i2v}/<prompt>-<sample>.jpg   poster: the frame at 1 s, 640 px wide
#   <out>/img/<prompt>.jpg                                the I2V input images (16-9 crops), 960 px wide
# Existing files are kept, so a rerun only adds what is missing. FFMPEG overrides the ffmpeg binary (any build with
# libx264, e.g. the one imageio-ffmpeg ships); T2V_I2V_IMAGES the image root, as for t2v_batch.py.
set -e
[ $# -eq 4 ] || { sed -n 2,13p "$0"; exit 2; }
ID=$1; T2V_RUN=$2; I2V_RUN=$3; OUT=$4
HERE=$(cd "$(dirname "$0")" && pwd)
F=${FFMPEG:-ffmpeg}
"$F" -hide_banner -encoders 2>/dev/null | grep -q libx264 || { echo "no ffmpeg with libx264 (set FFMPEG)"; exit 1; }
mkdir -p "$OUT/v/$ID/t2v" "$OUT/v/$ID/i2v" "$OUT/img"
for s in t2v i2v; do
  [ $s = t2v ] && run=$T2V_RUN || run=$I2V_RUN
  for v in "$run"/videos/*.mp4; do
    b=$(basename "$v" .mp4); o="$OUT/v/$ID/$s/$b"
    [ -s "$o.mp4" ] || { nice -n 10 "$F" -hide_banner -loglevel error -y -i "$v" -vf "scale=-2:480" -c:v libx264 \
      -preset slow -crf 28 -pix_fmt yuv420p -profile:v high -c:a aac -b:a 64k -movflags +faststart -threads 4 \
      "$o.tmp.mp4" && mv "$o.tmp.mp4" "$o.mp4"; }
    [ -s "$o.jpg" ] || nice -n 10 "$F" -hide_banner -loglevel error -y -ss 1 -i "$v" -frames:v 1 -vf "scale=640:-2" \
      -q:v 4 "$o.jpg"
  done
done
python3 - "$HERE/.." "$OUT/img" "$F" <<'PY'
import json, os, subprocess, sys
repo, out, ff = sys.argv[1:]
sys.path.insert(0, os.path.join(repo, "batch"))
import suites
root = os.path.join(suites.I2V_IMAGES, suites.CORE_I2V_RATIO)
for e in json.load(open(os.path.join(repo, "batch", "datasets", "core_i2v_v2.json"), encoding="utf-8")):
    dst = os.path.join(out, e["id"] + ".jpg")
    if not os.path.exists(dst):
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", os.path.join(root, e["image_name"]),
                        "-vf", "scale=960:-2", "-q:v", "3", dst], check=True)
PY
echo "$(ls "$OUT/v/$ID/t2v"/*.mp4 | wc -l) T2V and $(ls "$OUT/v/$ID/i2v"/*.mp4 | wc -l) I2V videos, $(ls "$OUT/img" | wc -l) images, $(du -sh "$OUT" | cut -f1)"
