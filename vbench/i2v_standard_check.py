"""Check VBench-I2V standard mode against the official image suite: for a few official prompts, turn the official
16:9 crop into a short video with the camera move the prompt asks for, name it the official way (`prompt-0.mp4`),
and run the three I2V dimensions in vbench_standard mode. Only a handful of the 1,118 prompts get a video, so the
log is full of "required video is not found" warnings; that is expected here.
Usage: python i2v_standard_check.py [out_dir]   (default /tmp/vbench_i2v_std)"""
import os, sys, json, glob, subprocess, cv2
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/vbench_i2v_std"
ROOT = "/opt/VBench"; RATIO = "16-9"; V = f"{OUT}/videos"; os.makedirs(V, exist_ok=True)
info = json.load(open(f"{ROOT}/vbench2_beta_i2v/vbench2_i2v_full_info.json"))
W, H, N = 512, 288, 24
MOVES = {"camera pans left": "pan_left", "camera zooms in": "zoom_in", "camera tilts up": "tilt_up", "camera static": "static"}

def make(entry, move):
    img = cv2.imread(f"{ROOT}/vbench2_beta_i2v/data/crop/{RATIO}/{entry['image_name']}"); h, w = img.shape[:2]
    vw = cv2.VideoWriter(f"{V}/{entry['prompt_en']}-0.mp4", cv2.VideoWriter_fourcc(*"mp4v"), 8, (W, H))
    for t in range(N):
        a = t / (N - 1)
        if move == "pan_left":  cw, ch = int(w * .7), int(h * .7); x, y = int((w - cw) * (1 - a)), (h - ch) // 2
        elif move == "zoom_in": s = 1 - .4 * a; cw, ch = int(w * s), int(h * s); x, y = (w - cw) // 2, (h - ch) // 2
        elif move == "tilt_up": cw, ch = int(w * .7), int(h * .7); x, y = (w - cw) // 2, int((h - ch) * (1 - a))
        else:                   cw, ch = int(w * .95), int(h * .95); x, y = (w - cw) // 2, (h - ch) // 2
        vw.write(cv2.resize(img[y:y + ch, x:x + cw], (W, H), interpolation=cv2.INTER_AREA))
    vw.release()

picked = {"i2v_subject": [e for e in info if "i2v_subject" in e["dimension"]][:3],
          "i2v_background": [e for e in info if "i2v_background" in e["dimension"]][:3],
          "camera_motion": [e for e in info if "camera_motion" in e["dimension"] and any(m in e["prompt_en"] for m in MOVES)][:8]}
for dim, entries in picked.items():
    for e in entries:
        make(e, next((v for k, v in MOVES.items() if k in e["prompt_en"]), "zoom_in"))

fails = 0
for i, dim in enumerate(picked):
    out = f"{OUT}/res_{dim}/"
    r = subprocess.run([sys.executable, "evaluate_i2v.py", "--videos_path", V, "--mode", "vbench_standard", "--ratio", RATIO,
                        "--dimension", dim, "--load_ckpt_from_local", "True", "--output_path", out],
                       cwd=ROOT, env={**os.environ, "CUDA_VISIBLE_DEVICES": str(i % 4)}, capture_output=True, text=True)
    open(f"{OUT}/{dim}.log", "w").write(r.stdout + r.stderr)
    f = glob.glob(f"{out}*_eval_results.json")
    if not f:
        fails += 1; print(f"FAIL {dim} rc={r.returncode} (log: {OUT}/{dim}.log)"); continue
    score, per = json.load(open(f[0]))[dim]
    found = sum(1 for e in json.load(open(glob.glob(f"{out}*_full_info.json")[0])) for _ in e["video_list"])
    print(f"PASS {dim}: {score:.4f}  ({found} official-prompt videos found, {len(picked[dim])} made)")
    if isinstance(per, dict): print("      per camera-motion type:", {k: v for k, v in per.items() if v == v})
print("I2V STANDARD CHECK", "OK" if not fails else f"{fails} FAILED")
