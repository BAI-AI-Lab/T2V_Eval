"""python server_collect_ds.py <MAGI-2 runs dir> > deepseek_verdicts.json

MAGI-2's DeepSeek verdicts (the evaluation tool's own `t2v_batch.py evaluate`, same judge settings as Kling 4.0's run):
per video, item id -> 1 pass / 0 fail / null, plus the judge status (settings hash, calls, cost). No reasons, no paths."""
import json, os, re, sys
R = sys.argv[1]
out = {"items": {}, "status": {}}
for s in ("t2v", "i2v"):
    d = os.path.join(R, f"magi-2_core_{s}_v2")
    st = json.load(open(os.path.join(d, "judge_status.json")))
    out["status"][s] = {k: st.get(k) for k in ("judge", "settings", "total", "done", "errors", "calls", "cost", "currency", "state")}
    for f in sorted(os.listdir(os.path.join(d, "judge"))):
        if not re.fullmatch(r"[ti]\d\d-\d+\.json", f):
            continue
        r = json.load(open(os.path.join(d, "judge", f)))
        if "items" not in r:
            continue
        out["items"][f"magi-2/{s}/{r['prompt_id']}"] = {k: (None if v.get("pass") is None else int(bool(v["pass"])))
                                                       for k, v in r["items"].items()}
json.dump(out, sys.stdout, indent=1)
