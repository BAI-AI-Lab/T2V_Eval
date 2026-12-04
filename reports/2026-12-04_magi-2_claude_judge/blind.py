"""Blind the judge inputs: copy frames/<model>/<pid>/ (from server_prep.py) to blind/v<random>/ without the model
name, and split the 32 folders into 8 groups of one model's videos with distinct prompts, so no Claude judge sees two
videos of the same prompt (a prompt-blind call would otherwise follow a call that showed the prompt).

  python blind.py <work dir>      -> <work dir>/blind/, blind_map.json (kept away from the judges), groups.json
"""
import json, os, random, shutil, sys
W = sys.argv[1]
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
json.dump(mp, open(f"{W}/blind_map.json", "w"), indent=1)
groups = {}
for code, v in mp.items():
    p = v["prompt_id"]
    groups.setdefault((v["model"], p[0], 0 if int(p[1:]) <= (5 if p[0] == "t" else 3) else 1), []).append(code)
gl = [sorted(v, key=lambda c: mp[c]["prompt_id"]) for k, v in sorted(groups.items())]
random.shuffle(gl)
json.dump(gl, open(f"{W}/groups.json", "w"))
print(len(mp), [len(g) for g in gl])
