"""Run on the GPU server: the judge's stated reason for every failed "Every frame is sharp ..." item in the pooled runs.
usage: python server_reasons.py RUNS DATASETS_DIR OUT.json"""
import glob, json, os, sys
RUNS, DS, OUT = sys.argv[1:4]
out = {}
for s in ("t2v", "i2v"):
    E = {e["id"]: e for e in json.load(open(os.path.join(DS, f"core_{s}_v2.json")))}
    for f in sorted(glob.glob(os.path.join(RUNS, f"kling-4.0_core_{s}_pool", "judge", "*.json"))):
        if f.endswith("camera.json"):
            continue
        r = json.load(open(f))
        sid = [i["id"] for i in E[r["prompt_id"]]["items"] if i["q"].startswith("Every frame is sharp")][0]
        x = r["items"][sid]
        if x.get("pass") is False:
            out[f"{s}/{r['video']}"] = x.get("why") or ""
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=0)
print(len(out), "failed sharpness items", file=sys.stderr)
