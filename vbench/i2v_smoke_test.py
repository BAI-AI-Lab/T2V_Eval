"""VBench-I2V self-test (custom_input mode, all 9 dimensions) on scikit-image's bundled photos.
Each video is made from a real photo with a known camera move, and the input image is its first frame, so:
  - camera_motion should recognise every move (score 1.0 per video),
  - i2v_subject / i2v_background should be high, except the control whose input image is a different photo.
Usage: python i2v_smoke_test.py [out_dir]   (default /tmp/vbench_i2v_check; I2V_DIMS="a b" to run a subset)"""
import os, sys, json, glob, subprocess, numpy as np, cv2, skimage.data as sd
from concurrent.futures import ThreadPoolExecutor
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/vbench_i2v_check"
V, I = f"{OUT}/videos", f"{OUT}/images"
os.makedirs(V, exist_ok=True); os.makedirs(I, exist_ok=True)
W, H, N = 480, 320, 24

def frames(img, move):
    img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR); h, w = img.shape[:2]
    out = []
    for t in range(N):
        a = t / (N - 1)
        if move == "pan_left":   cw, ch = int(w * .7), int(h * .7); x, y = int((w - cw) * (1 - a)), (h - ch) // 2   # window slides left -> content moves right
        elif move == "zoom_in":  s = 1 - .4 * a; cw, ch = int(w * s), int(h * s); x, y = (w - cw) // 2, (h - ch) // 2
        elif move == "tilt_up":  cw, ch = int(w * .9), int(h * .6); x, y = (w - cw) // 2, int((h - ch) * (1 - a))      # window slides up -> content moves down
        else:                    cw, ch = int(w * .9), int(h * .9); x, y = (w - cw) // 2, (h - ch) // 2
        out.append(cv2.resize(img[y:y + ch, x:x + cw], (W, H), interpolation=cv2.INTER_AREA))
    return out

def make(prompt, img, move, image_override=None):
    fs = frames(img, move)
    vw = cv2.VideoWriter(f"{V}/{prompt}-0.mp4", cv2.VideoWriter_fourcc(*"mp4v"), 8, (W, H))
    [vw.write(f) for f in fs]; vw.release()
    first = frames(image_override, move)[0] if image_override is not None else fs[0]
    cv2.imwrite(f"{I}/{prompt}.png", first)

cat, cup = sd.chelsea(), sd.coffee()
make("a cat resting indoors, camera pans left", cat, "pan_left")
make("a cat resting indoors, camera zooms in", cat, "zoom_in")
make("a cup of coffee on a table, camera tilts up", cup, "tilt_up")
make("a cup of coffee on a table, camera static", cup, "static")
make("control with a different input image, camera pans left", cup, "pan_left", image_override=cat)

DIMS = ["i2v_subject", "i2v_background", "camera_motion", "subject_consistency", "background_consistency",
        "motion_smoothness", "dynamic_degree", "aesthetic_quality", "imaging_quality"]
if os.environ.get("I2V_DIMS"): DIMS = [d for d in DIMS if d in os.environ["I2V_DIMS"].split()]
def run(job):
    i, d = job
    out = f"{OUT}/res_{d}/"
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(i % 4)}
    r = subprocess.run([sys.executable, "evaluate_i2v.py", "--videos_path", V, "--custom_image_folder", I, "--mode", "custom_input",
                        "--dimension", d, "--load_ckpt_from_local", "True", "--output_path", out],
                       cwd="/opt/VBench", env=env, capture_output=True, text=True)
    open(f"{OUT}/{d}.log", "w").write(r.stdout + r.stderr)
    f = glob.glob(f"{out}*_eval_results.json")
    return d, r.returncode, (json.load(open(f[0]))[d] if f else None)

ok = 0
with ThreadPoolExecutor(4) as ex:
    for d, rc, res in ex.map(run, list(enumerate(DIMS))):
        if res is None:
            print(f"FAIL {d} rc={rc} (log: {OUT}/{d}.log)"); continue
        ok += 1
        per = []
        if isinstance(res[1], dict):   # camera_motion reports accuracy per camera-motion type
            res[1] = [{"video_path": f"{k}-0.mp4", "video_results": v} for k, v in res[1].items() if v == v]
        for x in res[1]:
            name = os.path.basename(x["video_path"])[:-6]
            extra = f" predicted={x['predict_type']}" if "predict_type" in x else ""
            per.append(f"      {float(x['video_results']):.4f}  {name}{extra}")
        print(f"PASS {d}: {res[0]:.4f}" if isinstance(res[0], float) else f"PASS {d}: {res[0]}"); print("\n".join(per))
print(f"I2V SELF-TEST {ok}/{len(DIMS)} dimensions ran")
