#!/usr/bin/env python3
"""Blinded copies of two runs' videos for the vote server (server.py).

The pairs are the side-by-side judge's (pairwise.pairs_of: same prompt, same sample index, both runs have the video),
so the votes can be set against the judge's verdicts pair by pair. Every clip is re-encoded with the same command:
1280x720, H.264, no audio, no metadata, a random file name, and one fixed modification time (Last-Modified would
otherwise give the order the clips were made in, i.e. which run). Image-to-video pairs also get their input image,
re-encoded the same way. The check at the end refuses the result unless every clip has one video stream of the same
size and codec, no audio, and the same container and stream tags. What stays visible to a determined rater: frame
rate, length, file size and the picture itself.

Writes <data>/clips/ and <data>/private/mapping.json (which clip is whose), and creates private/invite.txt and
private/admin.txt when missing. Refuses to run when <data>/votes.sqlite exists: new names would orphan the votes.

Run on the server as the user who can read the runs, A first (A is "A" in human.json):
  python batch/vote/prepare.py --runs RUN_A RUN_B [--runs RUN_A2 RUN_B2 ...] --samples 0 1 --data DIR [--ffmpeg PATH]
"""
import argparse
import concurrent.futures as cf
import datetime
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import judge  # noqa: E402
import pairwise  # noqa: E402
import suites  # noqa: E402

W, H = 1280, 720
MTIME = 1767225600  # 2026-01-01 00:00 UTC, for every file
VIDEO = ["-map", "0:v:0", "-vf", f"scale={W}:{H}:flags=lanczos,setsar=1,format=yuv420p",
         "-c:v", "libx264", "-preset", "slow", "-crf", "23", "-maxrate", "4M", "-bufsize", "8M", "-profile:v", "high",
         "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
         "-an", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
         "-fflags", "+bitexact", "-flags:v", "+bitexact", "-movflags", "+faststart"]
IMAGE = ["-vf", f"scale='min({W},iw)':-2:flags=lanczos", "-map_metadata", "-1", "-fflags", "+bitexact",
         "-q:v", "2", "-frames:v", "1"]
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def probe(ffmpeg, path):
    """Streams, duration and tags from ffmpeg's own report (the bundled ffmpeg has no ffprobe)."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True)
    text = r.stderr
    streams = [ln.strip() for ln in text.splitlines() if re.match(r"\s*Stream #", ln)]
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    tags = sorted(ln.strip() for ln in text.splitlines()
                  if re.match(r"\s{4,}\S+\s*:", ln) and not re.match(r"\s*(Duration|Stream)", ln))
    video = [s for s in streams if " Video: " in s]
    size = re.search(r", (\d{2,5})x(\d{2,5})[ ,]", video[0]) if video else None
    fps = re.search(r", ([\d.]+) fps", video[0]) if video else None
    return {"streams": streams, "duration": int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]) if d else None,
            "tags": tags, "size": (int(size[1]), int(size[2])) if size else None,
            "fps": float(fps[1]) if fps else None,
            "codec": video[0].split(" Video: ")[1].split(" ")[0] if video else None}


def encode(ffmpeg, src, dst, args):
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", src, *args, dst],
                       capture_output=True, text=True)
    if r.returncode or not os.path.exists(dst):
        raise RuntimeError(f"ffmpeg failed on {src}: {r.stderr.strip()[-500:]}")
    os.utime(dst, (MTIME, MTIME))
    return dst


def code(n=6):
    return "".join(secrets.choice(CODE_CHARS) for _ in range(n))


def write_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", nargs=2, action="append", required=True, metavar=("RUN_A", "RUN_B"))
    ap.add_argument("--samples", type=int, nargs="+", default=None, help="sample indices to use (default: all shared)")
    ap.add_argument("--data", required=True)
    ap.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    if os.path.exists(os.path.join(a.data, "votes.sqlite")):
        sys.exit(f"{a.data}/votes.sqlite exists: preparing again would orphan the votes (move it away first)")
    clips, private = os.path.join(a.data, "clips"), os.path.join(a.data, "private")
    if os.path.isdir(clips) and os.listdir(clips):
        sys.exit(f"{clips} is not empty")
    os.makedirs(clips, exist_ok=True)
    os.makedirs(private, mode=0o700, exist_ok=True)

    pairs, models, jobs, names = [], {}, [], set()

    def name(ext):
        while True:
            n = secrets.token_hex(8) + ext
            if n not in names:
                names.add(n)
                return n

    for run_a, run_b in a.runs:
        found, ma, mb, entries = pairwise.pairs_of(run_a, run_b, set(a.samples) if a.samples else None)
        suite = ma["suite"]
        if suite in models:
            sys.exit(f"two run pairs for suite {suite}")
        models[suite] = {"A": {"model": ma.get("model"), "run": os.path.abspath(run_a)},
                         "B": {"model": mb.get("model"), "run": os.path.abspath(run_b)},
                         "pairwise_out": pairwise.out_dir(run_a, run_b)}
        images = {t["prompt_id"]: t["image"] for t in suites.tasks(suite, 1, full_info=ma["full_info"])}
        image_clip = {}
        for pid, fa, fb in found:
            pair = pairwise.pair_name(pid, fa)
            entry = {"pair_id": f"{suite}/{pair}", "suite": suite, "pair": pair, "prompt_id": pid,
                     "sample": int(pair.rsplit("-", 1)[1]), "prompt_zh": entries[pid]["prompt_zh"],
                     "prompt_en": entries[pid]["prompt_en"], "image": None,
                     "clips": {"A": name(".mp4"), "B": name(".mp4")},
                     "source": {"A": os.path.join(run_a, "videos", fa), "B": os.path.join(run_b, "videos", fb)},
                     "sha1": {"A": judge.file_hash(os.path.join(run_a, "videos", fa)),
                              "B": judge.file_hash(os.path.join(run_b, "videos", fb))}}
            if suite == "i2v":
                src = images.get(pid)
                if not src or not os.path.exists(src):
                    sys.exit(f"input image of {pid} not found: {src}")
                if pid not in image_clip:
                    image_clip[pid] = name(".jpg")
                    jobs.append((src, image_clip[pid], IMAGE))
                entry["image"] = image_clip[pid]
            for side in "AB":
                jobs.append((entry["source"][side], entry["clips"][side], VIDEO))
            pairs.append(entry)
    if not pairs:
        sys.exit("no pairs")
    random.SystemRandom().shuffle(jobs)  # the order of encoding shows nowhere, but do not rely on that
    print(f"{len(pairs)} pairs, {len(jobs)} files to encode", flush=True)
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        futs = [ex.submit(encode, a.ffmpeg, src, os.path.join(clips, dst), args) for src, dst, args in jobs]
        for i, f in enumerate(cf.as_completed(futs), 1):
            f.result()
            if i % 20 == 0 or i == len(futs):
                print(f"  {i}/{len(futs)}", flush=True)

    # check: every clip alike except what the videos are
    info = {}
    for p in pairs:
        for side in "AB":
            info[p["clips"][side]] = (p, side, probe(a.ffmpeg, os.path.join(clips, p["clips"][side])))
    problems = []
    for p, side, i in info.values():
        if len(i["streams"]) != 1 or i["size"] != (W, H) or i["codec"] != "h264" or "Audio" in " ".join(i["streams"]):
            problems.append(f"{p['pair_id']} {side}: {i['streams']}")
    tags = {tuple(i["tags"]) for _, _, i in info.values()}
    if len(tags) != 1:
        problems.append(f"container / stream tags differ between clips: {sorted(tags)[:3]}")
    if problems:
        sys.exit("refused:\n  " + "\n  ".join(problems[:20]))
    fps = {}
    for p, side, i in info.values():
        p.setdefault("fps", {})[side] = i["fps"]
        p.setdefault("duration", {})[side] = i["duration"]
        fps.setdefault((p["suite"], side), set()).add(i["fps"])
    sizes = [os.path.getsize(os.path.join(clips, n)) for n in info]

    mapping = {"created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "samples": a.samples, "suites": models, "pairs": sorted(pairs, key=lambda p: p["pair_id"])}
    write_private(os.path.join(private, "mapping.json"), json.dumps(mapping, ensure_ascii=False, indent=1))
    for f, make in (("invite.txt", code), ("admin.txt", lambda: secrets.token_urlsafe(18))):
        if not os.path.exists(os.path.join(private, f)):
            write_private(os.path.join(private, f), make() + "\n")
    per_suite = {s: sum(p["suite"] == s for p in pairs) for s in models}
    print(f"ok: {len(pairs)} pairs (" + ", ".join(f"{s} {n}" for s, n in per_suite.items()) + ")")
    print(f"clips: {len(sizes)}, total {sum(sizes) / 1e6:.0f} MB, largest {max(sizes) / 1e6:.1f} MB, "
          f"mean {sum(sizes) / len(sizes) / 1e6:.1f} MB")
    print("frame rates: " + ", ".join(f"{s} {side} {sorted(v)}" for (s, side), v in sorted(fps.items())))


if __name__ == "__main__":
    main()
