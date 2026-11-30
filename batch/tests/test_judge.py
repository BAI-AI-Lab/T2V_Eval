"""Checks for the core prompt sets and the judge pipeline, with a scripted judge (no network, no GPU, no VBench).
Run: python batch/tests/test_judge.py"""
import json
import os
import random
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "datasets"))
sys.path.insert(0, os.path.join(HERE, ".."))
import make_core  # noqa: E402
import suites  # noqa: E402
import judge  # noqa: E402
import judge_report
import judge_tools  # noqa: E402
import stats  # noqa: E402


def check_sets():
    files = make_core.build()
    for name, text in files.items():
        assert open(os.path.join(HERE, "..", "datasets", name), encoding="utf-8").read() == text, \
            f"{name} is out of date: run python batch/datasets/make_core.py"
    for name, suite, dims in (("core_t2v_v1", "t2v", make_core.DIMS_T2V), ("core_i2v_v1", "i2v", make_core.DIMS_I2V),
                              ("core_t2v_v2", "t2v", make_core.DIMS_T2V), ("core_i2v_v2", "i2v", make_core.DIMS_I2V)):
        path = suites.PROMPT_SETS[name]
        entries = json.load(open(path, encoding="utf-8"))
        assert len(entries) == 20 and suites.is_judged(path) and suites.suite_of_prompts(path) == suite
        assert suites.dims_of(suite, path) == dims, suites.dims_of(suite, path)
        ids = [i["id"] for e in entries for i in e["items"]]
        assert len(ids) == len(set(ids)), "item ids must be unique"
        for e in entries:
            assert len(e["dimension"]) >= make_core.MIN_DIMS_PER_PROMPT
            assert sum(i["kind"] == "camera" for i in e["items"]) == 1
            assert all(i["dim"] in e["dimension"] for i in e["items"])
            assert all(i["q"] and i["zh"] for i in e["items"])
            if suite == "i2v":
                assert e["image_name"].endswith(".jpg")
        t = suites.tasks(suite, 2, full_info=path)
        assert len(t) == 40 and t[0]["file"] == f"{entries[0]['id']}-0.mp4" and t[0]["prompt_id"] == entries[0]["id"]
        exp = suites.expected_per_dim(suite, 2, full_info=path)
        assert set(exp) == set(dims) and len(exp["visual"]) == 40
    for suite in ("t2v", "i2v"):  # v2 only adds the one-shot sentence; checklists, ids and images stay the same
        a = json.load(open(suites.PROMPT_SETS[f"core_{suite}_v1"], encoding="utf-8"))
        b = json.load(open(suites.PROMPT_SETS[f"core_{suite}_v2"], encoding="utf-8"))
        blank = {"prompt_en": None, "prompt_zh": None, "judge_prompt_en": None}
        assert [{**e, **blank} for e in a] == [{**e, **blank} for e in b]
        assert all(y["prompt_en"] == f"{x['prompt_en']} {make_core.ONE_SHOT[0]}" and
                   y["prompt_zh"] == x["prompt_zh"] + make_core.ONE_SHOT[1] and
                   y["judge_prompt_en"] == x["prompt_en"] for x, y in zip(a, b))
    # the VBench lists keep their old file names
    assert not suites.is_judged(suites.PROMPT_SETS["composite_v1"])


def check_helpers():
    assert judge.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert judge.parse_json('text before {"answers": []} after') == {"answers": []}
    try:
        judge.parse_json("no json here")
        raise AssertionError("should fail")
    except ValueError:
        pass
    cfg = {"price_per_mtok": {"input": 0.3, "cache_hit": 0.006, "output": 1.2},
           "offpeak_price_per_mtok": {"input": 0.15, "cache_hit": 0.003, "output": 0.6}, "peak_hours_utc": [[1, 4], [6, 10]]}
    u = {"prompt_tokens": 4000, "prompt_cache_hit_tokens": 3500, "completion_tokens": 1000}
    import datetime
    monday_peak = datetime.datetime(2026, 11, 23, 2, 30, tzinfo=datetime.timezone.utc).timestamp()
    saturday = monday_peak + 5 * 86400
    peak, off = judge.call_cost(u, monday_peak, cfg), judge.call_cost(u, saturday, cfg)
    assert abs(peak - (500 * 0.3 + 3500 * 0.006 + 1000 * 1.2) / 1e6) < 1e-12, peak
    assert abs(off - peak / 2) < 1e-12, (peak, off)
    cp = judge.camera_pass
    assert cp("static", {"cotracker": ["tilt_down", "pan_left"], "global": {"label": "static"}})  # water, static camera
    assert not cp("static", {"cotracker": ["static"], "global": {"label": "pan_left"}})
    assert cp("static", ["None"]) and not cp("static", ["pan_left"])  # CoTracker only (older camera.json)
    assert cp("tilt_up", {"cotracker": ["tilt_up", "pan_left"], "global": {"label": "pan_left"}})
    assert cp("zoom_in", {"cotracker": ["None"], "global": {"label": "zoom_in"}})
    assert not cp("zoom_out", {"cotracker": ["pan_left"], "global": {"label": "pan_left"}})
    # CoTracker alone does not pass a movement the global fit calls static (it reports pan_left on almost anything)
    still = {"label": "static", "pan": 0.002, "tilt": 0.001, "zoom": 0.0, "pairs": 31, "pairs_total": 31}
    assert not cp("pan_left", {"cotracker": ["tilt_down", "pan_left"], "global": still})
    assert cp("tilt_up", {"cotracker": ["tilt_up"], "global": {**still, "tilt": 0.045}})  # slow tilt under the threshold
    assert cp("pan_left", {"cotracker": ["pan_left"], "global": {**still, "pairs": 5}})  # too few pairs to be sure
    assert cp("pan_left", {"cotracker": ["pan_left"], "global": {"label": "static"}})  # no numbers: not sure
    assert cp("pan_left", {"cotracker": ["pan_left"]})  # no global fit: CoTracker decides
    # frames: the first and the last frame are always shown
    assert judge.frame_indices(241, 16)[0] == 0 and judge.frame_indices(241, 16)[-1] == 240
    assert len(judge.frame_indices(241, 16)) == 16 and judge.frame_indices(1, 16) == [0]
    # event order: a later event seen earlier fails the order item
    entry = {"items": [{"id": "e1", "kind": "event"}, {"id": "e2", "kind": "event"}, {"id": "o", "kind": "order"}]}
    res = {"e1": {"pass": True, "first_frame": 9}, "e2": {"pass": True, "first_frame": 3}}
    judge.order_items(entry, res)
    assert res["o"]["pass"] is False
    res = {"e1": {"pass": True, "first_frame": 3}, "e2": {"pass": True, "first_frame": 3}}
    judge.order_items(entry, res)
    assert res["o"]["pass"] is True
    q = judge.question([{"id": "x.01", "q": "A cat."}], [{"id": "x.02", "q": "It jumps."}])
    assert "x.01" in q and "x.02" in q and '"events"' in q and '"answers"' in q


class ScriptedClient:
    """Answers every call like a judge would; `bad` decides which items fail. Records the calls."""

    def __init__(self, bad, fail_first_parse=False, expected=None):
        self.bad, self.calls, self.fail_first_parse, self.expected = bad, [], fail_first_parse, expected or {}

    def ask(self, messages, ledger, tag):
        q = messages[-1]["content"]
        ids = [line.split(":")[0][2:] for line in q.splitlines() if line.startswith("- ")]
        events_part = q.split("For each event")[1].split("For each count")[0] if "For each event" in q else ""
        counts_part = q.split("For each count")[1] if "For each count" in q else ""
        answers, events, counts = [], [], []
        for k, i in enumerate(ids):
            if i in counts_part:
                counts.append({"id": i, "count": self.expected.get(i, 1) + (1 if self.bad(i) else 0), "why": "counted"})
            elif i in events_part:
                events.append({"id": i, "first_frame": -1 if self.bad(i) else 1 + len(events), "why": "seen"})
            else:
                answers.append({"id": i, "answer": "no" if self.bad(i) else "yes", "frames": [0], "why": "ok"})
        text = json.dumps({"answers": answers, "events": events, "counts": counts})
        if self.fail_first_parse and len(self.calls) == 0:
            text = "sorry"
        usage = {"prompt_tokens": 4000, "prompt_cache_hit_tokens": 3584 if self.calls else 0, "completion_tokens": 300}
        rec = {"t": 0.0, "tag": tag, "sec": 0.1, "usage": usage, "finish": "stop", "cost": 0.001}
        ledger(rec)
        self.calls.append((tag, messages))
        return text, rec


def make_run(root, name, prompts, samples, suite):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "videos"))
    os.makedirs(os.path.join(d, "logs"))
    path = suites.PROMPT_SETS[prompts]
    meta = {"run": name, "model": "fake", "suite": suite, "samples": samples, "per_dim": None,
            "ratio": "16-9" if suite == "i2v" else None, "full_info": path, "scorer": "judge", "judge": None,
            "created": "2026-11-25 00:00:00", "standard": False, "nonstandard_reasons": []}
    json.dump(meta, open(os.path.join(d, "run.json"), "w"))
    for t in suites.tasks(suite, samples, full_info=path):
        open(os.path.join(d, "videos", t["file"]), "wb").write(b"\0")
    return d


def check_pipeline():
    root = tempfile.mkdtemp(prefix="t2v_judge_test_")
    cfg_path = os.path.join(root, "fake-judge.json")
    json.dump({"model": "fake", "base_url": "http://127.0.0.1:1", "concurrency": 3, "votes": 1,
               "price_per_mtok": {"input": 0.3, "cache_hit": 0.006, "output": 1.2}}, open(cfg_path, "w"))
    judge.sample_frames = lambda path, n, side: (["data:image/jpeg;base64,AAAA"] * n, 5.0)
    judge.load_image = lambda path, side: "data:image/jpeg;base64,BBBB"
    real_client = judge.Client
    try:
        # A: every item passes. B: every structure item and every second event fails.
        clients = {}

        def factory(bad):
            def make(cfg, log=print):
                clients["last"] = ScriptedClient(bad, expected=expected)
                return clients["last"]
            return make

        entries = {e["id"]: e for e in json.load(open(suites.PROMPT_SETS["core_t2v_v1"], encoding="utf-8"))}
        item = {i["id"]: i for e in entries.values() for i in e["items"]}
        expected = {k: v["expected"] for k, v in item.items() if v["kind"] == "count"}
        assert len(expected) == 5, expected
        bad_b = lambda i: item[i]["dim"] == "structure" or item[i]["kind"] == "count" or (item[i]["kind"] == "event" and i.endswith(("2", "4", "6", "8"))) \
            or (item[i]["dim"] == "physics" and int(i[1:3]) % 2 == 1)  # noqa: E731

        a = make_run(root, "A", "core_t2v_v1", 2, "t2v")
        b = make_run(root, "B", "core_t2v_v1", 2, "t2v")
        sha = judge.file_hash(os.path.join(a, "videos", "t01-0.mp4"))  # every fake video has the same bytes
        cams = {t["file"]: {"cotracker": [entries[t["prompt_id"]]["camera"]], "sha1": sha}
                for t in suites.tasks("t2v", 2, full_info=suites.PROMPT_SETS["core_t2v_v1"])}
        for d in (a, b):
            os.makedirs(os.path.join(d, "judge"), exist_ok=True)
            json.dump(cams, open(os.path.join(d, "judge", "camera.json"), "w"))
        judge.Client = factory(lambda i: False)
        assert judge.evaluate(a, cfg_path, log=lambda m: None, camera=False) == 0
        n_calls_a = len(clients["last"].calls)
        # one call per judged dimension per video: 40 videos x 9 dims (camera_style: only style prompts have judge items)
        per_video = [len({i["dim"] for i in e["items"] if i["kind"] in ("judge", "event")}) for e in entries.values()]
        assert n_calls_a == 2 * sum(per_video), (n_calls_a, 2 * sum(per_video))
        # the frames are a shared prefix: every call of a video starts with the same 3 messages
        by_video = {}
        for tag, msgs in clients["last"].calls:
            by_video.setdefault(tag.split()[0], []).append(json.dumps(msgs[:3]))
        assert all(len(set(v)) <= 2 for v in by_video.values())  # 2 samples per prompt share the prompt id tag
        judge.Client = factory(bad_b)
        assert judge.evaluate(b, cfg_path, log=lambda m: None, camera=False) == 0
        # v2: the judge is shown the v1 prompt, without the appended "no cuts" sentence
        v = make_run(root, "V2", "core_t2v_v2", 1, "t2v")
        os.makedirs(os.path.join(v, "judge"), exist_ok=True)
        json.dump({f: c for f, c in cams.items() if f.endswith("-0.mp4")}, open(os.path.join(v, "judge", "camera.json"), "w"))
        judge.Client = factory(lambda i: False)
        assert judge.evaluate(v, cfg_path, log=lambda m: None, camera=False) == 0
        sent = json.dumps([m for _, msgs in clients["last"].calls for m in msgs], ensure_ascii=False)
        assert make_core.ONE_SHOT[0] not in sent and entries["t02"]["prompt_en"] in sent

        ra, rb = judge_report.build(a), judge_report.build(b)
        sa = {r["dimension"]: r["score"] for r in ra["dimensions"]}
        sb = {r["dimension"]: r["score"] for r in rb["dimensions"]}
        assert all(abs(v - 1.0) < 1e-9 for v in sa.values()), sa
        assert sb["structure"] == 0.0 and sb["action"] < 1.0 and sb["visual"] == 1.0 and 0 < sb["physics"] < 1, sb
        assert ra["overall"]["total"] == 1.0 and rb["overall"]["quality"] < 1.0
        assert ra["judge"]["calls"] == n_calls_a and ra["judge"]["state"] == "done"
        assert all(r["videos_evaluated"] == r["videos_expected"] for r in ra["dimensions"])
        assert rb["top_fails"] and rb["top_fails"][0]["fail_rate"] == 1.0
        assert rb["correlations"] and all(-1 <= v <= 1 for v in rb["correlations"].values())
        md = judge_report.write(b)
        assert "结构保真" in md and "↑" in md and "最常不通过" in md and "相关系数" in md
        # a wrong count fails its item: t09 asks for 3 penguins and B's judge saw 4
        res9 = json.load(open(os.path.join(b, "judge", "t09-0.json")))
        cnt = [i for i in entries["t09"]["items"] if i["kind"] == "count"][0]["id"]
        assert res9["items"][cnt] == {**res9["items"][cnt], "pass": False, "count": 4, "expected": 3}
        resa = json.load(open(os.path.join(a, "judge", "t09-0.json")))
        assert resa["items"][cnt]["pass"] is True
        # an event that never happens also breaks the order item of that prompt
        res = json.load(open(os.path.join(b, "judge", "t03-0.json")))
        order = [i for i in entries["t03"]["items"] if i["kind"] == "order"][0]["id"]
        assert res["items"][order]["pass"] is False
        # comparison: B is lower on structure with an interval below 0
        c = judge_report.compare(a, b)
        assert c["dims"]["structure"]["diff"] == -1.0 and c["dims"]["structure"]["ci"][1] < 0
        assert c["dims"]["visual"]["diff"] == 0.0
        assert "B − A" in judge_report.compare_markdown(c)

        # rerun: nothing is asked again
        judge.Client = factory(lambda i: False)
        assert judge.evaluate(a, cfg_path, log=lambda m: None, camera=False) == 0
        assert len(clients["last"].calls) == 0
        # a reply that is not JSON is asked once more
        c2 = make_run(root, "C", "core_i2v_v1", 1, "i2v")
        judge.Client = lambda cfg, log=print: clients.setdefault("c", ScriptedClient(lambda i: False, fail_first_parse=True,
                                                                                    expected=expected))
        assert judge.evaluate(c2, cfg_path, log=lambda m: None, camera=False) == 0
        assert all("BBBB" in json.dumps(msgs) for _, msgs in clients["c"].calls)  # the input image is in every call
        rc = judge_report.build(c2)
        cam = [r for r in rc["dimensions"] if r["dimension"] == "camera_style"][0]
        assert cam["score"] is None  # I2V has no style items and the camera tool did not run
        assert any("镜头测量工具没有跑" in x for x in rc["nonstandard_reasons"])
        assert {r["dimension"]: r["score"] for r in rc["dimensions"]}["subject_fidelity"] == 1.0
    finally:
        judge.Client = real_client
        shutil.rmtree(root, ignore_errors=True)


class BreakingClient(ScriptedClient):
    """Answers `ok` calls, then raises `error` on every call (a judge that goes down halfway)."""

    def __init__(self, ok, error, expected):
        super().__init__(lambda i: False, expected=expected)
        import threading
        self.ok, self.error, self.lock, self.n = ok, error, threading.Lock(), 0

    def ask(self, messages, ledger, tag):
        with self.lock:
            self.n += 1
            if self.n > self.ok:
                raise self.error
        return super().ask(messages, ledger, tag)


def check_resume():
    """A judge run that stops halfway resumes with only the calls it is missing, and survives damaged files."""
    root = tempfile.mkdtemp(prefix="t2v_judge_resume_")
    cfg_path = os.path.join(root, "fake-judge.json")
    json.dump({"model": "fake", "base_url": "http://127.0.0.1:1", "concurrency": 3, "votes": 1,
               "price_per_mtok": {"input": 0.3, "cache_hit": 0.006, "output": 1.2}}, open(cfg_path, "w"))
    judge.sample_frames = lambda path, n, side: (["data:image/jpeg;base64,AAAA"] * n, 5.0)
    real_client = judge.Client
    quiet = lambda m: None  # noqa: E731
    try:
        path = suites.PROMPT_SETS["core_t2v_v1"]
        entries = {e["id"]: e for e in json.load(open(path, encoding="utf-8"))}
        expected = {i["id"]: i["expected"] for e in entries.values() for i in e["items"] if i["kind"] == "count"}
        per_prompt = {k: len({i["dim"] for i in e["items"] if i["kind"] in ("judge", "event", "count")})
                      for k, e in entries.items()}
        total = sum(per_prompt.values())  # 1 sample per prompt
        d = make_run(root, "R", "core_t2v_v1", 1, "t2v")
        for t in suites.tasks("t2v", 1, full_info=path):  # distinct video contents, so the content hash matters
            open(os.path.join(d, "videos", t["file"]), "wb").write(t["file"].encode())
        def use(client):
            judge.Client = lambda cfg, log=print: client
            return client

        # 1. the judge goes down after 25 calls (an error the retries can't fix): the 25 replies are kept
        c = use(BreakingClient(25, RuntimeError("judge down"), expected))
        assert judge.evaluate(d, cfg_path, log=quiet, camera=False) == 1
        assert len(c.calls) == 25
        st = json.load(open(os.path.join(d, "judge_status.json")))
        assert st["state"] == "partial" and st["errors"] > 0 and st["calls"] == 25, st
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d, cfg_path, log=quiet, camera=False) == 0
        assert len(c.calls) == total - 25, (len(c.calls), total - 25)  # only the missing calls
        st = json.load(open(os.path.join(d, "judge_status.json")))
        assert st["state"] == "done" and st["calls"] == total, st  # the count covers both sessions

        # 2. out of balance on call 7 of a fresh run: exit code 3, then the rerun finishes with the missing calls
        d2 = make_run(root, "R2", "core_t2v_v1", 1, "t2v")
        use(BreakingClient(7, judge.Fatal("judge account out of balance"), expected))
        assert judge.evaluate(d2, cfg_path, log=quiet, camera=False) == 3
        st = json.load(open(os.path.join(d2, "judge_status.json")))
        assert st["state"] == "stopped" and "balance" in st["fatal"], st
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d2, cfg_path, log=quiet, camera=False) == 0 and len(c.calls) == total - 7

        # 3. a result file cut off by a kill: no crash, the video is scored again from its saved replies (0 calls)
        res = os.path.join(d, "judge", "t05-0.json")
        good = json.load(open(res))
        open(res, "w").write('{"video": "t05-0.mp4", "ite')
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d, cfg_path, log=quiet, camera=False) == 0 and len(c.calls) == 0
        assert json.load(open(res))["items"] == good["items"]

        # 4. a call log with a cut-off last line is read without it
        with open(os.path.join(d, "judge", "calls", "t06-0.jsonl"), "a") as f:
            f.write('{"key": "x", "dim": "vis')
        os.remove(os.path.join(d, "judge", "t06-0.json"))
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d, cfg_path, log=quiet, camera=False) == 0 and len(c.calls) == 0

        # 5. a video that was downloaded again with other content is judged again; the others are not
        open(os.path.join(d, "videos", "t07-0.mp4"), "wb").write(b"a new file")
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d, cfg_path, log=quiet, camera=False) == 0
        assert len(c.calls) == per_prompt["t07"] and all(tag.startswith("t07") for tag, _ in c.calls)

        # 6. a damaged camera.json is measured again instead of stopping the run
        open(os.path.join(d, "judge", "camera.json"), "w").write("{")
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d, cfg_path, log=quiet, camera=False) == 0 and len(c.calls) == 0

        # 7. a reply that names every item but gives no frame number for t08's events is not kept: the call is
        # asked again at once, and on the next run, instead of the video staying unscored forever
        class NoFrames(ScriptedClient):
            def ask(self, messages, ledger, tag):
                text, rec = super().ask(messages, ledger, tag)
                if tag.startswith("t08"):
                    r = json.loads(text)
                    for e in r["events"]:
                        e["first_frame"] = None
                    text = json.dumps(r)
                return text, rec
        d3 = make_run(root, "R3", "core_t2v_v1", 1, "t2v")
        event_dims = {i["dim"] for i in entries["t08"]["items"] if i["kind"] == "event"}
        assert event_dims
        c = use(NoFrames(lambda i: False, expected=expected))
        assert judge.evaluate(d3, cfg_path, log=quiet, camera=False) == 1
        assert len(c.calls) == total + len(event_dims)  # each bad call asked twice
        c = use(ScriptedClient(lambda i: False, expected=expected))
        assert judge.evaluate(d3, cfg_path, log=quiet, camera=False) == 0
        assert len(c.calls) == len(event_dims) and all(tag.startswith("t08") for tag, _ in c.calls)
        assert not json.load(open(os.path.join(d3, "judge", "t08-0.json")))["errors"]
    finally:
        judge.Client = real_client
        shutil.rmtree(root, ignore_errors=True)


def check_fresh_results():
    """The report scores only results for the current videos, checklist and judge settings; the camera is measured
    again for a replaced video; two judges can't score one run at once; more votes reuse the first one."""
    root = tempfile.mkdtemp(prefix="t2v_judge_fresh_")
    cfg_path = os.path.join(root, "fake-judge.json")
    cfg = {"model": "fake", "base_url": "http://127.0.0.1:1", "concurrency": 2, "votes": 1}
    json.dump(cfg, open(cfg_path, "w"))
    judge.sample_frames = lambda path, n, side: (["data:image/jpeg;base64,AAAA"] * n, 5.0)
    real_client, real_camera, made, measured = judge.Client, judge_tools.camera, [], []
    judge.Client = lambda c, log=print: made.append(ScriptedClient(lambda i: False)) or made[-1]
    judge_tools.camera = lambda vd, files, gpus=None, log=print: measured.append(sorted(files)) or {f: {"cotracker": ["static"], "global": {"label": "static"}} for f in files}
    try:
        d = make_run(root, "F", "core_t2v_v2", 1, "t2v")
        assert judge.evaluate(d, cfg_path, log=lambda m: None) == 0 and len(measured[0]) == 20
        r = judge_report.build(d)
        assert not r["stale_results"] and r["overall"]
        # a replaced video: measured again (only it), its old result is stale until it is judged again
        open(os.path.join(d, "videos", "t03-0.mp4"), "wb").write(b"\1")
        r = judge_report.build(d)
        assert r["stale_results"] == ["t03-0.mp4"], r["stale_results"]
        assert judge.evaluate(d, cfg_path, log=lambda m: None) == 0 and measured[-1] == ["t03-0.mp4"]
        assert not judge_report.build(d)["stale_results"]
        # judge settings changed but the re-judge was cut short: the old results are not mixed in
        st = json.load(open(os.path.join(d, "judge_status.json")))
        st["settings"] = {**st["settings"], "frames": 99}
        json.dump(st, open(os.path.join(d, "judge_status.json"), "w"))
        r = judge_report.build(d)
        assert len(r["stale_results"]) == 20 and r["overall"] is None
        assert "旧的" in judge_report.markdown(r)
        # going from 1 vote to 3 reuses the first vote: 2 new calls per dimension, not 3
        json.dump({**cfg, "votes": 3}, open(cfg_path, "w"))
        n_dims = sum(len({i["dim"] for i in e["items"] if i["kind"] in ("judge", "event", "count")})
                     for e in json.load(open(suites.PROMPT_SETS["core_t2v_v2"], encoding="utf-8")))
        before = sum(len(c.calls) for c in made)
        assert judge.evaluate(d, cfg_path, log=lambda m: None) == 0
        assert sum(len(c.calls) for c in made) - before == 2 * n_dims, (sum(len(c.calls) for c in made) - before, n_dims)
        # a second judge on the same run is refused
        import fcntl
        held = open(os.path.join(d, ".judge.lock"), "w")
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert judge.evaluate(d, cfg_path, log=lambda m: None) == 5
        held.close()
    finally:
        judge.Client, judge_tools.camera = real_client, real_camera
        shutil.rmtree(root, ignore_errors=True)


def check_stop_file():
    """The STOP file (stop button, `t2v-batch stop`) stops the judge: no more calls, state stopped, exit code 4."""
    root = tempfile.mkdtemp(prefix="t2v_judge_stop_")
    cfg_path = os.path.join(root, "fake-judge.json")
    json.dump({"model": "fake", "base_url": "http://127.0.0.1:1", "concurrency": 1, "votes": 1}, open(cfg_path, "w"))
    judge.sample_frames = lambda path, n, side: (["data:image/jpeg;base64,AAAA"] * n, 5.0)
    real_client, made = judge.Client, []
    judge.Client = lambda cfg, log=print: made.append(ScriptedClient(lambda i: False)) or made[-1]
    try:
        d = make_run(root, "S", "core_t2v_v2", 1, "t2v")
        os.makedirs(os.path.join(d, "judge"))
        json.dump({}, open(os.path.join(d, "judge", "camera.json"), "w"))
        open(os.path.join(d, "STOP"), "w").close()
        assert judge.evaluate(d, cfg_path, log=lambda m: None, camera=False) == 4
        st = json.load(open(os.path.join(d, "judge_status.json")))
        assert st["state"] == "stopped" and not made[0].calls, st
    finally:
        judge.Client = real_client
        shutil.rmtree(root, ignore_errors=True)


def check_votes():
    """With 3 votes the majority decides, and a tie between frames uses the median of the frames seen."""
    entry = {"id": "x", "prompt_en": "p", "items": [
        {"id": "x.01", "dim": "visual", "kind": "judge", "q": "a"},
        {"id": "x.02", "dim": "action", "kind": "event", "q": "b"}]}
    replies = iter([{"answers": [{"id": "x.01", "answer": "yes"}]}, {"answers": [{"id": "x.01", "answer": "no"}]},
                    {"answers": [{"id": "x.01", "answer": "yes"}]},
                    {"events": [{"id": "x.02", "first_frame": 3}]}, {"events": [{"id": "x.02", "first_frame": -1}]},
                    {"events": [{"id": "x.02", "first_frame": 5}]}])

    class C:
        def ask(self, messages, ledger, tag):
            return json.dumps(next(replies)), {"usage": None, "cost": None}
    judge.sample_frames = lambda path, n, side: (["f"] * n, 5.0)
    r = judge.judge_video(C(), entry, "v.mp4", None, {"frames": 8, "side": 768, "votes": 3}, lambda rec: None)
    assert r["items"]["x.01"]["pass"] is True and r["items"]["x.01"]["votes"] == [True, False, True]
    assert r["items"]["x.02"]["first_frame"] == 5 and r["items"]["x.02"]["pass"] is True


def check_reply_values():
    """Replies are read strictly: JSON true counts as yes, a frame outside the shown frames or a fractional count is
    not an answer (asked again), and a worse second try does not replace a first reply that had some answers."""
    assert judge.yes_no(True) is True and judge.yes_no("Yes ") is True and judge.yes_no("false") is False
    assert judge.yes_no("maybe") is None and judge.yes_no(None) is None and judge.yes_no(1) is None
    assert judge.yes_no("Yes.") is True and judge.yes_no("No, the cup is red") is False
    assert judge.yes_no("yesterday") is None and judge.yes_no("nothing") is None
    assert judge.frame_of({"first_frame": None}, 16) is None and judge.frame_of({}, 16) is None
    assert judge.as_int(3) == 3 and judge.as_int("3") == 3 and judge.as_int(3.0) == 3
    assert judge.as_int(2.5) is None and judge.as_int(True) is None and judge.as_int("2 cats") is None
    assert judge.frame_of({"first_frame": 15}, 16) == 15 and judge.frame_of({"first_frame": -1}, 16) == -1
    assert judge.frame_of({"first_frame": 16}, 16) is None and judge.frame_of({"first_frame": -2}, 16) is None
    assert judge.frame_of({"first_frame": True}, 16) is None
    judged = [{"id": "a"}, {"id": "b"}]
    assert judge.scorable({"answers": [{"id": "a", "answer": True}, {"id": "b", "answer": "no"}]}, judged, [], [])
    assert not judge.scorable({"answers": [{"id": "a", "answer": "yes"}, {"id": "b", "answer": "maybe"}]}, judged, [], [])
    assert not judge.scorable({"events": [{"id": "e", "first_frame": 99}]}, [], [{"id": "e"}], [], 16)
    assert not judge.scorable({"counts": [{"id": "c", "count": 2.5}]}, [], [], [{"id": "c"}])
    assert not judge.scorable({"answers": None}, judged, [], []) and not judge.scorable({"answers": ["a"]}, judged, [], [])

    entry = {"id": "y", "prompt_en": "p", "items": [{"id": "y.01", "dim": "visual", "kind": "judge", "q": "a"},
                                                    {"id": "y.02", "dim": "visual", "kind": "judge", "q": "b"}]}
    replies = iter(['{"answers": [{"id": "y.01", "answer": true}]}', "sorry, I can't"])

    class C:
        def ask(self, messages, ledger, tag):
            return next(replies), {"usage": None, "cost": None}
    r = judge.judge_video(C(), entry, "v.mp4", None, {"frames": 8, "side": 768, "votes": 1}, lambda rec: None)
    assert r["items"]["y.01"]["pass"] is True, r["items"]  # kept from the first try, JSON true read as yes
    assert r["items"]["y.02"]["pass"] is None and len(r["calls"]) == 2
    assert "format" in judge.settings({"model": "m"}) and judge.redact("Bearer abcdefgh123") == "Bearer ***"
    # a reply appended after a line that a crash cut off is not glued onto it (and lost)
    path = os.path.join(tempfile.mkdtemp(), "calls", "v.jsonl")
    os.makedirs(os.path.dirname(path))
    open(path, "wb").write('{"key": "k", "dim": "visual", "vote": 0, "reply": "是'.encode()[:-1])  # cut mid-character
    judge.CallLog(path, "k").add("visual", 0, '{"answers": []}', {}, True)
    assert judge.CallLog(path, "k").get("visual", 0) is not None


if __name__ == "__main__":
    random.seed(0)
    check_sets()
    check_helpers()
    check_votes()
    check_stop_file()
    check_fresh_results()
    check_reply_values()
    check_pipeline()
    check_resume()
    print("judge tests passed")
