"""Checks for the static vote (batch/vote/pages.py, pages_static/plan.js, import_codes.py): the published site holds
nothing that says which clip is whose; each person's rounds (run with node, from the page's own plan.js) keep the three
people of a half on the same pairs, cover every pair, alternate sides and bring repeats back swapped; result codes made
by that code come back through import_codes.py and export.py as the run the simulated raters preferred, with the
person (not the browser) as the rater, over several import runs; bad codes are refused. Version 1 codes (groups and
seats) are still read. No videos, no network; the node parts are skipped (with a note) when node is not installed.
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

# people as the page runs them: rounds from buildRound, answers from an oracle that knows which clip is whose, a code
# after every round (or every few rounds), skips, and a second browser for the same person
SIMULATE = r"""
const fs = require("fs");
const P = require(process.argv[1]);
const data = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const side = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));  // clip -> "A" | "B" (the test's secret)
const spec = JSON.parse(process.argv[4]);  // [{p, name, sid, t0, rounds, every, skip: [step...], prefer}]
const items = data.groups.flat();
const out = { codes: [], rounds: {} };
for (const who of spec) {
  const S = { v: 2, sid: who.sid, p: who.p, name: who.name, t0: who.t0, round: 0, cur: [], pos: 0, entries: [],
    sent: 0 };
  const rounds = [];
  for (let r = 0; r < who.rounds; r++) {
    S.round = r;
    S.cur = P.buildRound(data.groups, S, P.mulberry32(P.seedOf(`${S.sid}:${S.round}`)));
    rounds.push(S.cur.map((st) => ({ ...st, k: null })));
    for (const [j, st] of S.cur.entries()) {
      const it = items[st.i], l = P.short(it.clips[st.flip]), rr = P.short(it.clips[1 - st.flip]);
      rounds[r][j].k = S.entries.length;
      const at = S.entries.length * 30;
      if ((who.skip || []).includes(S.entries.length)) {
        S.entries.push({ l, r: rr, at, rep: st.rep, skip: "unclear" });
        continue;
      }
      const v = side[l] === who.prefer ? -2 : 2;
      const a = who.aspects ? [v, -v, v, v] : [v, v, v, v];
      S.entries.push({ l, r: rr, at, sec: 25, a, why: "测试", rep: st.rep });
    }
    if ((r + 1) % (who.every || 1) === 0 || r === who.rounds - 1) {
      out.codes.push({ p: who.p, sid: who.sid, round: r, code: P.resultCode(S, S.sent) });
      S.sent = S.entries.length;
    }
  }
  out.rounds[who.sid] = { p: who.p, rounds, entries: S.entries };
}
console.log(JSON.stringify(out));
"""


def simulate(site, secret_file, spec):
    r = subprocess.run([NODE, "-e", SIMULATE, PLAN_JS, os.path.join(site, "pairs.json"), secret_file, json.dumps(spec)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def secrets_of(root):
    mapping = json.load(open(os.path.join(root, "private", "mapping.json")))
    secret = {c[:-4]: side for p in mapping["pairs"] for side, c in p["clips"].items()}
    sf = os.path.join(root, "secret.json")
    json.dump(secret, open(sf, "w"))
    return mapping, secret, sf


def who(p, rounds=20, prefer="A", **kw):
    return {"p": p, "name": f"人{p}", "sid": f"{p:012x}", "t0": 1.7e12 + p * 1000, "rounds": rounds,
            "prefer": prefer, **kw}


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


def production_site(tmp):
    """A pairs.json of the production shape (20 prompts x 2 samples x 2 suites = 80 pairs in 8 groups) with made-up
    clip names, and its mapping: for the plan checks only (no files)."""
    pairs = []
    for suite in ("t2v", "i2v"):
        for i in range(1, 21):
            for sample in (0, 1):
                pid = f"{suite[0]}{i:02d}"
                tag = f"{suite}{i:02d}{sample}"
                pairs.append({"pair_id": f"{suite}/{pid}-{sample}", "suite": suite, "prompt_id": pid, "sample": sample,
                              "prompt_zh": tag, "image": None,
                              "clips": {"A": f"{tag}a.mp4", "B": f"{tag}b.mp4"}})
    mapping = {"pairs": pairs}
    site = os.path.join(tmp, "prod")
    os.makedirs(site)
    json.dump(pages.site_data(mapping, 8, seed=0, rng=random.Random(2)), open(os.path.join(site, "pairs.json"), "w"))
    secret = {c[:-4]: side for p in pairs for side, c in p["clips"].items()}
    sf = os.path.join(site, "secret.json")
    json.dump(secret, open(sf, "w"))
    return mapping, secret, sf, site


def check_plan(mapping, secret, sf, site):
    """Rounds of every person, all voted (person 3 also skips a few), past the point where every pair is done:
    halves, trio alignment, sides, repeats."""
    n = len(mapping["pairs"])
    rh = n // 2 // 5  # rounds to go through a half
    pair_of = {}
    for p in mapping["pairs"]:
        pair_of[p["clips"]["A"][:-4]] = pair_of[p["clips"]["B"][:-4]] = p
    spec = [who(p, rounds=2 * rh + 6) for p in range(0, 8)]
    spec.append({**who(3, rounds=2 * rh + 6), "sid": "3" * 12, "skip": [0, 7, 13]})
    out = simulate(site, sf, spec)
    new = {}  # person -> [set of pair ids per round]
    first_left = collections.defaultdict(dict)  # pair -> person -> left side of the first vote
    for sid, run in out["rounds"].items():
        p, ent = run["p"], run["entries"]
        skipper = sid == "3" * 12
        firsts, skipped, deliberate = {}, set(), []
        fresh_rounds = []
        for r, steps in enumerate(run["rounds"]):
            assert len(steps) == (6 if r % 2 else 5), (p, r, len(steps))
            here = [pair_of[ent[st["k"]]["l"]]["pair_id"] for st in steps]
            assert len(set(here)) == len(here), (p, r, "a pair twice in one round")
            fresh = set()
            for st in steps:
                e = ent[st["k"]]
                pid = pair_of[e["l"]]["pair_id"]
                if st["rep"] < 0:
                    assert pid not in firsts, (p, r, pid, "a pair new twice")
                    if "skip" in e:
                        skipped.add(pid)
                    else:
                        firsts[pid] = st["k"]
                        if not skipper:
                            first_left[pid][p] = secret[e["l"]]
                    fresh.add(pid)
                else:
                    o = ent[st["rep"]]
                    assert firsts.get(pid) == st["rep"], (p, r, "a repeat points at the first vote of its pair")
                    assert "a" in o, (p, r, "a repeat of a skip")
                    assert e["l"] == o["r"] and e["r"] == o["l"], (p, r, "a repeat swaps the sides")
                    assert st["rep"] < st["k"]
            if r < 2 * rh:
                assert len(fresh) == 5, (p, r, len(fresh))
                if r % 2:  # the deliberate repeat: at least 3 steps after its first vote
                    rep = [st for st in steps if st["rep"] >= 0]
                    assert len(rep) == 1 and rep[0]["rep"] <= min(st["k"] for st in steps) - 3, (p, r)
                    deliberate.append(rep[0]["rep"])
            else:  # all pairs done: only repeats, except pairs skipped the first time round, which come back new
                assert fresh <= skipped, (p, r, fresh - skipped)
            fresh_rounds.append(fresh)
        assert len(deliberate) == len(set(deliberate)), (p, "a first vote repeated deliberately twice")
        assert len(firsts) == n if not skipper else len(firsts) == n, (p, len(firsts))
        if not skipper:
            new[p] = fresh_rounds
    half = {p: set().union(*new[p][:rh]) for p in range(1, 8)}
    for r in range(2 * rh):
        assert new[1][r] == new[2][r] == new[3][r] == new[7][r] and new[4][r] == new[5][r] == new[6][r], r
        assert new[1][r].isdisjoint(new[4][r]) if r < rh else new[1][r] == new[4][r - rh], r
    assert len(half[1]) == len(half[4]) == n // 2 and half[1].isdisjoint(half[4])
    by_id = {p["pair_id"]: p for p in mapping["pairs"]}
    for h in (half[1], half[4]):
        assert collections.Counter(by_id[x]["suite"] for x in h) == {"t2v": n // 4, "i2v": n // 4}
        assert len({(by_id[x]["suite"], by_id[x]["prompt_id"]) for x in h}) == n // 2, "a prompt's samples split"
    for r in range(rh):
        assert {by_id[x]["suite"] for x in new[1][r]} == {"t2v", "i2v"}, "every round mixes the suites"
    for pid, lefts in first_left.items():
        trio = [lefts[p] for p in ((1, 2, 3) if pid in half[1] else (4, 5, 6))]
        assert sorted(collections.Counter(trio).values()) == [1, 2], (pid, trio)
        both = [lefts[p] for p in range(1, 7)]
        assert collections.Counter(both)["A"] == 3, (pid, both)
    firsts0 = [[st["i"] for st in out["rounds"][f"{p:012x}"]["rounds"][0]] for p in (1, 2, 3)]
    assert len({tuple(x) for x in firsts0}) > 1, "each person has an order of their own"


def check_link_repeats():
    rows = [{"id": "b-0000", "pair_id": "x", "status": "skipped", "created": 1.0},
            {"id": "a-0000", "pair_id": "x", "status": "voted", "created": 2.0},  # id sorts before b, time after
            {"id": "c-0000", "pair_id": "x", "status": "voted", "created": 3.0},
            {"id": "c-0001", "pair_id": "x", "status": "skipped", "created": 4.0},
            {"id": "c-0002", "pair_id": "y", "status": "voted", "created": 0.5}]
    assert import_codes.link_repeats(rows) == {"b-0000": None, "a-0000": None, "c-0000": "a-0000",
                                               "c-0001": "a-0000", "c-0002": None}
    assert import_codes.gaps([0, 1, 2, 6, 7, 9]) == ["3-5", "8"] and import_codes.gaps([0, 1]) == []


def people_spec(prefer, rounds):
    spec = [who(p, rounds=rounds, prefer=prefer) for p in range(1, 7)]
    spec[1]["every"] = 3  # copies a code every third round only
    spec[5]["skip"] = [0]  # person 6 skips their first pair: it ends with two raters
    spec[2]["aspects"] = True  # person 3 answers quality the other way round
    # person 5 opens the link in a second browser later, under a slightly different name: the same pairs come again,
    # as (same-side) repeats of the first votes; its session id sorts before the first browser's
    spec.append({**who(5, rounds=1, prefer=prefer), "sid": "0" * 12, "name": "人 5", "t0": 1.7e12 + 10 ** 8})
    return spec


def run_main(argv, want):
    """import_codes.main with its printout, which is returned."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = import_codes.main(argv)
    assert got == want, (got, buf.getvalue())
    return buf.getvalue()


def rows_of(db):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    return con.execute("SELECT a.*, r.token FROM assignments a JOIN raters r ON r.id = a.rater").fetchall()


def check_round_trip(root, site, prefer):
    mapping, secret, sf = secrets_of(root)
    n = len(mapping["pairs"])
    rh = n // 2 // 5  # each person through their half once: three raters on every pair
    out = simulate(site, sf, people_spec(prefer, rh))
    chat = os.path.join(root, "chat.txt")
    with open(chat, "w", encoding="utf-8") as f:  # as pasted from chat: names, times, other text, one code twice
        for i, c in enumerate(out["codes"] + out["codes"][:2]):
            f.write(f"人{c['p']} 12:{i % 60:02d}\n第 {c['round'] + 1} 轮 {c['code']}\n好的\n")
    said = run_main(["--data", root, chat, "--dry-run"], 0)
    assert "names 人 5 / 人5 on one link" in said, said
    db = os.path.join(root, "db", "votes.sqlite")
    assert not os.path.exists(db), "dry run must not write"
    assert import_codes.main(["--data", root, chat]) == 0
    rows = rows_of(db)
    n_entries = sum(len(r["entries"]) for r in out["rounds"].values())
    assert len(rows) == n_entries, (len(rows), n_entries)
    assert len({r["token"] for r in rows}) == 6, "a person is one rater, over two browsers"
    assert import_codes.main(["--data", root, chat]) == 0
    assert len(rows_of(db)) == n_entries, "import is idempotent"
    first = collections.defaultdict(list)
    for r in rows:
        if r["repeat_of"] is None and r["status"] == "voted":
            first[r["pair_id"]].append((r["token"], r["left_model"]))
    for p in mapping["pairs"]:
        f = first[p["pair_id"]]
        assert len({t for t, _ in f}) == len(f), (p["pair_id"], "one first vote per person and pair")
        assert len(f) in (2, 3), (p["pair_id"], f)
        if len(f) == 3:
            assert sorted(collections.Counter(s for _, s in f).values()) == [1, 2], (p["pair_id"], f)
    assert sum(len(f) == 2 for f in first.values()) == 1, "only the pair person 6 skipped lacks a rater"
    by_id = {r["id"]: r for r in rows}
    for r in rows:
        if r["repeat_of"]:
            o = by_id[r["repeat_of"]]
            assert o["pair_id"] == r["pair_id"] and o["token"] == r["token"] and o["repeat_of"] is None
            assert o["status"] == "voted" and o["created"] < r["created"]
    second = [r for r in rows if r["id"].startswith("0" * 12)]
    assert len(second) == 5 and all(r["repeat_of"] for r in second), "the second browser only repeats"
    con = sqlite3.connect(db)
    for token, resume in con.execute("SELECT token, resume FROM raters"):
        assert token.startswith("static-p") and len(resume) != 8, (token, resume)  # never a server resume code
    rep = export.build(root)
    for suite in ("t2v", "i2v", "all"):
        for k in tally.ASPECTS:
            x = rep["summary"][suite][k]
            want = 0.0 if prefer == "A" else 1.0
            if k == "quality":  # person 3 answered it the other way round: 1 of 3 raters on half A
                assert x["win_rate_b"] != want, (suite, k, x)
            else:
                assert x["win_rate_b"] == want, (suite, k, x)
    labelled = sum(len(v) for v in rep["labels"].values())
    assert labelled == n - 1, labelled
    assert {lab["overall"] for v in rep["labels"].values() for lab in v.values()} == {prefer}
    c = rep["consistency"]
    assert c["repeats"] == 6 * (rh // 2) and c["rate"] == 1.0, c  # the second browser's same-side ones not
    return out


def check_runs(root, site, out):
    """The same codes over two import runs, the later browser's code first: the earlier browser's votes, imported
    later, become the first votes and the stored ones are relinked as repeats; the end state is the one-run state."""
    one = {r["id"]: r["repeat_of"] for r in rows_of(os.path.join(root, "db", "votes.sqlite"))}
    root2 = os.path.join(os.path.dirname(root), "data_runs2")
    shutil.copytree(os.path.join(root, "private"), os.path.join(root2, "private"))
    os.makedirs(os.path.join(root2, "db"))
    later = [c for c in out["codes"] if c["sid"] == "0" * 12]
    rest = [c for c in out["codes"] if c["sid"] != "0" * 12]
    f1, f2 = os.path.join(root2, "a.txt"), os.path.join(root2, "b.txt")
    open(f1, "w").write("\n".join(c["code"] for c in later + rest[:5]) + "\n")
    open(f2, "w").write("\n".join(c["code"] for c in rest) + "\n")
    assert import_codes.main(["--data", root2, f1]) == 0
    # a later run with only the newer codes of someone: the steps stored by the first run are not "missing"
    f0 = os.path.join(root2, "c.txt")
    def k_of(c):
        return json.loads(base64.urlsafe_b64decode(c[4:] + "=" * (-len(c[4:]) % 4)))["k"]

    # (codes come in order per person: the earlier codes of this one's browser are in the first run too)
    open(f0, "w").write(next(c["code"] for c in rest[:5] if k_of(c["code"]) > 0) + "\n")
    said = run_main(["--data", root2, f0, "--dry-run"], 0)
    assert "codes missing" not in said, said
    early = {r["id"]: r["repeat_of"] for r in rows_of(os.path.join(root2, "db", "votes.sqlite"))}
    assert sum(1 for i, v in early.items() if i.startswith("0" * 12) and v is None) == 5, "first votes for now"
    assert import_codes.main(["--data", root2, f2]) == 0
    two = {r["id"]: r["repeat_of"] for r in rows_of(os.path.join(root2, "db", "votes.sqlite"))}
    assert two == one, [(i, one.get(i), two.get(i)) for i in set(one) | set(two) if one.get(i) != two.get(i)][:5]


def check_bad_codes(root, out):
    mapping = json.load(open(os.path.join(root, "private", "mapping.json")))
    by_clip = {c: (p, side) for p in mapping["pairs"] for side, c in p["clips"].items()}
    good = out["codes"][0]["code"]
    body = json.loads(base64.urlsafe_b64decode(good[4:] + "=" * (-len(good[4:]) % 4)))

    def code(b):
        return "BV2-" + base64.urlsafe_b64encode(json.dumps(b).encode()).decode().rstrip("=")

    def refused(c, why):
        try:
            import_codes.parse_v2(c, by_clip)
        except import_codes.Bad as e:
            return str(e)
        raise AssertionError(why)

    refused(good[:len(good) // 2], "cut off")
    refused("BV2-" + "A" * 40, "garbage")
    refused("BV1-" + good[4:], "a version 2 body under the version 1 prefix")
    other = next(c[:-4] for c in by_clip if c[:-4] not in body["e"][0][:2])
    assert "not the two clips of one pair" in refused(code({**body, "e": [[body["e"][0][0], other] + body["e"][0][2:]]}),
                                                      "clips of two pairs")
    for change in ({"t0": "x"}, {"p": -1}, {"p": [1]}, {"k": -1}, {"e": None}, {"sid": 7}, {"e": [[1, 2, 3]]},
                   {"e": [body["e"][0][:4] + [3] + body["e"][0][5:]]},
                   {"e": [body["e"][0][:2] + [0, 0, "bored"]]}, {"e": [[body["e"][0][0]] + body["e"][0][:1] + body["e"][0][2:]]}):
        refused(code({**body, **change}), change)
    refused(code({**body, "e": [body["e"][0][:2] + [-1e9] + body["e"][0][3:]]}), "a time far out of range")
    assert import_codes.parse_v2(code({**body, "e": [body["e"][0][:2] + [-5] + body["e"][0][3:]]}), by_clip)[1][0][
        "created"] == body["t0"] / 1000, "a clock set back a little: clamped to the start, not refused"
    # the same session again under another name, then a step that differs from the copy already read: both refused,
    # the genuine code (read first) goes in as it is
    root2 = os.path.join(os.path.dirname(root), "data_bad")
    shutil.copytree(os.path.join(root, "private"), os.path.join(root2, "private"))
    os.makedirs(os.path.join(root2, "db"))
    e0 = body["e"][0]
    flipped = e0[:4] + [-x if x else 2 for x in e0[4:8]] + e0[8:]
    f = os.path.join(root2, "bad.txt")
    open(f, "w").write(good + "\n" + code({**body, "name": "别人"}) + "\n" + code({**body, "e": [flipped]}) + "\n")
    said = run_main(["--data", root2, f], 1)
    assert "session already seen under another link number or name" in said, said
    assert "differs from an earlier copy" in said, said
    rows = rows_of(os.path.join(root2, "db", "votes.sqlite"))
    assert len(rows) == len(body["e"]) and {r["token"] for r in rows} == {f"static-p{body['p']}"}
    r0 = next(r for r in rows if r["id"] == f"{body['sid']}-{body['k']:04d}")
    assert [r0[k] for k in tally.ASPECTS] == e0[4:8], "the copy read first is kept"
    # a code in the middle never arrived: listed with the steps to ask for
    later = [c["code"] for c in out["codes"] if c["sid"] == body["sid"]]
    f = os.path.join(root2, "gap.txt")
    open(f, "w").write(later[0] + "\n" + later[2] + "\n")
    said = run_main(["--data", root2, f, "--dry-run"], 0)
    assert "codes missing" in said and f"{body['sid']}: steps " in said, said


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
        root_v1 = os.path.join(tmp, "data_v1")
        make_data(root_v1)
        check_two_runs(root_v1)
        if not NODE:
            print("vote pages: node not installed, skipped the page-code checks")
        else:
            check_link_repeats()
            check_plan(*production_site(tmp))
            check_plan(*secrets_of(root), site)
            out = check_round_trip(root, site, "A")
            check_runs(root, site, out)
            check_bad_codes(root, out)
            root_b = os.path.join(tmp, "data_b")
            make_data(root_b)
            check_round_trip(root_b, check_site(root_b), "B")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("vote pages: all checks passed")


if __name__ == "__main__":
    main()
