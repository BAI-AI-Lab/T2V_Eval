#!/usr/bin/env python3
"""VBench install smoke test: synthesize one short video per dimension (named after a real VBench prompt),
then run `vbench evaluate` (standard mode, local checkpoints) on every dimension, one GPU each in parallel.
Scores are meaningless (synthetic video); this only proves every model loads and runs."""
import json, os, subprocess, sys, time
import numpy as np, cv2

ROOT = "/opt/VBench"; OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/vbench_smoke"
DIMS = ['subject_consistency', 'background_consistency', 'temporal_flickering', 'motion_smoothness', 'dynamic_degree',
        'aesthetic_quality', 'imaging_quality', 'object_class', 'multiple_objects', 'human_action', 'color',
        'spatial_relationship', 'scene', 'temporal_style', 'appearance_style', 'overall_consistency']
if os.environ.get("SMOKE_DIMS"): DIMS = os.environ["SMOKE_DIMS"].split(",")
info = json.load(open(f"{ROOT}/vbench/VBench_full_info.json"))
vids = f"{OUT}/videos"; os.makedirs(vids, exist_ok=True)

def make_video(path, seed):
    rng = np.random.default_rng(seed); W, H, N = 512, 320, 32
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 8, (W, H))
    base = np.zeros((H, W, 3), np.uint8); base[:] = rng.integers(40, 200, 3)
    for t in range(N):
        f = base.copy()
        cx, cy = int(60 + t * (W - 120) / N), int(H / 2 + 60 * np.sin(t / 5))
        cv2.circle(f, (cx, cy), 40, tuple(int(c) for c in rng.integers(0, 255, 3)), -1)
        cv2.rectangle(f, (W - 150, 40), (W - 60, 130), (30, 30, 220), -1)
        vw.write(f)
    vw.release()

chosen = {}
for d in DIMS:
    p = next(e["prompt_en"] for e in info if d in e["dimension"])
    chosen[d] = p
    path = f"{vids}/{p}-0.mp4"
    if not os.path.exists(path): make_video(path, len(chosen))
print(json.dumps(chosen, indent=1, ensure_ascii=False))

procs = {}
for i, d in enumerate(DIMS):
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(i % 4))
    log = open(f"{OUT}/{d}.log", "w")
    procs[d] = (subprocess.Popen(["vbench", "evaluate", "--videos_path", vids, "--dimension", d,
                                  "--load_ckpt_from_local", "True", "--output_path", f"{OUT}/results/{d}/"],
                                 cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT), log)
    if i % 4 == 3:  # 4 at a time (one per GPU)
        for dd in DIMS[i - 3:i + 1]: procs[dd][0].wait()
for d, (p, log) in procs.items(): p.wait(); log.close()

ok = 0
for d in DIMS:
    rdir = f"{OUT}/results/{d}"
    res = [f for f in os.listdir(rdir) if f.endswith("_eval_results.json")] if os.path.isdir(rdir) else []
    score = None
    for f in res:
        try: score = json.load(open(f"{rdir}/{f}"))[d][0]
        except Exception: pass
    status = "PASS" if procs[d][0].returncode == 0 and score is not None else "FAIL"
    ok += status == "PASS"
    print(f"{status:4s} {d:24s} rc={procs[d][0].returncode} score={score}")
print(f"SMOKE {ok}/{len(DIMS)} dimensions passed; logs in {OUT}/<dimension>.log")
