"""Checks for the blind vote (batch/vote): blinding of what the page gets, pair assignment and repeats, answer checks,
the HTTP layer (cookies, clip ranges, paths, admin key) and the export, with raters who always prefer one known run:
the export must name that run the winner on every aspect and label every pair for it in human.json.
No videos, no network. Run: python batch/tests/test_vote.py"""
import asyncio
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "vote"))
import export  # noqa: E402
import pairwise  # noqa: E402
import prepare  # noqa: E402
import server  # noqa: E402
import tally  # noqa: E402

PROMPTS = 10  # per suite: enough for the bootstrap to give intervals (stats.MIN_PROMPTS)


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def make_data(root, prompts=PROMPTS):
    clips, private = os.path.join(root, "clips"), os.path.join(root, "private")
    os.makedirs(clips)
    os.makedirs(private)
    rng = random.Random(1)
    pairs, n = [], 0

    def name(ext):
        nonlocal n
        n += 1
        return f"{rng.getrandbits(64):016x}{ext}"

    for suite, letter in (("t2v", "t"), ("i2v", "i")):
        for k in range(1, prompts + 1):
            pid = f"{letter}{k:02d}"
            image = name(".jpg") if suite == "i2v" else None
            if image:
                open(os.path.join(clips, image), "wb").write(b"\xff\xd8" + bytes(500))
            for s in (0, 1):
                c = {"A": name(".mp4"), "B": name(".mp4")}
                for side in "AB":
                    open(os.path.join(clips, c[side]), "wb").write(side.encode() * 4000)
                pairs.append({"pair_id": f"{suite}/{pid}-{s}", "suite": suite, "pair": f"{pid}-{s}", "prompt_id": pid,
                              "sample": s, "prompt_zh": f"提示词 {pid}", "prompt_en": f"prompt {pid}", "image": image,
                              "clips": c, "sha1": {"A": f"a{pid}{s}", "B": f"b{pid}{s}"}})
    models = {s: {"A": {"model": "model-a", "run": os.path.join(root, f"runs/a_{s}")},
                  "B": {"model": "model-b", "run": os.path.join(root, f"runs/b_{s}")}} for s in ("t2v", "i2v")}
    json.dump({"suites": models, "pairs": pairs}, open(os.path.join(private, "mapping.json"), "w"))
    open(os.path.join(private, "invite.txt"), "w").write("K7M4QX\n")
    open(os.path.join(private, "admin.txt"), "w").write("admin-key-123\n")
    return pairs


def side_of(store, task, side):
    """Which run the clip on that side of the page is (what a rater cannot know; the test looks it up)."""
    p = next(p for p in store.pairs.values() if "clip/" + p["clips"]["A"] in (task["left"], task["right"]))
    return "A" if task[side] == "clip/" + p["clips"]["A"] else "B"


def answer_for(store, task, prefer, strength=2):
    """-2..2 as the page sends it, for a rater who prefers run `prefer` by `strength` on every aspect."""
    v = -strength if side_of(store, task, "left") == prefer else strength
    return {k: v for k in tally.ASPECTS}


def vote_all(store, clock, rid, prefer):
    n = 0
    while True:
        t = store.next(rid)
        if t is None:
            return n
        clock.t += 30
        store.vote(rid, {"id": t["id"], **answer_for(store, t, prefer), "ended_left": True, "ended_right": True,
                         "viewport_w": 1440, "viewport_h": 900})
        n += 1


def check_blinding_and_checks(root):
    clock = Clock()
    store = server.Store(root, min_seconds=8, clock=clock, rng=random.Random(2))
    try:
        store.join("WRONG")
        raise AssertionError("wrong invite accepted")
    except server.Refused as e:
        assert e.status == 403
    r = store.join("k7m4qx ", "小王\n", device="d1")  # case and spaces do not matter; control characters dropped
    rid = r["id"]
    assert r["name"] == "小王" and store.rater(r["token"])["id"] == rid, r["name"]
    # the resume code continues the same rater (any case, with or without the dash); a wrong one is refused
    for code in (r["resume"], r["resume"].lower(), server.show_code(r["resume"])):
        assert store.join(code)["id"] == rid
    for bad in ("ABCD-EFGH", "", r["resume"][:7]):
        try:
            store.join(bad)
            raise AssertionError(f"accepted {bad!r}")
        except server.Refused as e:
            assert e.status == 403
    assert store.q1("SELECT COUNT(*) FROM raters")[0] == 1
    t = store.next(rid)
    assert set(t) == {"id", "suite", "prompt", "image", "left", "right", "done", "total"}, t
    blob = json.dumps(t)
    assert "model-a" not in blob and "model-b" not in blob and '"A"' not in blob and '"B"' not in blob
    assert store.next(rid)["id"] == t["id"], "a reload must give the same open pair"
    base = {"id": t["id"], **answer_for(store, t, "A"), "ended_left": True, "ended_right": True}
    for bad, msg in (({**base, "motion": None}, "运动与物理"), ({**base, "overall": 3}, "整体"),
                     ({**base, "quality": True}, "画面质量"), ({**base, "ended_right": False}, "完整看一遍"),
                     (base, "太快")):
        try:
            store.vote(rid, bad)
            raise AssertionError(f"accepted: {bad}")
        except server.Refused as e:
            assert e.status == 400 and msg in e.message, (e.message, msg)
    clock.t += 9
    store.vote(rid, {**base, "reason": "左边手变形\x00了" + "x" * 400})
    try:
        store.vote(rid, base)
        raise AssertionError("voted twice")
    except server.Refused as e:
        assert e.status == 409
    row = store.q1("SELECT * FROM assignments WHERE id = ?", t["id"])
    assert row["status"] == "voted" and len(row["reason"]) == 300 and "\x00" not in row["reason"]
    t2 = store.next(rid)
    assert t2["id"] != t["id"] and t2["done"] == 1
    try:
        store.skip(rid, {"id": t2["id"], "reason": "nope"})
        raise AssertionError("bad skip reason accepted")
    except server.Refused as e:
        assert e.status == 400
    store.skip(rid, {"id": t2["id"], "reason": "play"})
    seen = {store.q1("SELECT pair_id FROM assignments WHERE id = ?", x)[0] for x in (t["id"], t2["id"])}
    other = store.join("K7M4QX")["id"]
    try:
        store.vote(other, {**base, "id": store.next(rid)["id"]})
        raise AssertionError("voted on another rater's pair")
    except server.Refused as e:
        assert e.status == 404
    # a rater is never given a pair they voted on or skipped, except as a repeat
    for _ in range(5):
        x = store.next(rid)
        assert store.q1("SELECT pair_id FROM assignments WHERE id = ?", x["id"])[0] not in seen
        clock.t += 10
        store.vote(rid, {"id": x["id"], **answer_for(store, x, "A"), "ended_left": True, "ended_right": True,
                         "viewport_w": 10 ** 400, "viewport_h": -5})
    assert tuple(store.q1("SELECT viewport_w, viewport_h FROM assignments WHERE id = ?", x["id"])) == (100000, 0)
    store.db.close()


def check_balance(root):
    """Pairs go to the least-voted first: 30 votes from 3 raters over 40 pairs put at most one vote on any pair."""
    clock = Clock()
    store = server.Store(root, min_seconds=0, clock=clock, rng=random.Random(3))
    raters = [store.join("K7M4QX")["id"] for _ in range(3)]
    for _ in range(10):
        for rid in raters:
            t = store.next(rid)
            clock.t += 1
            store.vote(rid, {"id": t["id"], **answer_for(store, t, "B"), "ended_left": True, "ended_right": True})
    per = store.q("SELECT pair_id, COUNT(*) FROM assignments WHERE status = 'voted' GROUP BY pair_id")
    assert len(per) == 30 and max(c for _, c in per) == 1, per
    store.db.close()


def check_oracle(root, prefer):
    """Four raters who always prefer `prefer`, whichever side it is on: every aspect goes to it, every label too."""
    clock = Clock()
    store = server.Store(root, min_seconds=0, clock=clock, rng=random.Random(4))
    raters = [store.join("K7M4QX", f"r{i}")["id"] for i in range(4)]
    for rid in raters:
        n = vote_all(store, clock, rid, prefer)
        assert n == 2 * 2 * PROMPTS + (2 * 2 * PROMPTS) // server.REPEAT_EVERY, n  # every pair, plus the repeats
    rows = store.rows()
    reps = [r for r in rows if r["repeat_of"] is not None]
    assert len(reps) == 4 * (40 // server.REPEAT_EVERY), len(reps)
    by_id = {r["id"]: r for r in rows}
    assert all(by_id[r["repeat_of"]]["pair_id"] == r["pair_id"] for r in reps)
    assert all(by_id[r["repeat_of"]]["left_model"] != r["left_model"] for r in reps), "repeats swap the sides"
    per_pair = {}
    for r in rows:
        if r["repeat_of"] is None:
            per_pair.setdefault(r["pair_id"], []).append(r["left_model"])
    assert all(sorted(v) == ["A", "A", "B", "B"] for v in per_pair.values()), "each run on the left for half the raters"
    assert store.progress() == {"pairs": 40, "votes": 160, "raters": 4, "full": 40, "min_raters": 3}
    store.db.close()

    r = export.build(root)
    want = 0.0 if prefer == "A" else 1.0
    for suite in ("t2v", "i2v", "all"):
        for k in tally.ASPECTS:
            x = r["summary"][suite][k]
            assert x["win_rate_b"] == want and x["votes"] == (160 if suite == "all" else 80), (suite, k, x)
            ci = x["ci"]
            assert ci and (ci[1] < 0.5 if prefer == "A" else ci[0] > 0.5), (suite, k, ci)
            assert export.verdict(ci, x["prompts"], "model-a", "model-b") == f"model-{prefer.lower()} 更好"
    assert r["consistency"]["rate"] == 1.0 and r["consistency"]["repeats"] == 16
    assert r["agreement"]["rate"] == 1.0
    for suite in ("t2v", "i2v"):
        lab = r["labels"][suite]
        assert len(lab) == 2 * PROMPTS
        for pair, dims in lab.items():
            assert set(dims) == set(pairwise.DIMS[suite]) | {"overall"}, (pair, dims)
            assert set(dims.values()) == {prefer}, (pair, dims)
    out = os.path.join(root, "out")
    export.main(["--data", root, "--out", out])
    rep = open(os.path.join(out, "report.md"), encoding="utf-8").read()
    assert f"model-{prefer.lower()} 更好" in rep and "↑" in rep
    h = json.load(open(os.path.join(out, "human_t2v.json"), encoding="utf-8"))
    assert h["t01-0"]["physics"] == prefer and h["t01-0"]["overall"] == prefer

    # --human-into: only into a comparison of the same runs in the same order whose judged pairs have the same videos,
    # never over an existing file or through a link, and nothing written unless every target passes
    dirs = {k: os.path.join(root, "pw_" + k) for k in ("good", "good2", "swapped", "stale")}
    for k, d in dirs.items():
        a, b = ("b", "a") if k == "swapped" else ("a", "b")
        os.makedirs(os.path.join(d, "pairs"))
        json.dump({"suite": "t2v", "a": {"dir": os.path.join(root, f"runs/{a}_t2v")},
                   "b": {"dir": os.path.join(root, f"runs/{b}_t2v")}}, open(os.path.join(d, "meta.json"), "w"))
        sha = {"A": "at010", "B": "bt010" if k != "stale" else "regenerated"}
        json.dump({"pair": "t01-0", "sha1": sha}, open(os.path.join(d, "pairs", "t01-0.json"), "w"))
    good = dirs["good"]
    export.main(["--data", root, "--out", out, "--human-into", f"t2v={good}"])
    assert json.load(open(os.path.join(good, "human.json")))["t01-0"]["overall"] == prefer
    for args in (["--human-into", f"t2v={good}"], ["--human-into", f"t2v={dirs['swapped']}"],
                 ["--human-into", f"t2v={dirs['stale']}"], ["--human-into", f"i2v={good}", "--overwrite"],
                 ["--human-into", "t2v"], ["--human-into", f"t2v={dirs['good2']}", "--human-into", f"t2v={dirs['stale']}"]):
        try:
            export.main(["--data", root, "--out", out, *args])
            raise AssertionError(f"accepted {args}")
        except SystemExit as e:
            assert e.code not in (0, None), args
    for k in ("swapped", "stale", "good2"):
        assert not os.path.exists(os.path.join(dirs[k], "human.json")), k
    export.main(["--data", root, "--out", out, "--human-into", f"t2v={good}", "--overwrite"])
    victim = os.path.join(root, "victim.txt")
    open(victim, "w").write("keep")
    os.remove(os.path.join(good, "human.json"))
    os.symlink(victim, os.path.join(good, "human.json"))
    try:
        export.main(["--data", root, "--out", out, "--human-into", f"t2v={good}", "--overwrite"])
        raise AssertionError("wrote through a symbolic link")
    except SystemExit as e:
        assert e.code not in (0, None)
    assert open(victim).read() == "keep"


def check_labels():
    """Median of the raters' sides: strength does not count; one 'A' and one 'B' among three makes the middle one."""
    def v(pair, rater, x):
        return {"suite": "t2v", "pair": pair, "pair_id": "t2v/" + pair, "prompt_id": pair[:3], "rater": rater,
                "b": {k: x for k in tally.ASPECTS}}
    votes = ([v("t01-0", i, x) for i, x in enumerate([-2, 1, 1])] + [v("t02-0", i, x) for i, x in enumerate([-1, 0, 2])]
             + [v("t03-0", i, x) for i, x in enumerate([-1, -1, 0, 0])] + [v("t04-0", i, x) for i, x in enumerate([1, 2])])
    lab = tally.labels(votes, 3)["t2v"]
    assert lab["t01-0"]["overall"] == "B" and lab["t02-0"]["overall"] == "tie" and lab["t03-0"]["overall"] == "A"
    assert "t04-0" not in lab, "two raters are not enough"


def check_rater_interval():
    """Two raters who always disagree: every prompt averages 50%, so resampling prompts alone gives a zero-width
    interval; resampling raters as well must show how much the result hangs on who voted."""
    votes = [{"suite": "t2v", "prompt_id": f"t{k:02d}", "rater": r, "b": {"overall": 1 if r == 1 else -1}}
             for k in range(20) for r in (1, 2)]
    ci = export.two_way(votes, "overall")
    assert ci and ci[1] - ci[0] > 0.3, ci
    assert export.two_way(votes[:10], "overall") is None, "fewer than 10 prompts: no interval"


def check_models():
    same = {s: {"A": {"model": "kling"}, "B": {"model": "magi"}} for s in ("t2v", "i2v")}
    assert prepare.check_models(same) is None
    flipped = {"t2v": same["t2v"], "i2v": {"A": {"model": "magi"}, "B": {"model": "kling"}}}
    assert prepare.check_models(flipped), "the pooled rows would mix directions"


def check_dims_cover_judge():
    for suite in ("t2v", "i2v"):
        ds = [d for v in tally.DIMS[suite].values() for d in v]
        assert sorted(ds) == sorted(pairwise.DIMS[suite]), (suite, ds)


async def check_http(root):
    from aiohttp.test_utils import TestClient, TestServer

    clock = Clock()
    store = server.Store(root, min_seconds=0, clock=clock, rng=random.Random(5))
    app = server.make_app(store)
    async with TestClient(TestServer(app)) as c, TestClient(TestServer(server.make_app(store))) as anon:
        r = await c.get("/")
        assert r.status == 200 and "视频盲评" in await r.text()
        assert "default-src 'self'" in r.headers["Content-Security-Policy"]
        assert (await c.get("/static/app.js")).status == 200
        assert (await c.get("/static/../server.py")).status == 404
        assert (await c.get("/static/server.py")).status == 404
        assert (await c.get("/api/next")).status == 401
        r = await c.post("/api/join", data="code=K7M4QX")
        assert r.status == 415
        r = await c.post("/api/join", json={"code": "nope"})
        assert r.status == 403
        r = await c.post("/api/join", json={"code": "K7M4QX", "name": "tester"})
        assert r.status == 200
        resume = (await r.json())["resume"]
        assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", resume), resume
        assert (await (await c.get("/api/me")).json())["resume"] == resume
        cookie = r.cookies[server.COOKIE]
        assert cookie["httponly"] and cookie["samesite"] == "Lax"
        r = await c.get("/api/next")
        d = await r.json()
        assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
        t = d["task"]
        r = await c.get("/" + t["left"], headers={"Range": "bytes=0-99"})
        assert r.status == 206 and len(await r.read()) == 100
        r = await c.get("/" + t["right"])
        assert r.status == 200 and len(await r.read()) == 4000
        assert (await anon.get("/" + t["left"])).status == 403, "clips need a session"
        assert (await c.get("/clip/..%2Fprivate%2Fmapping.json")).status == 404
        assert (await c.get("/clip/0123456789abcdef.mp4")).status == 404
        assert (await c.get("/private/mapping.json")).status == 404
        assert (await c.get("/votes.sqlite")).status == 404
        body = json.dumps({"id": t["id"], **answer_for(store, t, "A"), "ended_left": True, "ended_right": True,
                           "viewport_w": 1280.5, "viewport_h": float("nan")})  # NaN: Python's JSON accepts it
        r = await c.post("/api/vote", data=body, headers={"Content-Type": "application/json"})
        assert r.status == 200, await r.text()
        row = store.q1("SELECT viewport_w, viewport_h, device FROM assignments WHERE id = ?", t["id"])
        assert tuple(row)[:2] == (1280, None) and len(row["device"]) == 12
        r = await c.get("/api/progress")
        p = await r.json()
        assert p["votes"] == 1 and p["mine"] == 1 and p["pairs"] == 40
        assert (await c.get("/api/admin")).status == 403
        # the same browser joining again with the invite code is a new rater, flagged as the same device
        assert (await c.post("/api/join", json={"code": "K7M4QX"})).status == 200
        r = await c.get("/api/admin", headers={"X-Admin-Key": "admin-key-123"})
        d = await r.json()
        assert r.status == 200 and d["models"]["t2v"]["A"]["model"] == "model-a" and d["progress"]["votes"] == 1
        assert sorted(x["same_device"] for x in d["raters"]) == [[1], [2]], d["raters"]
        for _ in range(server.FAILS[0]):
            await anon.post("/api/join", json={"code": "nope"})
        r = await anon.post("/api/join", json={"code": "K7M4QX"})
        assert r.status == 429, "wrong codes must be rate-limited"
    store.db.close()


def main():
    tmp = tempfile.mkdtemp(prefix="vote_test_")
    try:
        check_dims_cover_judge()
        check_labels()
        check_models()
        check_rater_interval()
        for name, fn in (("blind", check_blinding_and_checks), ("balance", check_balance)):
            d = os.path.join(tmp, name)
            make_data(d)
            fn(d)
        for prefer in "AB":
            d = os.path.join(tmp, "oracle_" + prefer)
            make_data(d)
            check_oracle(d, prefer)
        d = os.path.join(tmp, "http")
        make_data(d)
        asyncio.run(check_http(d))
        db = sqlite3.connect(os.path.join(tmp, "http", "db", "votes.sqlite"))
        assert db.execute("SELECT COUNT(*) FROM raters").fetchone()[0] == 2
    finally:
        shutil.rmtree(tmp)
    print("vote: all checks passed")


if __name__ == "__main__":
    main()
