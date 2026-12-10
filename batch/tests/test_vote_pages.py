"""Checks for the static vote (batch/vote/pages.py, pages_static/plan.js, import_codes.py): the published site holds
nothing that says which clip is whose, groups are balanced, every seat sees its group's pairs once plus one swapped
repeat, a pair's raters alternate sides, and result codes made by the page's own code (node) come back through
import_codes.py and export.py as the run the simulated raters preferred. Codes that are cut off, tampered with or sent
twice are handled. No videos, no network; the node part is skipped (with a note) when node is not installed.
Run: python batch/tests/test_vote_pages.py"""
import base64
import collections
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "vote"))
sys.path.insert(0, HERE)
import export  # noqa: E402
import import_codes  # noqa: E402
import pages  # noqa: E402
import tally  # noqa: E402
from test_vote import make_data  # noqa: E402

PLAN_JS = os.path.join(HERE, "..", "vote", "pages_static", "plan.js")
NODE = shutil.which("node")

SIMULATE = r"""
const fs = require("fs");
const { plan, resultCode } = require(process.argv[1]);
const data = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const side = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));  // clip -> "A" | "B" (the test's secret)
const prefer = process.argv[4], seats = Number(process.argv[5]);
const short = (p) => p.replace(/^c\//, "").replace(/\.mp4$/, "");
const codes = [];
data.groups.forEach((items, gi) => {
  for (let s = 1; s <= seats; s++) {
    const g = gi + 1, steps = plan(items.length, g, s);
    const S = { sid: (g * 100 + s).toString(16).padStart(12, "0"), name: `r${g}-${s}`, g, s, t0: 1.7e12,
      votes: [], skips: [] };
    for (const st of steps) {
      const it = items[st.i], left = it.clips[st.flip], right = it.clips[1 - st.flip];
      const v = side[short(left)] === prefer ? -2 : 2;
      S.votes.push({ l: short(left), r: short(right), a: [v, v, v, v], sec: 30, why: "测试", rep: st.rep, vw: 1440,
        vh: 900 });
    }
    codes.push(resultCode(S, steps.length));
  }
});
console.log(codes.join("\n"));
"""

PLAN_CHECK = r"""
const { plan } = require(process.argv[1]);
const out = [];
for (let g = 1; g <= 8; g++) for (let s = 1; s <= 6; s++) out.push({ g, s, steps: plan(10, g, s) });
console.log(JSON.stringify(out));
"""


def check_site(root):
    mapping = json.load(open(os.path.join(root, "private", "mapping.json")))
    data = pages.site_data(mapping, 4, seed=0, rng=random.Random(1))
    blob = json.dumps(data)
    assert "model-" not in blob and '"A"' not in blob and '"B"' not in blob, "the site must not say which is whose"
    pairs = {(p["clips"]["A"], p["clips"]["B"]): p for p in mapping["pairs"]}
    seen, first_is_a = set(), 0
    for g in data["groups"]:
        assert collections.Counter(it["suite"] for it in g) == {"文生视频": 5, "图生视频": 5}, g
        prompts = set()
        for it in g:
            c = [x[2:] for x in it["clips"]]
            p = pairs.get(tuple(c)) or pairs.get(tuple(reversed(c)))
            assert p, it
            first_is_a += c[0] == p["clips"]["A"]
            seen.add(p["pair_id"])
            assert p["prompt_id"] not in prompts, "a prompt's two samples must sit in different groups"
            prompts.add(p["prompt_id"])
    assert len(seen) == len(mapping["pairs"]) == 40
    assert 10 <= first_is_a <= 30, f"clip order must be random, A first {first_is_a}/40"
    out = os.path.join(root, "site")
    pages.main(["--data", root, "--out", out, "--groups", "4"])
    for f in ("index.html", "plan.js", "app.js", "style.css", "pairs.json", ".nojekyll", "README.md"):
        assert os.path.exists(os.path.join(out, f)), f
    assert len(os.listdir(os.path.join(out, "c"))) == 80 + 10  # clips + input images
    for f in ("index.html", "app.js", "plan.js", "pairs.json", "README.md"):
        text = open(os.path.join(out, f), encoding="utf-8").read()
        assert "model-a" not in text and "model-b" not in text, f
    first = json.load(open(os.path.join(out, "pairs.json")))
    assert re.fullmatch(r"[0-9a-f]{8}", first["build"])
    pages.main(["--data", root, "--out", out, "--groups", "4"])  # e.g. after a text fix: saved progress still fits
    assert json.load(open(os.path.join(out, "pairs.json"))) == first
    pages.main(["--data", root, "--out", out, "--groups", "4", "--new-deal"])
    again = json.load(open(os.path.join(out, "pairs.json")))
    assert again["build"] != first["build"] and pages.same_deal(again, first) and again != first
    pages.main(["--data", root, "--out", out, "--groups", "4"])
    assert json.load(open(os.path.join(out, "pairs.json"))) == again
    return out


def check_plan():
    steps = json.loads(subprocess.run([NODE, "-e", PLAN_CHECK, PLAN_JS], capture_output=True, text=True,
                                      check=True).stdout)
    flips = collections.defaultdict(list)
    for x in steps:
        st = x["steps"]
        first = [s for s in st if not s["rep"]]
        assert sorted(s["i"] for s in first) == list(range(10)), x
        reps = [s for s in st if s["rep"]]
        assert len(reps) == 1 and st[-1]["rep"], x
        orig = next(k for k, s in enumerate(st) if s["i"] == reps[0]["i"] and not s["rep"])
        assert orig <= len(st) - 1 - 4 and st[orig]["flip"] != reps[0]["flip"], (x, orig)
        for s in first:
            flips[(x["g"], s["i"])].append(s["flip"])
    for k, f in flips.items():
        assert all(f[j] != f[j + 1] for j in range(len(f) - 1)), (k, f)
    orders = {tuple(s["i"] for s in x["steps"]) for x in steps}
    assert len(orders) > 40, "seats should not all share one order"


def check_round_trip(root, site, prefer):
    mapping = json.load(open(os.path.join(root, "private", "mapping.json")))
    secret = {c[:-4]: side for p in mapping["pairs"] for side, c in p["clips"].items()}
    sf = os.path.join(root, "secret.json")
    json.dump(secret, open(sf, "w"))
    codes = subprocess.run([NODE, "-e", SIMULATE, PLAN_JS, os.path.join(site, "pairs.json"), sf, prefer, "3"],
                           capture_output=True, text=True, check=True).stdout
    chat = os.path.join(root, "chat.txt")
    with open(chat, "w", encoding="utf-8") as f:  # as pasted from chat: names, times, other text around the codes
        for i, c in enumerate(codes.split()):
            f.write(f"小{i} 12:0{i % 10}\n这是我的结果 {c}\n谢谢\n")
    assert import_codes.main(["--data", root, chat, "--dry-run"]) == 0
    assert not os.path.exists(os.path.join(root, "db", "votes.sqlite")), "dry run must not write"
    assert import_codes.main(["--data", root, chat]) == 0
    db = os.path.join(root, "db", "votes.sqlite")
    n = sqlite3.connect(db).execute("SELECT COUNT(*) FROM assignments").fetchone()[0]
    assert n == 4 * 3 * 11, n
    assert import_codes.main(["--data", root, chat]) == 0
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == n, "import is idempotent"
    r = export.build(root)
    for suite in ("t2v", "i2v", "all"):
        for k in tally.ASPECTS:
            x = r["summary"][suite][k]
            assert x["win_rate_b"] == (0.0 if prefer == "A" else 1.0), (suite, k, x)
    for suite in ("t2v", "i2v"):
        assert len(r["labels"][suite]) == 20
        assert {v for lab in r["labels"][suite].values() for v in lab.values()} == {prefer}
    assert r["consistency"]["repeats"] == 12 and r["consistency"]["rate"] == 1.0
    per_pair = collections.Counter()
    for row in sqlite3.connect(db).execute("SELECT pair_id, left_model FROM assignments WHERE repeat_of IS NULL"):
        per_pair[row] += 1
    for p in mapping["pairs"]:
        a, b = per_pair[(p["pair_id"], "A")], per_pair[(p["pair_id"], "B")]
        assert a + b == 3 and abs(a - b) == 1, (p["pair_id"], a, b)
    return codes.split()


def check_bad_codes(root, codes):
    mapping = json.load(open(os.path.join(root, "private", "mapping.json")))
    by_clip = {c: (p, side) for p in mapping["pairs"] for side, c in p["clips"].items()}
    good = codes[0]
    for bad, why in ((good[:len(good) // 2], "cut off"), ("BV1-" + "A" * 40, "garbage")):
        try:
            import_codes.parse(bad, by_clip)
            raise AssertionError(why)
        except import_codes.Bad:
            pass
    body = json.loads(base64.urlsafe_b64decode(good[4:] + "=" * (-len(good[4:]) % 4)))
    other = next(c[:-4] for c in by_clip if c[:-4] not in (body["votes"][0]["l"], body["votes"][0]["r"]))
    body["votes"][0]["r"] = other  # two clips of different pairs
    tampered = "BV1-" + base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    try:
        import_codes.parse(tampered, by_clip)
        raise AssertionError("clips of two pairs accepted")
    except import_codes.Bad as e:
        assert "not the two clips of one pair" in str(e)
    # the same session sent twice, first part-way: the longer one counts
    body = json.loads(base64.urlsafe_b64decode(codes[1][4:] + "=" * (-len(codes[1][4:]) % 4)))
    body["sid"] = "f" * 12
    full = "BV1-" + base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    body["votes"] = body["votes"][:4]
    part = "BV1-" + base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    f = os.path.join(root, "twice.txt")
    open(f, "w").write(part + "\n" + full + "\n" + part + "\n")
    assert import_codes.main(["--data", root, f]) == 0
    db = sqlite3.connect(os.path.join(root, "db", "votes.sqlite"))
    rid = db.execute("SELECT id FROM raters WHERE token = ?", ("static-" + "f" * 12,)).fetchone()[0]
    assert db.execute("SELECT COUNT(*) FROM assignments WHERE rater = ?", (rid,)).fetchone()[0] == 11


def _code(body):
    return "BV1-" + base64.urlsafe_b64encode(json.dumps(body, ensure_ascii=False).encode()).decode().rstrip("=")


def check_two_runs(root):
    """A session with skips and repeats, sent part-way and then in full, imported in two runs: nothing is lost or
    doubled, repeats point at their own pair, the four answers land in their own columns. Hand-edited codes of the
    right shape but wrong types are refused, not fatal."""
    m = json.load(open(os.path.join(root, "private", "mapping.json")))
    P = m["pairs"][:8]

    def ent(p, left, a=None, why=None, rep=False):
        lc, rc = (p["clips"]["A"], p["clips"]["B"]) if left == "A" else (p["clips"]["B"], p["clips"]["A"])
        e = {"l": lc[:-4], "r": rc[:-4], "rep": rep}
        if a is not None:
            e.update(a=a, sec=20, why="", vw=1440, vh=900)
        else:
            e["why"] = why
        return e

    def body(votes, skips):
        return {"v": 1, "sid": "0123456789ab", "name": "跨天", "g": 1, "s": 1, "t0": 1.7e12, "n": 10,
                "votes": votes, "skips": skips}

    def ans(i):  # as seen: overall, quality, motion, prompt; different for every pair and aspect
        return [(i + j) % 5 - 2 for j in range(4)]
    # part 1: votes p0 p1 p3, skips p2 (finished early)
    v1 = [ent(P[0], "A", ans(0)), ent(P[1], "B", ans(1)), ent(P[3], "A", ans(3))]
    s1 = [ent(P[2], "B", why="play")]
    # part 2 (went back): votes p4 p5, the repeat of p3 (sides swapped), skips p6 and the repeat of p2 is voted
    v2 = v1 + [ent(P[4], "B", ans(4)), ent(P[5], "A", ans(5)), ent(P[3], "B", ans(7), rep=True),
               ent(P[2], "A", ans(8), rep=True)]
    s2 = s1 + [ent(P[6], "A", why="unclear")]
    day1, day2 = os.path.join(root, "day1.txt"), os.path.join(root, "day2.txt")
    open(day1, "w", encoding="utf-8").write(_code(body(v1, s1)) + "\n")
    open(day2, "w", encoding="utf-8").write(_code(body(v1, s1)) + "\n" + _code(body(v2, s2)) + "\n")
    assert import_codes.main(["--data", root, day1]) == 0
    assert import_codes.main(["--data", root, day2]) == 0
    db = sqlite3.connect(os.path.join(root, "db", "votes.sqlite"))
    db.row_factory = sqlite3.Row
    rid = db.execute("SELECT id FROM raters WHERE token = ?", ("static-0123456789ab",)).fetchone()[0]
    rows = db.execute("SELECT * FROM assignments WHERE rater = ?", (rid,)).fetchall()
    by = {(r["pair_id"], r["id"].endswith("-r")): r for r in rows}
    pid = [p["pair_id"] for p in P]
    assert len(rows) == 9 == len(by), [(r["id"], r["status"]) for r in rows]
    for i, left in ((0, "A"), (1, "B"), (3, "A"), (4, "B"), (5, "A")):
        r = by[(pid[i], False)]
        assert r["status"] == "voted" and r["repeat_of"] is None and r["left_model"] == left, dict(r)
        assert [r[k] for k in tally.ASPECTS] == ans(i), dict(r)
    for i in (2, 6):
        assert by[(pid[i], False)]["status"] == "skipped"
    rep3 = by[(pid[3], True)]
    assert rep3["repeat_of"] == by[(pid[3], False)]["id"] and rep3["left_model"] == "B", dict(rep3)
    assert [rep3[k] for k in tally.ASPECTS] == ans(7)
    rep2 = by[(pid[2], True)]  # its original was skipped: a first vote
    assert rep2["status"] == "voted" and rep2["repeat_of"] is None and [rep2[k] for k in tally.ASPECTS] == ans(8)
    first = [r for r in tally.first_votes([dict(r) for r in rows])]
    assert len(first) == 6, len(first)
    assert tally.consistency([dict(r) for r in rows])["repeats"] == 1
    # a skipped repeat points at its voted original and is not a vote
    other = {**body([ent(P[0], "B", ans(0))], [ent(P[0], "A", why="other", rep=True)]), "sid": "0123456789ac"}
    f = os.path.join(root, "skiprep.txt")
    open(f, "w").write(_code(other) + "\n")
    assert import_codes.main(["--data", root, f]) == 0
    rows = db.execute("SELECT a.* FROM assignments a JOIN raters r ON r.id = a.rater WHERE r.token = ?",
                      ("static-0123456789ac",)).fetchall()
    orig = next(r for r in rows if not r["id"].endswith("-r"))
    srep = next(r for r in rows if r["id"].endswith("-r"))
    assert len(rows) == 2 and srep["status"] == "skipped" and srep["repeat_of"] == orig["id"], [dict(r) for r in rows]
    # refused, and the good code in the same file still goes in: a pair twice, wrong types, out-of-range numbers
    deep = "[" * 100000 + "]" * 100000
    edits = [{"votes": v1 + [ent(P[1], "A", ans(1))]}, {"skips": s1 + [ent(P[2], "A", why="play")]},
             {"t0": [1]}, {"t0": 10 ** 30}, {"g": [1]}, {"s": 0}, {"votes": ["x"]}, {"votes": None},
             {"sid": 123456789012}]
    good = {**body(v1, s1), "sid": "00000000beef"}
    for i, change in enumerate(edits):
        f = os.path.join(root, "edited.txt")
        sid = f"fedcba98{i:04d}"
        open(f, "w").write(_code({**body(v1, s1), **change, "sid": change.get("sid", sid)}) + "\n" + _code(good) + "\n")
        assert import_codes.main(["--data", root, f]) == 1, change
        assert not db.execute("SELECT 1 FROM raters WHERE token = ?", ("static-" + sid,)).fetchone(), change
        assert db.execute("SELECT 1 FROM raters WHERE token = ?", ("static-00000000beef",)).fetchone(), change
    huge = {**body([{**ent(P[0], "A", ans(0)), "vw": 10 ** 30, "vh": -5}], []), "sid": "0123456789ad"}
    open(f, "w").write(_code(huge) + "\n" + "BV1-" + base64.urlsafe_b64encode(deep.encode()).decode() + "\n")
    assert import_codes.main(["--data", root, f]) == 1  # the nested one is refused, the huge viewport dropped
    r = db.execute("SELECT a.viewport_w, a.viewport_h FROM assignments a JOIN raters r ON r.id = a.rater "
                   "WHERE r.token = ?", ("static-0123456789ad",)).fetchone()
    assert tuple(r) == (None, None), tuple(r)


def main():
    tmp = tempfile.mkdtemp(prefix="vote_pages_test_")
    try:
        root = os.path.join(tmp, "data")
        make_data(root)
        site = check_site(root)
        root_runs = os.path.join(tmp, "data_runs")
        make_data(root_runs)
        check_two_runs(root_runs)
        if not NODE:
            print("vote pages: node not installed, skipped the page-code checks")
        else:
            check_plan()
            codes = check_round_trip(root, site, "A")
            check_bad_codes(root, codes)
            root_b = os.path.join(tmp, "data_b")
            make_data(root_b)
            check_round_trip(root_b, check_site(root_b), "B")
    finally:
        shutil.rmtree(tmp)
    print("vote pages: all checks passed")


if __name__ == "__main__":
    main()
