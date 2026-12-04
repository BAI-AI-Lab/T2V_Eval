"""python server_prep.py <work dir> <MAGI-2 runs dir> <Kling runs dir>

Claude-judge prep (user 2026-12-04: judge MAGI-2 with Claude, plus Kling 4.0's matching videos for a same-judge
comparison). For each video, writes exactly what the DeepSeek judge would be sent, using judge.py itself:
frames/<model>/<pid>/f00.jpg..f15.jpg (judge.sample_frames: 16 frames first to last, long side 768, JPEG q85),
input.jpg for I2V (judge.load_image), and task.json with the per-dimension questions (judge.question) split into
calls that see the prompt (visual, temporal, motion) and calls that do not. Camera: CoTracker + global fit via
judge_tools.camera for MAGI-2; Kling's sample-0 measurements are copied from its pooled run's camera.json."""
import base64, json, os, sys
B = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "batch")
sys.path.insert(0, B)
import judge, judge_tools, suites  # noqa: E402

OUT, SR, KR = sys.argv[1:4]  # work dir, MAGI-2 runs dir, Kling runs dir
CFG = {"frames": 16, "side": 768}
cams = {}
for suite in ("t2v", "i2v"):
    mrun = f"{SR}/magi-2_core_{suite}_v2"
    meta = json.load(open(f"{mrun}/run.json"))
    entries = judge.entries_of(meta)
    tasks = {t["file"]: t for t in suites.tasks(meta["suite"], meta["samples"], meta.get("per_dim"),
                                                meta.get("ratio") or "16-9", meta["full_info"])}
    have = sorted(f for f in os.listdir(f"{mrun}/videos") if f.endswith(".mp4"))
    krun = f"{KR}/kling-4.0_core_{suite}_pool"
    kmeta = json.load(open(f"{krun}/run.json"))
    kent = judge.entries_of(kmeta)
    kcam = judge.read_json(f"{krun}/judge/camera.json") or {}
    todo_cam = []
    for f in have:
        pid = f.split("-")[0]
        e = entries[pid]
        assert judge.items_hash(e) == judge.items_hash(kent[pid]), pid  # same checklist and prompts for both models
        t = tasks[f]
        for model, video in (("magi-2", f"{mrun}/videos/{f}"), ("kling-4.0", f"{krun}/videos/{f}")):
            d = f"{OUT}/frames/{model}/{pid}"
            os.makedirs(d, exist_ok=True)
            frames, seconds = judge.sample_frames(video, CFG["frames"], CFG["side"])
            for k, u in enumerate(frames):
                open(f"{d}/f{k:02d}.jpg", "wb").write(base64.b64decode(u.split(",", 1)[1]))
            img = None
            if t.get("image"):
                img = judge.load_image(t["image"], CFG["side"])
                open(f"{d}/input.jpg", "wb").write(base64.b64decode(img.split(",", 1)[1]))
            prefix = judge.prefix_messages(e, frames, seconds, img)
            texts = [c["text"] for c in prefix[1]["content"] if c["type"] == "text"]
            by_dim = {}
            for it in e["items"]:
                if it["kind"] in ("judge", "event", "count"):
                    by_dim.setdefault(it["dim"], []).append(it)
            calls = []
            for dim, items in by_dim.items():
                judged = [i for i in items if i["kind"] == "judge"]
                events = [i for i in items if i["kind"] == "event"]
                counts = [i for i in items if i["kind"] == "count"]
                q = judge.question(judged, events, image=bool(img), counts=counts,
                                   prompt=e.get("judge_prompt_en") or e["prompt_en"] if dim in judge.PROMPT_DIMS else None)
                calls.append({"dim": dim, "sees_prompt": dim in judge.PROMPT_DIMS, "question": q})
            task = {"model": model, "video": f, "prompt_id": pid, "suite": suite, "seconds": seconds,
                    "system": judge.SYSTEM, "ack": judge.ACK, "user_texts": texts, "image": bool(img),
                    "calls_without_prompt": [c for c in calls if not c["sees_prompt"]],
                    "calls_with_prompt": [c for c in calls if c["sees_prompt"]]}
            json.dump({k: v for k, v in task.items() if k != "calls_with_prompt"}, open(f"{d}/task.json", "w"), indent=1)
            json.dump(task["calls_with_prompt"], open(f"{d}/task_prompt_calls.json", "w"), indent=1)
        cams[f"kling-4.0/{suite}/{f}"] = kcam.get(f)
        todo_cam.append(f)
    got = judge_tools.camera(f"{mrun}/videos", todo_cam, gpus=[2], log=print)
    for f, m in got.items():
        cams[f"magi-2/{suite}/{f}"] = m if isinstance(m, dict) else {"cotracker": m}
json.dump(cams, open(f"{OUT}/camera.json", "w"), indent=1)
print("prepared", sum(1 for _ in os.scandir(f"{OUT}/frames/magi-2")), "magi-2 prompts; cameras", len(cams),
      "missing", [k for k, v in cams.items() if not v])
