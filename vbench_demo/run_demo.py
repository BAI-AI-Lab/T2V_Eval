"""Evaluate the demo videos (official VBench-I2V prompts, index 0, two models) in vbench_standard mode, 16:9 images.
Usage: python run_demo.py [dims...]"""
import os, sys, json, glob, subprocess, queue
from concurrent.futures import ThreadPoolExecutor
ROOT, DEMO = "/opt/VBench", "/opt/vbench_demo"
MODELS = ["CogVideoX1.5-5B-I2V", "Wan2.2-TI2V-5B"]
DIMS = sys.argv[1:] or ["i2v_subject", "i2v_background", "camera_motion", "subject_consistency", "background_consistency",
                        "motion_smoothness", "dynamic_degree", "aesthetic_quality", "imaging_quality"]
jobs = [(m, d) for d in DIMS for m in MODELS]
gpus = queue.Queue(); [gpus.put(g) for g in range(4)]   # one job per GPU at a time (camera_motion alone can take ~20 GB)
def run(job):
    m, d = job
    out = f"{DEMO}/{m}/results/{d}/"
    if glob.glob(f"{out}*_eval_results.json"): return m, d, 0
    g = gpus.get()
    try: return _run(m, d, out, g)
    finally: gpus.put(g)
def _run(m, d, out, g):
    r = subprocess.run([sys.executable, "evaluate_i2v.py", "--videos_path", f"{DEMO}/{m}/videos", "--mode", "vbench_standard", "--ratio", "16-9",
                        "--dimension", d, "--load_ckpt_from_local", "True", "--output_path", out],
                       cwd=ROOT, env={**os.environ, "CUDA_VISIBLE_DEVICES": str(g)}, capture_output=True, text=True)
    os.makedirs(out, exist_ok=True); open(f"{out}/run.log", "w").write(r.stdout + r.stderr)
    return m, d, r.returncode
with ThreadPoolExecutor(4) as ex:
    for m, d, rc in ex.map(run, jobs):
        if rc: print("FAIL", m, d, "rc", rc)
rows = {}
for m in MODELS:
    for d in DIMS:
        f = glob.glob(f"{DEMO}/{m}/results/{d}/*_eval_results.json")
        rows.setdefault(d, {})[m] = json.load(open(f[0]))[d] if f else None
print(f"{'dimension':24s}" + "".join(f"{m:>22s}" for m in MODELS))
for d in DIMS:
    cells = []
    for m in MODELS:
        v = rows[d][m]; cells.append(f"{v[0]:22.4f}" if v else f"{'FAILED':>22s}")
    print(f"{d:24s}" + "".join(cells))
for d in DIMS:
    for m in MODELS:
        v = rows[d][m]
        if not v: continue
        if isinstance(v[1], dict): print(f"\n{d} {m}: per camera-motion type", {k: x for k, x in v[1].items() if x == x})
        else:
            print(f"\n{d} {m}:")
            for x in v[1]: print(f"   {float(x['video_results']):8.4f}  {os.path.basename(x['video_path'])}")
json.dump(rows, open(f"{DEMO}/summary.json", "w"), indent=1)
