"""Run on the GPU server: gather everything the Kling 4.0 core report needs into one small gzip JSON (ids, scores,
usage, timings; no prompt text, no judge reasoning text, no paths, URLs or keys).
usage: python server_collect.py RUNS_DIR OUT.json.gz"""
import gzip
import json
import os
import sys

import cv2
import numpy as np

RUNS, OUT = sys.argv[1], sys.argv[2]
POOL = {"t2v": "kling-4.0_core_t2v_pool", "i2v": "kling-4.0_core_i2v_pool"}
# pool video -> (source run, source file): -0/-1 from the v2 runs, -2 = sample 0 of the v1 runs
SRC = {"t2v": ("kling-4.0_core_t2v_v2", "kling-4.0_core_t2v"), "i2v": ("kling-4.0_core_i2v_v2", "kling-4.0_core_i2v")}
PROBE = "kling-4.0_v2probe"


def cuts(path):
    """Same local-spike detector as review/cut_check_v2.py: a frame-difference spike >= 3x the median of its 6
    neighbours on each side, and mean absolute difference >= 15 (160x90 grey)."""
    c = cv2.VideoCapture(path)
    fps = c.get(5) or 24
    small = []
    while True:
        ok, fr = c.read()
        if not ok:
            break
        small.append(cv2.cvtColor(cv2.resize(fr, (160, 90)), cv2.COLOR_BGR2GRAY).astype(float))
    d = np.array([np.abs(small[i + 1] - small[i]).mean() for i in range(len(small) - 1)])
    r = [d[i] / max(float(np.median(np.r_[d[max(0, i - 6):i], d[i + 1:i + 7]])), 0.5) for i in range(len(d))]
    return {"frames": len(small), "fps": fps, "spikes": [[round(i / fps, 2), round(float(r[i]), 1), round(float(d[i]), 1)]
                                                          for i in range(len(d)) if r[i] >= 3 and d[i] >= 15]}


def manifest_timing(run):
    """file -> {lat: s from the accepted submit to 'generated' of the job that produced the video, submits, requeued}"""
    path = os.path.join(RUNS, run, "manifest.jsonl")
    out, sub = {}, {}
    if not os.path.exists(path):
        return out
    for line in open(path, errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        f, ev = e.get("file"), e.get("event")
        if not f:
            continue
        o = out.setdefault(f, {"submits": 0, "requeued": 0, "lat": None})
        if ev == "submitted":
            o["submits"] += 1
            sub[(f, e.get("job_id"))] = e["t"]
        elif ev == "requeued":
            o["requeued"] += 1
        elif ev == "generated":
            t0 = sub.get((f, e.get("job_id")))
            if t0 is not None:
                o["lat"] = round(e["t"] - t0, 1)
    return out


data = {"suites": {}}
for suite, pool in POOL.items():
    d = os.path.join(RUNS, pool)
    report = json.load(open(os.path.join(d, "report.json")))
    status = json.load(open(os.path.join(d, "judge_status.json")))
    camera = json.load(open(os.path.join(d, "judge", "camera.json")))
    v2, v1 = SRC[suite]
    tim = {"v2": manifest_timing(v2), "v1": manifest_timing(v1), "probe": manifest_timing(PROBE)}
    vids = []
    for f in sorted(os.listdir(os.path.join(d, "judge"))):
        if not f.endswith(".json") or f == "camera.json":
            continue
        r = json.load(open(os.path.join(d, "judge", f)))
        name = r["video"]
        stem, s = name[:-4].rsplit("-", 1)
        s = int(s)
        ver = "v2" if s in (0, 1) else "v1"
        src = name if ver == "v2" else f"{stem}-0.mp4"
        t = (tim["v2"] if ver == "v2" else tim["v1"]).get(src) or {}
        if ver == "v2" and t.get("lat") is None:  # seeded from the probe run (same prompt text and settings)
            t = tim["probe"].get(src) or t
        cam = camera.get(name) or {}
        g = cam.get("global") or {}
        calls = []
        for c in r.get("calls") or []:
            u = c.get("usage") or {}
            det = u.get("completion_tokens_details") or {}
            calls.append([c.get("tag", "").split(" ", 1)[-1], c.get("sec"), u.get("prompt_tokens"),
                          u.get("prompt_cache_hit_tokens"), u.get("completion_tokens"), det.get("reasoning_tokens"),
                          c.get("cost"), round(c.get("t", 0))])
        vp = os.path.join(d, "videos", name)
        vids.append({"v": name, "p": r["prompt_id"], "s": s, "ver": ver,
                     "items": {k: (None if x.get("pass") is None else int(bool(x["pass"]))) for k, x in r["items"].items()},
                     "skipped": sorted(k for k, x in r["items"].items() if x.get("skipped")),
                     "errors": len(r.get("errors") or []), "jframes": r.get("frames"), "jsec": r.get("seconds"),
                     "calls": calls, "cam": [g.get("label"), g.get("pan"), g.get("tilt"), g.get("zoom"),
                                              (cam.get("cotracker") or [None])[0]],
                     "gen": {"lat": t.get("lat"), "submits": t.get("submits"), "requeued": t.get("requeued")},
                     "bytes": os.path.getsize(vp), "cut": cuts(vp)})
    for k in ("generation",):
        report.pop(k, None)
    data["suites"][suite] = {"report": report, "status": {k: status.get(k) for k in
                                                         ("judge", "settings", "total", "done", "errors", "cost", "calls", "currency", "state")},
                             "videos": vids}
    print(suite, len(vids), "videos", file=sys.stderr)

with gzip.open(OUT, "wt", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
print(OUT, os.path.getsize(OUT), "bytes", file=sys.stderr)
