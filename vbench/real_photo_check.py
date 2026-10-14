"""Real-photo check for detection-based dimensions: turn scikit-image's bundled photos into short pan/zoom videos
named after real VBench prompts, then run color + object_class. Proves GRiT detection and the color pipeline work."""
import os, subprocess, json, glob, numpy as np, cv2, skimage.data as sd
OUT = "/tmp/vbench_realcheck"; V = f"{OUT}/videos"; os.makedirs(V, exist_ok=True)
def vid(img, name, n=24):
    img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR); h, w = img.shape[:2]
    vw = cv2.VideoWriter(f"{V}/{name}-0.mp4", cv2.VideoWriter_fourcc(*"mp4v"), 8, (512, 384))
    for t in range(n):
        s = 1.0 - 0.1 * t / n; cw, ch = int(w * s), int(h * s); x = int((w - cw) * t / n / 2); y = int((h - ch) / 2)
        vw.write(cv2.resize(img[y:y + ch, x:x + cw], (512, 384)))
    vw.release()
vid(sd.chelsea(), "an orange cat"); vid(sd.chelsea(), "a cat"); vid(sd.coffee(), "a cup")
for d in ["color", "object_class"]:
    r = subprocess.run(["vbench", "evaluate", "--videos_path", V, "--dimension", d, "--load_ckpt_from_local", "True",
                        "--output_path", f"{OUT}/res_{d}/"], cwd="/opt/VBench", capture_output=True, text=True)
    f = glob.glob(f"{OUT}/res_{d}/*_eval_results.json")
    res = json.load(open(f[0]))[d] if f else None
    print(d, "rc", r.returncode, "overall", res[0] if res else None,
          [(os.path.basename(x["video_path"]), x["video_results"]) for x in (res[1] if res else [])][:5])
    if not f: print(r.stdout[-1500:], r.stderr[-1500:])
