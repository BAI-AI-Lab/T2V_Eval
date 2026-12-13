"""Checks for the side-by-side judge (pairwise.py, pairwise_report.py) with a scripted judge: no network, no GPU,
no real videos. Run: python batch/tests/test_pairwise.py"""
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import judge  # noqa: E402
import pairwise  # noqa: E402
import pairwise_report  # noqa: E402
import suites  # noqa: E402

ENTRIES = {e["id"]: e for e in json.load(open(suites.PROMPT_SETS["core_t2v_v2"], encoding="utf-8"))}


def obs(*videos):
    return [{"video": v, "frames": [0, 3], "note": f"seen in video {v}"} for v in videos]


def reply_for(entry, dim, winner, observations, n_frames=16):
    r = {"winner": winner, "strength": "clear", "reason": "because", "observations": observations,
         "checks": [], "events": [], "counts": []}
    for it in pairwise.dim_items(entry, dim):
        if it["kind"] == "judge":
            r["checks"].append({"id": it["id"], "video_1": "yes", "frames_1": [1], "video_2": "no", "frames_2": [2]})
        elif it["kind"] == "event":
            r["events"].append({"id": it["id"], "first_frame_1": 4, "first_frame_2": -1})
        else:
            r["counts"].append({"id": it["id"], "count_1": it["expected"], "count_2": it["expected"] + 1})
    return r


def check_replies():
    e = ENTRIES["t07"]
    ok = pairwise.check_reply(reply_for(e, "action", "2", obs(1, 2)), e, "action", 16)
    assert ok["winner"] == "2" and ok["strength"] == "clear"
    ev = [i for i in pairwise.dim_items(e, "action") if i["kind"] == "event"][0]["id"]
    assert ok["checks"][ev] == {"1": True, "2": False, "frames_1": [4], "frames_2": [], "first_frame": {"1": 4, "2": -1}}
    for bad, why in ((reply_for(e, "action", "1", obs(1)), "both videos"),          # a winner cites only itself
                     (reply_for(e, "action", "maybe", obs(1, 2)), "winner"),
                     ({**reply_for(e, "action", "tie", obs(1)), "events": []}, "event"),
                     (reply_for(e, "action", "tie", [{"video": 1, "frames": [16], "note": "x"}]), "observation")):
        try:
            pairwise.check_reply(bad, e, "action", 16)
            raise AssertionError(f"accepted a reply without {why}")
        except pairwise.Unsupported as ex:
            assert why.split()[0] in str(ex), (why, ex)
    assert pairwise.check_reply(reply_for(e, "visual", "Video 2", obs(1, 2)), e, "visual", 16)["winner"] == "2"
    # a tie needs no evidence of both sides
    assert pairwise.check_reply(reply_for(e, "visual", "tie", []), e, "visual", 16)["winner"] == "tie"
    cnt = [i for i in e["items"] if i["kind"] == "count"][0]
    r = pairwise.check_reply(reply_for(e, "content", "1", obs(1, 2)), e, "content", 16)
    assert r["checks"][cnt["id"]]["1"] is True and r["checks"][cnt["id"]]["2"] is False
    # malformed parts are tolerated or rejected (asked again), never a crash: a crash loses the paid reply
    jid = [i for i in pairwise.dim_items(e, "visual") if i["kind"] == "judge"][0]["id"]
    r = reply_for(e, "visual", "2", obs(1, 2))
    r["checks"][0].update(frames_1="frame 3", frames_2=-1)  # a bare number for "nowhere", a string
    assert pairwise.check_reply(r, e, "visual", 16)["checks"][jid]["frames_1"] == []
    assert pairwise.check_reply(r, e, "visual", 16)["checks"][jid]["frames_2"] == []
    r["checks"][0]["frames_2"] = 5
    assert pairwise.check_reply(r, e, "visual", 16)["checks"][jid]["frames_2"] == [5]
    for junk, dim in (({**reply_for(e, "visual", "2", obs(1, 2)), "checks": ["yes", "no"]}, "visual"),
                      ({**reply_for(e, "action", "2", obs(1, 2)),
                        "events": [{"id": ev, "first_frame_1": [1], "first_frame_2": {}}]}, "action"),
                      ({**reply_for(e, "visual", "2", obs(1, 2)),
                        "observations": [{"video": 1, "frames": 3, "note": "x"}]}, "visual")):
        try:
            pairwise.check_reply(junk, e, dim, 16)
            raise AssertionError(f"accepted a malformed reply: {junk}")
        except pairwise.Unsupported:
            pass


def check_combine():
    A = {"winner": "A", "strength": "clear"}
    B = {"winner": "B", "strength": "clear"}
    T = {"winner": "tie", "strength": "slight"}
    assert pairwise.combine(A, A) == {**pairwise.combine(A, A), "winner": "A", "consistent": True, "flip": False, "score": 0.0}
    assert pairwise.combine(B, T)["winner"] == "B" and not pairwise.combine(B, T)["consistent"]
    c = pairwise.combine(A, B)
    assert c["winner"] == "tie" and c["flip"] and c["score"] == 0.5
    one = pairwise.combine(None, B)
    assert one["winner"] is None and one["orderings"] == 1  # one ordering alone keeps the position bias
    assert pairwise.combine(None, None)["winner"] is None
    style_failed = pairwise.combine(None, None)
    assert pairwise.dim_items(ENTRIES["t09"], "camera_style")  # t09 asks for a style
    assert pairwise.with_tool(style_failed, "B", None, ENTRIES["t09"])["winner"] is None
    assert pairwise.with_tool(style_failed, None, None, ENTRIES["t09"])["winner"] is None
    tool = pairwise.with_tool(None, "B", None, ENTRIES["t02"])
    assert tool["winner"] == "B" and tool["tool_only"]
    st = pairwise.with_tool(pairwise.combine(B, B), "A", None, ENTRIES["t09"])
    assert st["winner"] == "tie" and not st["tool_only"]  # tool and style disagree
    try:
        pairwise.check_dims(["visul"], "t2v")
        raise AssertionError("accepted an unknown dimension")
    except ValueError as ex:
        assert "visul" in str(ex)
    assert pairwise.check_dims(None, "i2v") == pairwise.DIMS["i2v"]
    # positions back to A/B: B shown first and judged better -> B
    r = {"winner": "1", "strength": "clear", "reason": "", "observations": obs(1, 2),
         "checks": {"x": {"1": True, "2": False, "frames_1": [1], "frames_2": [2]}}}
    ab = pairwise.to_ab(r, "B")
    assert ab["winner"] == "B" and ab["observations"][0]["video"] == "B" and ab["checks"]["x"] == \
        {"B": True, "A": False, "frames_B": [1], "frames_A": [2]}


def check_times():
    # 24 and 25 fps clips of 10 s: the same moments, different frame numbers
    ta = pairwise.times_even(min(240 / 24, 249 / 25), 16)
    assert ta[0] == 0 and abs(ta[-1] - 249 / 25) < 1e-9 and len(ta) == 16
    ia = [pairwise.index_at(t, 241, 24) for t in ta]
    ib = [pairwise.index_at(t, 250, 25) for t in ta]
    assert ia[-1] <= 240 and ib[-1] <= 249 and ia != ib
    assert all(abs(a / 24 - b / 25) < 0.05 for a, b in zip(ia, ib))
    bt = pairwise.burst_times(9.96, 24)
    assert len(bt) == pairwise.BURSTS * pairwise.BURST_LEN and bt[-1][1] <= 9.96
    gaps = [bt[i + 1][1] - bt[i][1] for i in range(len(bt) - 1) if bt[i + 1][0] == bt[i][0]]
    assert all(abs(g - 2 / 24) < 1e-9 for g in gaps)


class ScriptedPairJudge:
    """Answers like a judge that can see which video is B (the fake frames say so): prefers B on `b_dims`, A on
    `a_dims`, always says Video 1 on `biased` (position bias), cites only one side on `lazy`, else tie."""

    def __init__(self, b_dims=(), a_dims=(), biased=(), lazy=(), fail_o1=None, entries=None):
        self.b_dims, self.a_dims, self.biased, self.lazy, self.calls = set(b_dims), set(a_dims), set(biased), set(lazy), []
        self.entries = entries or ENTRIES  # the checklists it answers (calibrated ones have extra checks)
        self.fail_o1 = dict(fail_o1 or {})  # dim -> how many replies in ordering 1 are unusable before good ones

    def ask(self, messages, ledger, tag):
        pid, dim, o = tag.split()
        entry = self.entries[pid]
        content = json.dumps(messages[1]["content"])
        first = "B" if content.index("frameB") < content.index("frameA") else "A"
        num = {first: "1", ("B" if first == "A" else "A"): "2"}
        n = len(re.findall(r"\[Video 1, frame", content))
        if o == "o1" and self.fail_o1.get(dim):
            self.fail_o1[dim] -= 1
            w, o = "1", obs(1)  # a verdict citing one side only: unusable
        elif dim in self.biased:
            w, o = "1", obs(1, 2)
        elif dim in self.lazy:
            w, o = num["B"], obs(int(num["B"]))
        elif dim in self.b_dims:
            w, o = num["B"], obs(1, 2)
        elif dim in self.a_dims:
            w, o = num["A"], obs(1, 2)
        else:
            w, o = "tie", []
        text = json.dumps(reply_for(entry, dim, w, o, n))
        rec = {"t": 0.0, "tag": tag, "sec": 0.1, "usage": {"prompt_tokens": 9000, "prompt_cache_hit_tokens": 8000,
                                                           "completion_tokens": 300}, "finish": "stop", "cost": 0.001}
        ledger(rec)
        self.calls.append((tag, messages))
        return text, rec


def make_run(root, name, samples):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "videos"))
    path = suites.PROMPT_SETS["core_t2v_v2"]
    json.dump({"run": name, "model": f"model-{name}", "suite": "t2v", "samples": samples, "per_dim": None,
               "ratio": None, "full_info": path, "scorer": "judge", "judge": None, "created": "2026-12-08 00:00:00",
               "standard": False, "nonstandard_reasons": []}, open(os.path.join(d, "run.json"), "w"))
    for t in suites.tasks("t2v", samples, full_info=path):
        open(os.path.join(d, "videos", t["file"]), "wb").write(name.encode())
    return d


def fake_aligned(pa, pb, n, side, bursts=False):
    # bursts get indices and labels of their own (100 + i, "burst ..."), so a burst frame resolved as a still fails
    k = pairwise.BURSTS * pairwise.BURST_LEN if bursts else n
    labels = [f"burst {i // pairwise.BURST_LEN + 1}, {i * 0.1:.1f} s" if bursts else f"{i * 0.5:.1f} s" for i in range(k)]
    idx = [100 + i if bursts else i for i in range(k)]
    meta = {"seconds": 9.9, "times": [i * 0.5 for i in range(k)], "fps": {"A": 24, "B": 25},
            "frames_total": {"A": 241, "B": 250}, "durations": {"A": 10.0, "B": 9.96},
            "indices": {"A": list(idx), "B": list(idx)}}
    return {"A": ["data:image/jpeg;base64,frameA"] * k, "B": ["data:image/jpeg;base64,frameB"] * k}, labels, meta


def judge_cfg(root):
    cfg = os.path.join(root, "judge.json")
    json.dump({"model": "fake", "base_url": "http://127.0.0.1:1", "concurrency": 3,
               "price_per_mtok": {"input": 0.3, "cache_hit": 0.006, "output": 1.2}}, open(cfg, "w"))
    return cfg


def check_pipeline():
    root = tempfile.mkdtemp(prefix="t2v_pairwise_test_")
    os.environ["T2V_RUNS_DIR"] = root
    real_aligned, real_client = pairwise.aligned, judge.Client
    try:
        pairwise.aligned = fake_aligned
        a, b = make_run(root, "A", 2), make_run(root, "B", 3)
        cfg = judge_cfg(root)
        sha = judge.file_hash(os.path.join(a, "videos", "t01-0.mp4"))
        shb = judge.file_hash(os.path.join(b, "videos", "t01-0.mp4"))
        for d, s, cam in ((a, sha, "static"), (b, shb, None)):  # B's videos all measured as the prompt's camera
            os.makedirs(os.path.join(d, "judge"))
            json.dump({t["file"]: {"cotracker": [cam or ENTRIES[t["prompt_id"]]["camera"]],
                                   "global": {"label": cam or ENTRIES[t["prompt_id"]]["camera"]}, "sha1": s}
                       for t in suites.tasks("t2v", 3, full_info=suites.PROMPT_SETS["core_t2v_v2"])},
                      open(os.path.join(d, "judge", "camera.json"), "w"))
        client = ScriptedPairJudge(b_dims={"visual", "motion", "action"}, a_dims={"physics"}, biased={"aesthetics"},
                                   lazy={"structure"})
        judge.Client = lambda c, log=print: client
        pairs, *_ = pairwise.pairs_of(a, b)
        assert len(pairs) == 40  # 20 prompts x the 2 samples both runs have
        dims = ["visual", "aesthetics", "motion", "physics", "structure", "action", "camera_style", "spatial"]
        assert pairwise.evaluate(a, b, cfg, dims=dims, log=lambda m: None) == 1  # structure: no usable verdicts
        n_calls = len(client.calls)
        asked = sum(pairwise.asked(ENTRIES[p[0]], d) for p in pairs for d in dims)
        assert n_calls == 2 * asked + 2 * sum(pairwise.asked(ENTRIES[p[0]], "structure") for p in pairs), n_calls  # lazy: asked twice
        # the frames are a shared prefix within one ordering; motion uses the burst prefix
        tags = [t for t, _ in client.calls]
        assert any(" motion " in t for t in tags)
        moti = next(m for t, m in client.calls if " motion " in t)
        assert "bursts" in json.dumps(moti[1]["content"])
        # camera_style: the judge is asked only where a style was requested, and never about the camera movement
        style_ids = [k for k, e in ENTRIES.items() if pairwise.dim_items(e, "camera_style")]
        cam_tags = {t.split()[0] for t, _ in client.calls if " camera_style " in t}
        assert style_ids and cam_tags == set(style_ids), (cam_tags, style_ids)
        cam_q = next(m for t, m in client.calls if " camera_style " in t)[-1]["content"]
        assert "tracking tool measures it" in cam_q and "Measured" not in cam_q
        # the prompt goes only to the dimensions that need it
        vis_q = next(m for t, m in client.calls if t.startswith("t02 visual"))[-1]["content"]
        act_q = next(m for t, m in client.calls if t.startswith("t02 action"))[-1]["content"]
        assert "The request was:" in vis_q and "The request was:" not in act_q
        out = pairwise.out_dir(a, b)
        r = json.load(open(os.path.join(out, "pairs", "t02-0.json")))
        assert r["dims"]["visual"]["winner"] == "B" and r["dims"]["visual"]["consistent"]
        assert r["dims"]["physics"]["winner"] == "A"
        assert r["dims"]["aesthetics"]["winner"] == "tie" and r["dims"]["aesthetics"]["flip"]
        assert r["dims"]["structure"]["winner"] is None and "structure" in r["errors"]  # never cited both sides
        cam_item = [i for i in ENTRIES["t02"]["items"] if i["kind"] == "camera"][0]["id"]
        cs = r["dims"]["camera_style"]
        assert cs["items"][cam_item]["tool"] is True and cs["items"][cam_item]["B"] is True
        # t02 asks for a pan (A measured static, B the pan) and no style: the tool alone decides, B wins
        assert ENTRIES["t02"]["camera"] != "static" and cs["tool_only"] and cs["tool_winner"] == "B" and cs["winner"] == "B"
        # t01 asks for a static camera: both match, tie
        r1 = json.load(open(os.path.join(out, "pairs", "t01-0.json")))
        assert ENTRIES["t01"]["camera"] == "static" and r1["dims"]["camera_style"]["winner"] == "tie"
        # report
        md = pairwise_report.write(out)
        rep = json.load(open(os.path.join(out, "report.json")))
        by = {d["dimension"]: d for d in rep["dims"]}
        assert by["visual"]["win_rate_b"] == 1.0 and by["visual"]["verdict"] == "B 更好" and by["visual"]["ci"][0] > 0.5
        assert by["physics"]["win_rate_b"] == 0.0 and by["physics"]["verdict"] == "A 更好"
        assert by["aesthetics"]["flip_rate"] == 1.0 and by["aesthetics"]["verdict"] == "差别不显著"
        assert by["structure"]["pairs"] == 0
        # action: B wins but the scripted checks give video 1 the passes -> contradiction whenever B was video 1
        assert by["action"]["contradiction_rate"] is not None
        assert "未校准" in md and "左右翻转率 ↓" in md and "B 胜率 ↑" in md and "证据" in md and "<details>" in md
        assert rep["totals"] is None  # structure has no verdicts: no overall numbers
        # the camera evidence: what was asked and what the tool measured in each video
        assert f"要求 {ENTRIES['t02']['camera']}；A 测得 static ✗，B 测得 {ENTRIES['t02']['camera']} ✓" in md
        # re-judging one dimension (--dims structure) keeps the others, with the frame data they cite (bursts)
        assert pairwise.evaluate(a, b, cfg, dims=["structure"], log=lambda m: None) == 1
        r = json.load(open(os.path.join(out, "pairs", "t02-0.json")))
        assert r["dims"]["motion"]["winner"] == "B" and r["frames"]["burst"] and r["frames"]["labels_burst"]
        assert any(c["dim"] == "motion" for c in r["calls"])
        # reruns: a reply already paid for is never asked again, for another dimension list...
        ns = [d for d in dims if d != "structure"]
        client.calls.clear()
        assert pairwise.evaluate(a, b, cfg, dims=ns, log=lambda m: None) == 0 and not client.calls
        # ...or when the camera measurement changes: camera_style is recomputed from the saved replies
        camb = os.path.join(b, "judge", "camera.json")
        cam_text = open(camb).read()
        os.remove(camb)
        assert pairwise.evaluate(a, b, cfg, dims=ns, log=lambda m: None) == 0 and not client.calls
        r = json.load(open(os.path.join(out, "pairs", "t02-0.json")))
        assert "camera_style" not in r["dims"] and "structure" in r["dims"]  # B unmeasured, no style asked; kept
        open(camb, "w").write(cam_text)
        assert pairwise.evaluate(a, b, cfg, dims=ns, log=lambda m: None) == 0 and not client.calls
        assert json.load(open(os.path.join(out, "pairs", "t02-0.json")))["dims"]["camera_style"]["winner"] == "B"
        # the report shows this comparison's pairs only (--only), and no temporary files
        assert pairwise.evaluate(a, b, cfg, prompts={"t01"}, dims=ns, log=lambda m: None) == 0 and not client.calls
        shutil.copy(os.path.join(out, "pairs", "t02-0.json"), os.path.join(out, "pairs", "t02-0.json.tmp1.2"))
        assert pairwise_report.build(out)["pairs"] == 2
        os.remove(os.path.join(out, "pairs", "t02-0.json.tmp1.2"))
        assert pairwise.evaluate(a, b, cfg, dims=ns, log=lambda m: None) == 0 and not client.calls
        assert pairwise_report.build(out)["pairs"] == 40
        # human labels: agreement per dimension and no "未校准"
        json.dump({"t02-0": {"visual": "B", "physics": "B"}}, open(os.path.join(out, "human.json"), "w"))
        md = pairwise_report.write(out)
        rep = json.load(open(os.path.join(out, "report.json")))
        by = {d["dimension"]: d for d in rep["dims"]}
        assert by["visual"]["human_agreement"] == 1.0 and by["physics"]["human_agreement"] == 0.0 and "未校准" not in md
        # runs that are not comparable
        c = make_run(root, "C", 1)
        m = json.load(open(os.path.join(c, "run.json")))
        m["suite"], m["full_info"] = "i2v", suites.PROMPT_SETS["core_i2v_v2"]
        json.dump(m, open(os.path.join(c, "run.json"), "w"))
        try:
            pairwise.pairs_of(a, c)
            raise AssertionError("compared a T2V run with an I2V run")
        except ValueError as e:
            assert "suites" in str(e)
        # v1 and v2 share the checklists and the judged prompt: comparable
        v1 = make_run(root, "V1", 1)
        m = json.load(open(os.path.join(v1, "run.json")))
        m["full_info"] = suites.PROMPT_SETS["core_t2v_v1"]
        json.dump(m, open(os.path.join(v1, "run.json"), "w"))
        assert len(pairwise.pairs_of(a, v1)[0]) == 20
    finally:
        pairwise.aligned, judge.Client = real_aligned, real_client
        shutil.rmtree(root, ignore_errors=True)


def check_one_ordering():
    root = tempfile.mkdtemp(prefix="t2v_pairwise_one_")
    os.environ["T2V_RUNS_DIR"] = root
    real_aligned, real_client = pairwise.aligned, judge.Client
    try:
        pairwise.aligned = fake_aligned
        a, b = make_run(root, "A", 1), make_run(root, "B", 1)
        os.makedirs(os.path.join(a, "judge"))
        json.dump({"t01-0.mp4": ["static"]}, open(os.path.join(a, "judge", "camera.json"), "w"))  # 11-25 format
        cfg = judge_cfg(root)
        client = ScriptedPairJudge(b_dims={"visual"}, fail_o1={"visual": 2})
        judge.Client = lambda c, log=print: client
        assert pairwise.evaluate(a, b, cfg, prompts={"t01"}, dims=["visual", "camera_style"], log=lambda m: None) == 1
        out = pairwise.out_dir(a, b)
        r = json.load(open(os.path.join(out, "pairs", "t01-0.json")))
        assert r["dims"]["visual"]["winner"] is None and r["errors"] == ["visual"]
        assert [t for t, _ in client.calls] == ["t01 visual o0", "t01 visual o1", "t01 visual o1"]
        client.calls.clear()
        open(os.path.join(out, "STOP"), "w").close()  # left by an earlier stop: cleared by the next run
        assert pairwise.evaluate(a, b, cfg, prompts={"t01"}, dims=["visual", "camera_style"], log=lambda m: None) == 0
        assert [t for t, _ in client.calls] == ["t01 visual o1"]  # ordering 0 came from the saved replies
        assert not os.path.exists(os.path.join(out, "STOP"))
        r = json.load(open(os.path.join(out, "pairs", "t01-0.json")))
        assert r["dims"]["visual"]["winner"] == "B" and r["dims"]["visual"]["consistent"] and not r["errors"]
    finally:
        pairwise.aligned, judge.Client = real_aligned, real_client
        shutil.rmtree(root, ignore_errors=True)


def check_temporal_and_style():
    """Temporal sees the stills and then the bursts (a fast camera move between two stills is not a cut), also when
    motion is not judged; its citations of burst frames resolve to the right video frames and survive a re-judge of
    another dimension. Physics and structure get the requested style, without the rest of the prompt."""
    root = tempfile.mkdtemp(prefix="t2v_pairwise_temporal_")
    os.environ["T2V_RUNS_DIR"] = root
    real_aligned, real_client = pairwise.aligned, judge.Client
    try:
        pairwise.aligned = fake_aligned
        a, b = make_run(root, "A", 1), make_run(root, "B", 1)
        cfg = judge_cfg(root)
        client = ScriptedPairJudge(b_dims={"temporal"})
        judge.Client = lambda c, log=print: client
        assert pairwise.evaluate(a, b, cfg, prompts={"t09"}, dims=["temporal", "physics"], log=lambda m: None) == 0
        tq = next(m for t, m in client.calls if " temporal " in t)
        content = json.dumps(tq[1]["content"])
        n_burst = pairwise.BURSTS * pairwise.BURST_LEN
        assert len(re.findall(r"\[Video 1, frame", content)) == 16 + n_burst
        assert "16 evenly spaced stills (0 to 15), then" in content and f"(16 to {15 + n_burst})" in content
        assert "not a cut" in tq[-1]["content"]
        out = pairwise.out_dir(a, b)
        r = json.load(open(os.path.join(out, "pairs", "t09-0.json")))
        assert r["frames"]["burst"] and r["dims"]["temporal"]["winner"] == "B"
        # frame 16 + k of temporal is burst frame k; frame k < 16 is still k
        idx, labels = pairwise.frames_of(r["frames"], "both")
        assert len(idx["A"]) == len(labels) == 16 + n_burst
        assert idx["A"][16 + 5] == r["frames"]["burst"]["indices"]["A"][5] == 105 and idx["A"][3] == r["frames"]["even"]["indices"]["A"][3] == 3
        assert labels[16].startswith("burst 1") and labels[15] == "7.5 s"
        assert pairwise_report.frame_ref(r, "temporal", "A", 20).startswith("帧 20（burst 2")
        entry = ENTRIES["t09"]
        ok = reply_for(entry, "temporal", "2", [{"video": 1, "frames": [20], "note": "x"},
                                                {"video": 2, "frames": [21], "note": "y"}], 16 + n_burst)
        assert pairwise.check_reply(ok, entry, "temporal", 16 + n_burst)["winner"] == "2"
        # re-judging another dimension keeps temporal and the burst frames it cites
        assert pairwise.evaluate(a, b, cfg, prompts={"t09"}, dims=["structure"], log=lambda m: None) == 0
        r = json.load(open(os.path.join(out, "pairs", "t09-0.json")))
        assert r["dims"]["temporal"]["winner"] == "B" and r["frames"]["burst"] and len(r["frames"]["labels_burst"]) == n_burst
        # the requested style reaches physics and structure; the prompt does not, and an unstylized prompt gets none
        assert pairwise.dim_items(entry, "camera_style")
        for dim in ("physics", "structure"):
            q = pairwise.question(entry, dim, 16)
            assert "The request asks for a style: The whole video is rendered in a claymation style." in q
            assert "The request was:" not in q
        assert "asks for a style" not in pairwise.question(ENTRIES["t03"], "physics", 16)
        assert "asks for a style" not in pairwise.question(entry, "action", 16)
    finally:
        pairwise.aligned, judge.Client = real_aligned, real_client
        shutil.rmtree(root, ignore_errors=True)


def check_calibration():
    """A calibration file adds a rule to a dimension's criteria and extra checks to a prompt's checklist; the judge is
    asked them, the results go to a directory of their own, never reuse uncalibrated replies, and the report says so.
    Malformed files are refused before anything is paid."""
    root = tempfile.mkdtemp(prefix="t2v_pairwise_calib_")
    os.environ["T2V_RUNS_DIR"] = root
    real_aligned, real_client = pairwise.aligned, judge.Client
    try:
        pairwise.aligned = fake_aligned
        a, b = make_run(root, "A", 1), make_run(root, "B", 1)
        cfg = judge_cfg(root)
        rule = "when something lands or is caught, it slows down before contact."
        body = {"name": "human-v1", "rules": {"physics": rule},
                "items": {"t09": [{"id": "t09.h1", "dim": "action", "q": "The ball bounces back to the hand twice.",
                                   "zh": "球两次弹回手里"}]}}
        path = os.path.join(root, "calib.json")
        json.dump(body, open(path, "w"))
        calib = pairwise.load_calib(path, "t2v")
        for bad, why in (({**body, "name": "../x"}, "name"), ({**body, "rules": {"camera_style": "x"}}, "rule"),
                         ({**body, "rules": {"subject_fidelity": "x"}}, "rule"),  # an i2v dimension in a t2v set
                         ({**body, "items": {"t09": [{"id": "a", "dim": "action", "q": "Q"}] * 2}}, "twice"),
                         ({**body, "items": {"t09": [{"id": "a", "dim": "action", "q": " "}]}}, "item"),
                         ({"name": "x"}, "change nothing"), ({"name": "x", "rules": {}, "items": {"t09": []}}, "nothing"),
                         ({"name": "x", "rule": {"physics": rule}}, "unknown keys"),  # a misspelt key
                         ({**body, "rules": {"physics": "a\nb"}}, "one line"),
                         ({**body, "items": {"t09": [{"id": " t09.h1", "dim": "action", "q": "Q"}]}}, "item"),
                         ({**body, "items": {"t09": [{"id": "a", "dim": "action", "q": "Q\n- b: R"}]}}, "item"),
                         ({**body, "items": {"t09": [{"id": "a", "dim": "action", "q": "Q", "zh": 5}]}}, "item"),
                         ({**body, "items": {"t09": [{"id": "a", "dim": "action", "q": "Q", "camera": "x"}]}}, "item")):
            json.dump(bad, open(path, "w"))
            try:
                pairwise.load_calib(path, "t2v")
                raise AssertionError(f"accepted a calibration with a bad {why}")
            except ValueError as e:
                assert why in str(e), (why, e)
        clash = {**calib, "items": {"t09": [{"id": ENTRIES["t09"]["items"][0]["id"], "dim": "action", "q": "Q"}]}}
        for c, why in ((clash, "already"), ({**calib, "items": {"t99": calib["items"]["t09"]}}, "do not have")):
            try:
                pairwise.estimate(a, b, judge.load_judge(cfg), prompts={"t09"}, calib=c)
                raise AssertionError(f"estimate accepted a calibration: {why}")
            except ValueError as e:
                assert why in str(e), (why, e)
        no_action = {**ENTRIES["t09"], "items": [i for i in ENTRIES["t09"]["items"] if i["dim"] != "action"]}
        try:  # a check on a dimension the prompt is not asked about would be judged in one comparison only
            pairwise.calibrated(no_action, calib)
            raise AssertionError("calibrated() added a dimension")
        except ValueError as e:
            assert "no checks for action" in str(e), e
        est = pairwise.estimate(a, b, judge.load_judge(cfg), prompts={"t09"}, calib=calib)
        assert est["calib"] == {"rules": ["physics"], "items": 1, "prompts": 1}, est
        try:  # nothing of it in the selection: refused instead of paying for an unchanged comparison
            pairwise.estimate(a, b, judge.load_judge(cfg), prompts={"t09"}, dims=["visual"], calib=calib)
            raise AssertionError("estimate accepted a calibration that changes nothing here")
        except ValueError as e:
            assert "no rule or extra check applies" in str(e), e
        # the rule hash: only what the rules add to the questions (stripped), not the items or their zh
        json.dump({**body, "rules": {"physics": rule + "  "}, "items": {"t09": [{**body["items"]["t09"][0], "zh": "z"}]}},
                  open(path, "w"))
        assert pairwise.load_calib(path, "t2v")["sha"] == calib["sha"]
        cal = pairwise.calibrated(ENTRIES["t09"], calib)
        assert ENTRIES["t09"]["items"] is not cal["items"] and len(cal["items"]) == len(ENTRIES["t09"]["items"]) + 1
        q = pairwise.question(cal, "physics", 16)
        assert q.count("Also check: " + rule) == 1 and "Also check" not in pairwise.question(ENTRIES["t09"], "physics", 16)
        assert "t09.h1: The ball bounces back to the hand twice." in pairwise.question(cal, "action", 16)
        assert "Also check" not in pairwise.question(cal, "action", 16)  # the rule is for physics only
        # uncalibrated first, then calibrated: separate directories, different keys, the extra check answered
        judge.Client = lambda c, log=print: ScriptedPairJudge(b_dims={"action"})
        assert pairwise.evaluate(a, b, cfg, prompts={"t09"}, dims=["action", "physics"], log=lambda m: None) == 0
        client = ScriptedPairJudge(b_dims={"action"}, entries={"t09": cal})
        judge.Client = lambda c, log=print: client
        assert pairwise.evaluate(a, b, cfg, prompts={"t09"}, dims=["action", "physics"], log=lambda m: None,
                                 calib=calib) == 0
        assert len(client.calls) == 4  # nothing reused from the uncalibrated comparison
        plain, cdir = pairwise.out_dir(a, b), pairwise.out_dir(a, b, "human-v1")
        assert cdir == plain + "__calib-human-v1"
        r0 = json.load(open(os.path.join(plain, "pairs", "t09-0.json")))
        r1 = json.load(open(os.path.join(cdir, "pairs", "t09-0.json")))
        assert r0["key"] != r1["key"] and r1["settings"]["calib"] == calib["sha"] and "calib" not in r0["settings"]
        h1 = r1["dims"]["action"]["items"]["t09.h1"]  # the scripted judge says yes for video 1: A in one ordering,
        assert (h1["A"], h1["B"]) == (None, None)       # B in the other, so the orderings disagree on both
        assert h1["frames"] == {"A": [1, 2], "B": [1, 2]} and h1["zh"] == "球两次弹回手里"
        assert "t09.h1" not in r0["dims"]["action"]["items"]
        mc = json.load(open(os.path.join(cdir, "meta.json")))["calib"]
        assert mc["name"] == "human-v1" and mc["items"] == calib["items"]
        pairwise_report.write(cdir)
        text = open(os.path.join(cdir, "report.md"), encoding="utf-8").read()
        assert "人评规则** `human-v1`" in text and "1 道题加了共 1 个额外检查项" in text, text
        pairwise_report.write(plain)
        assert "人评规则" not in open(os.path.join(plain, "report.md"), encoding="utf-8").read()
        # other rules under the same name are refused: the earlier results would drop out of the report
        other = {**calib, "rules": {"physics": "something else."}, "sha": "0" * 12}
        assert pairwise.evaluate(a, b, cfg, prompts={"t09"}, dims=["action", "physics"], log=lambda m: None,
                                 calib=other) == 6
        # a second calibrated run reuses its own replies
        client.calls.clear()
        assert pairwise.evaluate(a, b, cfg, prompts={"t09"}, dims=["action", "physics"], log=lambda m: None,
                                 calib=calib) == 0 and not client.calls
    finally:
        pairwise.aligned, judge.Client = real_aligned, real_client
        shutil.rmtree(root, ignore_errors=True)


def check_format_hash():
    # the instructions are part of the settings: changing them re-judges instead of mixing old and new replies
    s = pairwise.settings({"model": "m", "frames": 16, "side": 768})
    assert s["format"] == pairwise.FORMAT and len(pairwise.FORMAT) == 10
    # the hash covers the question text: a changed template must not reuse old replies
    q = pairwise.question(pairwise._SAMPLE, "visual", 16)
    assert "Compare the two videos on" in q and pairwise.CRITERIA["visual"] in q


def check_thumbnails():
    """The report's screenshots are the frames the judge saw: frame i of a test video has brightness 5*i, and the
    thumbnail cited as frame k must show the frame at the judge's index k (OpenCV's frame seeking returned frames
    near the start on Kling 4.0's files, so the first report showed the wrong frames). Needs decord (the server)."""
    try:
        import cv2
        import decord  # noqa: F401
        import numpy as np
        from PIL import Image
    except ImportError:
        print("pairwise: thumbnails not checked (no decord here)")
        return
    root = tempfile.mkdtemp(prefix="t2v_pairwise_thumbs_")
    try:
        os.makedirs(os.path.join(root, "videos"))
        path = os.path.join(root, "videos", "t01-0.mp4")
        w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 48))
        for i in range(48):
            w.write(np.full((48, 64, 3), 5 * i, np.uint8))
        w.release()
        idx = [0, 10, 20, 30, 47]
        sha = judge.file_hash(path)
        r = {"pair": "t01-0", "video_a": "t01-0.mp4", "video_b": "t01-0.mp4", "sha1": {"A": sha, "B": sha},
             "frames": {"even": {"indices": {"A": idx, "B": idx}}, "burst": {"indices": {"A": [41, 43], "B": [41, 43]}}},
             "dims": {"visual": {"orderings": [{"observations": [{"video": "A", "frames": [1, 2, 4]},
                                                                 {"video": "B", "frames": [3]}]}, None],
                                 "items": {}},
                      "temporal": {"orderings": [{"observations": [{"video": "A", "frames": [6]}]}, None],
                                   "items": {}}}}  # temporal frame 6 = burst frame 1 = video frame 43
        paths = pairwise_report.save_frames(root, r, {"a": {"dir": root}, "b": {"dir": root}})
        assert set(paths) == {("A", "even", 1), ("A", "even", 2), ("A", "even", 4), ("B", "even", 3),
                              ("A", "both", 6)}, paths
        for (side, kind, k), rel in paths.items():
            want = (idx + [41, 43])[k]
            assert rel.endswith(f"_f{want}.jpg"), rel
            got = float(np.asarray(Image.open(os.path.join(root, rel)).convert("L")).mean())
            assert abs(got - 5 * want) < 6, (side, k, got, 5 * want)
        # a video that is not the file the judge saw gets no thumbnails
        shutil.rmtree(os.path.join(root, "frames"))
        r["sha1"]["A"] = "0" * 16
        paths = pairwise_report.save_frames(root, r, {"a": {"dir": root}, "b": {"dir": root}})
        assert set(paths) == {("B", "even", 3)}, paths
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    check_replies()
    check_combine()
    check_times()
    check_pipeline()
    check_one_ordering()
    check_temporal_and_style()
    check_calibration()
    check_format_hash()
    check_thumbnails()
    print("pairwise: all checks passed")
