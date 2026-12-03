"""Run on the GPU server: Kling's own task records (create/update time, billing) for the 120 pooled videos.
Free GET /tasks?task_ids=...; prints nothing secret. usage: KLING_API_KEY=... python server_tasks.py RUNS OUT.json"""
import json, os, sys, urllib.request
RUNS, OUT = sys.argv[1], sys.argv[2]
SRC = {"t2v": ("kling-4.0_core_t2v_v2", "kling-4.0_core_t2v"), "i2v": ("kling-4.0_core_i2v_v2", "kling-4.0_core_i2v")}
def gen_jobs(run):
    out = {}
    p = os.path.join(RUNS, run, "manifest.jsonl")
    for line in open(p, errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("event") == "generated" and e.get("job_id"):
            out[e["file"]] = e["job_id"]
    return out
probe = gen_jobs("kling-4.0_v2probe")
want = {}
for s, (v2, v1) in SRC.items():
    j2, j1 = gen_jobs(v2), gen_jobs(v1)
    for n in range(1, 21):
        p = f"{s[0]}{n:02d}"
        for k in (0, 1):
            want[f"{s}/{p}-{k}.mp4"] = j2.get(f"{p}-{k}.mp4") or probe.get(f"{p}-{k}.mp4")
        want[f"{s}/{p}-2.mp4"] = j1.get(f"{p}-0.mp4")
missing = [k for k, v in want.items() if not v]
ids = sorted({v for v in want.values() if v})
rec = {}
import time
for i in range(0, len(ids), 5):
    q = ",".join(ids[i:i + 5])
    r = urllib.request.Request(f"https://api-beijing.klingai.com/tasks?task_ids={q}",
                               headers={"Authorization": "Bearer " + os.environ["KLING_API_KEY"]})
    for attempt in range(8):
        try:
            d = json.load(urllib.request.urlopen(r, timeout=90))
            break
        except Exception as e:  # lossy link: retry the free GET
            print("retry", i, type(e).__name__, file=sys.stderr)
            time.sleep(5)
    else:
        continue
    for t in d.get("data") or []:
        rec[t["id"]] = {"create": t.get("create_time"), "update": t.get("update_time"), "status": t.get("status"),
                        "units": sum(float(b.get("amount") or 0) for b in t.get("billing") or []),
                        "out_s": (t.get("usage") or {}).get("output_duration"),
                        "dur": [(o.get("duration")) for o in t.get("outputs") or []]}
out = {k: rec.get(v) for k, v in want.items()}
json.dump({"tasks": out, "missing_job": missing, "not_returned": [k for k, v in out.items() if v is None]}, open(OUT, "w"))
print(len(ids), "jobs;", len(rec), "records; missing job ids", missing, file=sys.stderr)
