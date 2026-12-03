"""paper_data.json for the Kling 4.0 core report: ids, item outcomes, usage and timings, no prompt or item text.

  python collect.py <paper dir>      reads data/paper_raw.json.gz, data/kling_tasks.json and data/sharp_reasons.json
                                     (made on the server by server_collect.py, server_tasks.py and server_reasons.py)
                                     and the checklists in batch/datasets/

The text of prompts and items stays in batch/datasets/ (already public); this file keeps only ids.
"""
import gzip
import json
import os
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, "..", ".."))
RAW = json.load(gzip.open(os.path.join(ROOT, "data", "paper_raw.json.gz"), "rt", encoding="utf-8"))
TASKS = json.load(open(os.path.join(ROOT, "data", "kling_tasks.json")))
# the judge's reason for each failed "Every frame is sharp ..." item (server_reasons.py)
REASONS = json.load(open(os.path.join(ROOT, "data", "sharp_reasons.json"), encoding="utf-8"))

out = {"suites": {}, "kling_tasks": {}}
for suite, x in RAW["suites"].items():
    entries = json.load(open(os.path.join(REPO, "batch", "datasets", f"core_{suite}_v2.json"), encoding="utf-8"))
    prompts = [{"id": e["id"], "dims": e["dimension"], "camera": e["camera"], "style": e["style"],
                "motion_level": e["motion_level"], "events_ordered": e["events_ordered"],
                "image_type": e.get("image_type"),
                "items": [{"id": i["id"], "dim": i["dim"], "kind": i["kind"], "source": i["source"],
                           "camera": i.get("camera")} for i in e["items"]]} for e in entries]
    rep = x["report"]
    report = {"overall": rep["overall"], "overall_ci": rep["overall_ci"], "overall_keys": rep["overall_keys"],
              "dimensions": [{k: d[k] for k in ("dimension", "score", "ci", "prompts", "videos_evaluated",
                                                "videos_expected")} for d in rep["dimensions"]],
              "top_fails": [{k: f[k] for k in ("item", "prompt", "dim", "kind", "fail_rate", "videos")}
                            for f in rep["top_fails"]],
              "per_prompt": [{"id": p["id"], "videos": p["videos"], "dims": p["dims"]} for p in rep["per_prompt"]],
              "correlations": rep["correlations"], "stale_results": rep["stale_results"]}
    vids = []
    for v in x["videos"]:
        t = TASKS["tasks"].get(f"{suite}/{v['v']}") or {}
        vids.append({"v": v["v"], "p": v["p"], "s": v["s"], "ver": v["ver"], "items": v["items"],
                     "skipped": v["skipped"], "errors": v["errors"], "cam": v["cam"], "bytes": v["bytes"],
                     "frames": v["cut"]["frames"], "fps": v["cut"]["fps"], "spikes": v["cut"]["spikes"],
                     "calls": v["calls"],
                     "kling": {"sec": (t["update"] - t["create"]) / 1000 if t.get("update") and t.get("create") else None,
                               "units": t.get("units"), "out_s": t.get("out_s"), "status": t.get("status")}})
    out["suites"][suite] = {"prompts": prompts, "videos": vids, "report": report, "judge": x["status"],
                            "sharp_fail_reasons": {k.split("/", 1)[1]: w for k, w in sorted(REASONS.items())
                                                   if k.startswith(suite + "/")}}
out["kling_tasks"] = {"missing_job": TASKS["missing_job"], "not_returned": TASKS["not_returned"]}
json.dump(out, open(os.path.join(ROOT, "paper_data.json"), "w"), ensure_ascii=False, indent=1)
print(os.path.join(ROOT, "paper_data.json"))
