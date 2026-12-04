"""python server_finish.py <work dir> <MAGI-2 runs dir> <Kling runs dir>

Score the Claude judge's replies with judge.py's own logic: judge.judge_video with a client that returns the saved
reply of each (prompt, dimension) call, then order items from the event frames and camera items from camera.json.
Writes results/<model>/<suite>/<pid>-0.json (same item records as a DeepSeek run) and results/summary.json."""
import json, os, sys
B = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "batch")
sys.path.insert(0, B)
import judge, suites  # noqa: E402

OUT, SR, KR = sys.argv[1:4]  # work dir, MAGI-2 runs dir, Kling runs dir
cams = json.load(open(f"{OUT}/camera.json"))


class Replies:
    """Stands in for judge.Client: each call gets the reply the Claude judge wrote for that dimension."""
    def __init__(self, d):
        self.d = d
        self.used = []

    def ask(self, messages, ledger, tag):
        dim = tag.split()[1]
        p = f"{self.d}/{dim}.json"
        text = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        self.used.append(dim)
        return text, {"t": None, "sec": None, "usage": None, "finish": "stop", "cost": 0.0}


summary, problems = {}, []
for suite in ("t2v", "i2v"):
    mrun = f"{SR}/magi-2_core_{suite}_v2"
    meta = json.load(open(f"{mrun}/run.json"))
    entries = judge.entries_of(meta)
    tasks = {t["file"]: t for t in suites.tasks(meta["suite"], meta["samples"], meta.get("per_dim"),
                                                meta.get("ratio") or "16-9", meta["full_info"])}
    for f in sorted(os.listdir(f"{mrun}/videos")):
        if not f.endswith(".mp4"):
            continue
        pid = f.split("-")[0]
        e = entries[pid]
        for model, video in (("magi-2", f"{mrun}/videos/{f}"), ("kling-4.0", f"{KR}/kling-4.0_core_{suite}_pool/videos/{f}")):
            client = Replies(f"{OUT}/replies/{model}/{pid}")
            r = judge.judge_video(client, e, video, tasks[f].get("image"), {"frames": 16, "side": 768, "votes": 1},
                                  lambda rec: None)
            judge.order_items(e, r["items"])
            judge.camera_items(e, r["items"], cams.get(f"{model}/{suite}/{f}"))
            bad = sorted(k for k, v in r["items"].items() if v.get("error") or v.get("pass") is None)
            if bad or len(client.used) != len(set(client.used)):
                problems.append(f"{model} {pid}: unscorable {bad}, retried {len(client.used) - len(set(client.used))}")
            os.makedirs(f"{OUT}/results/{model}/{suite}", exist_ok=True)
            json.dump({"video": f, "prompt_id": pid, "items": r["items"]},
                      open(f"{OUT}/results/{model}/{suite}/{f[:-4]}.json", "w"), indent=1, ensure_ascii=False)
            summary[f"{model}/{suite}/{pid}"] = {k: (None if v.get("pass") is None else int(bool(v["pass"])))
                                                 for k, v in r["items"].items()}
json.dump({"items": summary, "problems": problems}, open(f"{OUT}/results/summary.json", "w"), indent=1)
print(len(summary), "videos scored;", "problems:", problems or "none")
