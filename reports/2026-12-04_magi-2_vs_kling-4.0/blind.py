"""Blind the judge inputs: copy frames/<model>/<pid>/ (from server_prep.py) to blind/<code>/ without the model name.

  python blind.py <work dir>            pass A: 8 groups of one model's videos with distinct prompts -> blind/v<code>/
  python blind.py <work dir> crossed    pass B: 8 groups of 2 MAGI-2 + 2 Kling 4.0 videos of 4 distinct prompts,
                                        new codes, and the clip length (a weak model fingerprint) dropped -> blind2/w<code>/

No Claude judge sees two videos of the same prompt (a prompt-blind call would otherwise follow a call that showed the
prompt). The maps (code -> model, prompt) and groups go to <work dir>/../cj_private/, away from the judges' folders.
"""
import json, os, random, shutil, sys
W = sys.argv[1]
CROSSED = len(sys.argv) > 2 and sys.argv[2] == "crossed"
PRIV = os.path.join(W, "..", "cj_private")
os.makedirs(PRIV, exist_ok=True)
if CROSSED:  # pass B (seed and layout as run on 2026-12-04)
    random.seed(20261205)
    used = set(json.load(open(f"{PRIV}/blind_map.json")))
    T = [f"t{i:02d}" for i in range(1, 11)]
    I = [f"i{i:02d}" for i in range(1, 7)]
    groups = [[("magi-2", T[2 * k]), ("magi-2", T[2 * k + 1]), ("kling-4.0", T[(2 * k + 2) % 10]),
               ("kling-4.0", T[(2 * k + 3) % 10])] for k in range(5)]
    groups += [[("magi-2", I[2 * k]), ("magi-2", I[2 * k + 1]), ("kling-4.0", I[(2 * k + 2) % 6]),
                ("kling-4.0", I[(2 * k + 3) % 6])] for k in range(3)]
    codes = random.sample([c for c in range(100, 1000) if f"v{c}" not in used], 32)
    mp, gl, n = {}, [], 0
    for g in groups:
        random.shuffle(g)
        names = []
        for m, p in g:
            code = f"w{codes[n]}"
            n += 1
            d = f"{W}/blind2/{code}"
            os.makedirs(d, exist_ok=True)
            for f in os.listdir(f"{W}/frames/{m}/{p}"):
                src = f"{W}/frames/{m}/{p}/{f}"
                if f == "task.json":
                    t = json.load(open(src))
                    for k in ("model", "video", "seconds"):
                        t.pop(k, None)
                    json.dump(t, open(f"{d}/task.json", "w"), indent=1)
                else:
                    shutil.copy(src, f"{d}/{f}")
            mp[code] = {"model": m, "prompt_id": p}
            names.append(code)
        gl.append(names)
    json.dump(mp, open(f"{PRIV}/blind2_map.json", "w"), indent=1)
    json.dump(gl, open(f"{PRIV}/groups2.json", "w"))
    print(len(mp), [len(g) for g in gl])
    sys.exit(0)
random.seed(20261204)
items = [(m, p) for m in ("magi-2", "kling-4.0") for p in sorted(os.listdir(f"{W}/frames/{m}"))]
codes = random.sample(range(100, 1000), len(items))
mp = {}
for (m, p), c in zip(items, codes):
    d = f"{W}/blind/v{c}"
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(f"{W}/frames/{m}/{p}"):
        src = f"{W}/frames/{m}/{p}/{f}"
        if f == "task.json":
            t = json.load(open(src))
            for k in ("model", "video"):
                t.pop(k, None)
            json.dump(t, open(f"{d}/task.json", "w"), indent=1)
        else:
            shutil.copy(src, f"{d}/{f}")
    mp[f"v{c}"] = {"model": m, "prompt_id": p}
json.dump(mp, open(f"{PRIV}/blind_map.json", "w"), indent=1)
groups = {}
for code, v in mp.items():
    p = v["prompt_id"]
    groups.setdefault((v["model"], p[0], 0 if int(p[1:]) <= (5 if p[0] == "t" else 3) else 1), []).append(code)
gl = [sorted(v, key=lambda c: mp[c]["prompt_id"]) for k, v in sorted(groups.items())]
random.shuffle(gl)
json.dump(gl, open(f"{PRIV}/groups.json", "w"))
print(len(mp), [len(g) for g in gl])
