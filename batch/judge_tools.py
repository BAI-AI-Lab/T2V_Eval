"""Measuring tools for the judge pipeline: the camera movement of each video.

The judge model reads tilts and zooms as pans, so the camera item is measured, with two methods:
- cotracker: VBench-I2V's own camera classifier (CoTracker point tracks on a 10x10 grid, first vs last frame;
  vbench2_beta_i2v/camera_motion.py). It returns a list of labels (pan_left, pan_right, tilt_up, tilt_down, zoom_in,
  zoom_out, static, or None when the edges disagree). It reads moving water or a moving subject near the frame edge
  as camera motion: both static-camera demo videos we tried got pan/tilt labels.
- global: a similarity transform (shift + scale) fitted with RANSAC to feature tracks between consecutive frames
  (OpenCV), summed over the clip. RANSAC discards local motion, so it is the better judge of "the camera does not
  move", but it is less sensitive to slow tilts.
Rule (judge.camera_pass): a static request passes when the global fit finds no camera motion; a moving request
passes when either method reports the requested direction, unless the global fit is sure the camera is still
(every motion under half the threshold, measured on at least half of the frame pairs).

camera() runs this file as a subprocess inside the vbench env on one GPU (about 13 GB and 6 s per 720p video).
"""
import json
import os
import subprocess
import sys
import tempfile

import bench_eval

COTRACKER = os.environ.get("T2V_COTRACKER", "/opt/vbench_cache/cotracker_model/co-tracker")
NEED_MIB = 16000


def pick_gpu(gpus=None):
    mem = bench_eval.gpu_memory()
    allowed = [int(g) for g in str(gpus).split(",")] if gpus else sorted(mem)
    total = {int(i): int(t) for i, t in (line.split(",") for line in subprocess.run(
        ["nvidia-smi", "--query-gpu=index,memory.total", "--format=csv,noheader,nounits"],
        capture_output=True, text=True).stdout.strip().splitlines())}
    free = sorted(((total[g] - mem[g], g) for g in allowed if g in mem), reverse=True)
    if not free or free[0][0] < NEED_MIB:
        raise RuntimeError(f"no GPU with {NEED_MIB} MiB free (free: {dict((g, f) for f, g in free)})")
    return free[0][1]


CAMERA_TIMEOUT_S = 4 * 3600  # CoTracker takes seconds per video; this only catches a hang


def camera(videos_dir, files, gpus=None, log=print):
    """{file: [labels]} for the given video files."""
    gpu = pick_gpu(gpus)
    with tempfile.TemporaryDirectory(prefix="t2v_camera_") as tmp:
        lst, out = os.path.join(tmp, "files.json"), os.path.join(tmp, "out.json")
        json.dump([os.path.join(videos_dir, f) for f in files], open(lst, "w"))
        cmd = bench_eval.vbench_cmd(os.path.abspath(__file__), lst, out)
        log(f"camera: CoTracker on GPU {gpu}")
        try:  # a hung CoTracker must not stall the whole evaluation: the camera items are then left out
            p = subprocess.run(cmd, env=bench_eval.job_env(gpu), capture_output=True, text=True,
                               timeout=CAMERA_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"CoTracker took longer than {CAMERA_TIMEOUT_S}s")
        if p.returncode != 0 or not os.path.exists(out):
            raise RuntimeError((p.stderr or p.stdout)[-600:])
        res = json.load(open(out))
    return {os.path.basename(k): v for k, v in res.items()}


MOVE, ZOOM = 0.06, 0.06  # summed shift (share of width / height) and log scale over the clip that count as motion


def global_motion(path, n=32, side=512):
    """Camera shift and zoom over the clip from a RANSAC similarity fit between consecutive sampled frames.
    pan > 0: the content moves right (the camera pans left); tilt > 0: the content moves down (the camera tilts up);
    zoom > 0: the content grows (zoom in)."""
    import math
    import cv2
    import decord
    vr = decord.VideoReader(path)
    total = len(vr)
    idx = sorted(set(min(total - 1, int(i * (total - 1) / (n - 1))) for i in range(n)))
    gray = []
    for i in idx:
        f = vr[i].asnumpy()
        s = side / max(f.shape[:2])
        if s < 1:
            f = cv2.resize(f, (round(f.shape[1] * s), round(f.shape[0] * s)), interpolation=cv2.INTER_AREA)
        gray.append(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY))
    h, w = gray[0].shape
    pan = tilt = zoom = 0.0
    pairs = 0
    for a, b in zip(gray, gray[1:]):
        p0 = cv2.goodFeaturesToTrack(a, maxCorners=400, qualityLevel=0.01, minDistance=7)
        if p0 is None or len(p0) < 12:
            continue
        p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p0, None, winSize=(21, 21), maxLevel=3)
        g0, g1 = p0[st == 1], p1[st == 1]
        if len(g0) < 12:
            continue
        m, _ = cv2.estimateAffinePartial2D(g0, g1, method=cv2.RANSAC, ransacReprojThreshold=2.0)
        if m is None:
            continue
        cx, cy = w / 2, h / 2  # shift of the frame centre, so a zoom about the centre is not read as a pan
        pan += (m[0, 0] * cx + m[0, 1] * cy + m[0, 2] - cx) / w
        tilt += (m[1, 0] * cx + m[1, 1] * cy + m[1, 2] - cy) / h
        zoom += math.log(math.hypot(m[0, 0], m[1, 0]))
        pairs += 1
    cand = {("zoom_in" if zoom > 0 else "zoom_out"): abs(zoom) / ZOOM,
            ("pan_left" if pan > 0 else "pan_right"): abs(pan) / MOVE,
            ("tilt_up" if tilt > 0 else "tilt_down"): abs(tilt) / MOVE}
    best = max(cand, key=cand.get)
    return {"pan": round(pan, 4), "tilt": round(tilt, 4), "zoom": round(zoom, 4),
            "label": best if cand[best] >= 1 else "static", "pairs": pairs, "pairs_total": len(gray) - 1}


def _worker(list_path, out_path):
    sys.path.insert(0, os.getcwd())
    from vbench2_beta_i2v.camera_motion import CameraPredict
    cam = CameraPredict("cuda", {"repo": COTRACKER, "model": "cotracker2", "source": "local"})
    res = {}
    for v in json.load(open(list_path)):
        r = {}
        try:
            r["cotracker"] = cam.predict(v)
        except Exception as e:  # one unreadable video should not lose the others
            print(f"cotracker failed on {v}: {e}", file=sys.stderr)
        try:
            r["global"] = global_motion(v)
        except Exception as e:
            print(f"global motion failed on {v}: {e}", file=sys.stderr)
        if r:
            res[v] = r
    json.dump(res, open(out_path, "w"))


if __name__ == "__main__":
    _worker(sys.argv[1], sys.argv[2])
