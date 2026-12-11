"""Checks for the static vote (batch/vote/pages.py, pages_static/plan.js, import_codes.py): the published site holds
nothing that says which clip is whose; each person's list (run with node, from the page's own plan.js) gives the three
people of a half the same pairs, every pair three raters, alternating sides, and repeats swapped; result files made by
that code (also pasted into a chat, tabs turned into spaces) come back through import_codes.py and export.py as the
run the simulated raters preferred, with the person (not the browser) as the rater, over several import runs; bad
files are refused. Version 2 and 1 codes are still read. No videos, no network; the node parts are skipped (with a
note) when node is not installed.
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

# people as the page runs them: the list from planOf, the sides from sidesOf, answers from an oracle that knows which
# clip is whose, skips, result files (resultText) part-way and at the end, and a second browser for the same person
SIMULATE = r"""
const fs = require("fs");
const P = require(process.argv[1]);
const data = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const side = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));  // clip -> "A" | "B" (the test's secret)
const spec = JSON.parse(process.argv[4]);  // [{p, name, sid, t0, upto, files: [steps], skip: [steps], prefer, aspects}]
const items = data.groups.flat();
const out = { files: [], runs: {} };
for (const who of spec) {
  const plan = P.planOf(data.groups, who.p, who.sid);
  const S = { v: 3, sid: who.sid, p: who.p, name: who.name, t0: who.t0, entries: [] };
  const upto = Math.min(who.upto == null ? plan.length : who.upto, plan.length);
  const files = new Set([...(who.files || []), upto]);
  for (let k = 0; k < upto; k++) {
    const { left, right } = P.sidesOf(items, plan[k], S.entries);
    const l = P.short(left), r = P.short(right);
    const at = k * 30;
    if ((who.skip || []).includes(k)) {
      S.entries.push({ l, r, at, skip: "unclear" });
    } else {
      const v = side[l] === who.prefer ? -2 : 2;
      S.entries.push({ l, r, at, sec: 25, a: who.aspects ? [v, -v, v, v] : [v, v, v, v],
        why: k % 7 ? "测试" : "右边\t手 变形\n了 😀\x0c尾\x85巴　完" });
    }
    if (files.has(k + 1)) out.files.push({ p: who.p, sid: who.sid, n: k + 1, text: P.resultText(S, plan.length) });
  }
  out.runs[who.sid] = { p: who.p, plan, entries: S.entries };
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


def who(p, prefer="A", **kw):
    return {"p": p, "name": f"人{p}", "sid": f"{p:012x}", "t0": 1.7e12 + p * 1000, "prefer": prefer, **kw}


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
    """Every person's whole list, all voted (a second person 3 also skips a few): halves, trio alignment, sides,
    repeats."""
    n = len(mapping["pairs"])
    pair_of = {}
    for p in mapping["pairs"]:
        pair_of[p["clips"]["A"][:-4]] = pair_of[p["clips"]["B"][:-4]] = p
    spec = [who(p) for p in range(1, 8)] + [{**who(3), "sid": "3" * 12, "skip": [0, 7, 13]}]
    out = simulate(site, sf, spec)
    blocks = -(-(n // 2) // 10)
    new, first_left, orders = {}, collections.defaultdict(dict), {}
    for sid, run in out["runs"].items():
        p, plan, ent = run["p"], run["plan"], run["entries"]
        assert len(plan) == len(ent) == n // 2 + blocks - 1, (p, len(plan))
        skipper = sid == "3" * 12
        firsts, reps = {}, []
        for k, (st, e) in enumerate(zip(plan, ent)):
            pid = pair_of[e["l"]]["pair_id"]
            if st["rep"] < 0:
                assert pid not in firsts, (p, k, pid, "a pair new twice")
                firsts[pid] = k
                if not skipper:
                    first_left[pid][p] = secret[e["l"]]
            else:
                o = ent[st["rep"]]
                assert firsts.get(pid) == st["rep"], (p, k, "a repeat points at its pair's first showing")
                assert k - st["rep"] >= 5, (p, k, st["rep"], "a repeat comes well after its pair")
                if "a" in o:
                    assert e["l"] == o["r"] and e["r"] == o["l"], (p, k, "a repeat swaps the sides")
                reps.append(st["rep"])
        assert len(reps) == blocks - 1 == len(set(reps)), (p, reps)
        if not skipper:
            new[p] = set(firsts)
            orders[p] = [st["i"] for st in plan]
    by_id = {p["pair_id"]: p for p in mapping["pairs"]}
    assert new[1] == new[2] == new[3] == new[7] and new[4] == new[5] == new[6], "a half's three get the same pairs"
    assert len(new[1]) == len(new[4]) == n // 2 and new[1].isdisjoint(new[4])
    for h in (new[1], new[4]):
        assert collections.Counter(by_id[x]["suite"] for x in h) == {"t2v": n // 4, "i2v": n // 4}
        assert len({(by_id[x]["suite"], by_id[x]["prompt_id"]) for x in h}) == n // 2, "a prompt once per person"
    for pid, lefts in first_left.items():
        trio = [lefts[p] for p in ((1, 2, 3) if pid in new[1] else (4, 5, 6))]
        assert sorted(collections.Counter(trio).values()) == [1, 2], (pid, trio)
    assert len({tuple(orders[p]) for p in (1, 2, 3)}) == 3, "each person has an order of their own"


def check_uneven(mapping, secret, sf, site):
    """Groups that split the pairs into halves of different sizes (6 or 7 groups of 80 pairs): still three raters on
    every pair."""
    for groups in (6, 7):
        data = pages.site_data(mapping, groups, seed=0, rng=random.Random(groups))
        json.dump(data, open(os.path.join(site, "pairs.json"), "w"))
        out = simulate(site, sf, [who(p) for p in range(1, 7)])
        raters = collections.Counter()
        for run in out["runs"].values():
            raters.update({keyof(e) for e in run["entries"]})
        assert set(raters.values()) == {3} and len(raters) == len(mapping["pairs"]), (groups, raters)


def keyof(e):
    return tuple(sorted((e["l"], e["r"])))


def check_link_repeats():
    rows = [{"id": "b-0000", "pair_id": "x", "status": "skipped", "created": 1.0},
            {"id": "a-0000", "pair_id": "x", "status": "voted", "created": 2.0},  # id sorts before b, time after
            {"id": "c-0000", "pair_id": "x", "status": "voted", "created": 3.0},
            {"id": "c-0001", "pair_id": "x", "status": "skipped", "created": 4.0},
            {"id": "c-0002", "pair_id": "y", "status": "voted", "created": 0.5}]
    assert import_codes.link_repeats(rows) == {"b-0000": None, "a-0000": None, "c-0000": "a-0000",
                                               "c-0001": "a-0000", "c-0002": None}
    assert import_codes.gaps([0, 1, 2, 6, 7, 9]) == ["3-5", "8"] and import_codes.gaps([0, 1]) == []
    assert import_codes.gaps([0, 1, 2], 6) == ["3-5"] and import_codes.gaps([], 2) == ["0-1"]
    assert import_codes.clean("张\u3000三\x00", 20) == "张 三"


def people_spec(prefer):
    spec = [who(p, prefer=prefer) for p in range(1, 7)]
    spec[1]["files"] = [10]  # person 2 also sends a file part-way
    spec[5]["skip"] = [1]  # person 6 skips their second pair
    spec[2]["aspects"] = True  # person 3 answers quality the other way round
    # person 5 opens the link in a second browser later, under a slightly different name, and does 5 pairs: pairs
    # they did already, stored as (same-side) repeats of the first votes; its session id sorts before the first one's
    spec.append({**who(5, prefer=prefer), "sid": "0" * 12, "name": "人 5", "t0": 1.7e12 + 10 ** 8, "upto": 5})
    return spec


def write_results(root, out):
    """The files as received: most as downloaded (BOM, some with CRLF), person 4's pasted into a chat (tabs turned
    into spaces, chat lines around it). Returns the paths."""
    d = os.path.join(root, "results")
    os.makedirs(d, exist_ok=True)
    paths = []
    for i, f in enumerate(out["files"]):
        path = os.path.join(d, f"{i:02d}_{f['p']}_{f['n']}.txt")
        if f["p"] == 4:
            text = "人4 16:02\n" + f["text"].replace("\t", " ") + "好的，收到\n"
        else:
            text = "\ufeff" + (f["text"].replace("\n", "\r\n") if f["p"] == 1 else f["text"])
        open(path, "w", encoding="utf-8", newline="").write(text)
        paths.append(path)
    return paths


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
    out = simulate(site, sf, people_spec(prefer))
    files = write_results(root, out)
    said = run_main(["--data", root, *files, "--dry-run"], 0)
    assert "names 人 5 / 人5 on one link" in said, said
    assert "missing" not in said, said
    db = os.path.join(root, "db", "votes.sqlite")
    assert not os.path.exists(db), "dry run must not write"
    assert import_codes.main(["--data", root, *files]) == 0
    rows = rows_of(db)
    n_entries = sum(len(r["entries"]) for r in out["runs"].values())
    assert len(rows) == n_entries, (len(rows), n_entries)  # the part-way file adds nothing to the whole one
    assert len({r["token"] for r in rows}) == 6, "a person is one rater, over two browsers"
    assert import_codes.main(["--data", root, *files]) == 0
    assert len(rows_of(db)) == n_entries, "import is idempotent"
    by_id = {r["id"]: r for r in rows}
    for sid, run in out["runs"].items():  # every step as the page recorded it, reasons on one line
        for k, e in enumerate(run["entries"]):
            r = by_id[f"{sid}-{k:04d}"]
            if "a" in e:
                assert [r[a] for a in tally.ASPECTS] == e["a"] and r["reason"] == " ".join(e["why"].split()), (sid, k)
            else:
                assert r["status"] == "skipped" and r["skip_reason"] == e["skip"], (sid, k)
    first = collections.defaultdict(list)
    for r in rows:
        if r["repeat_of"] is None and r["status"] == "voted":
            first[r["pair_id"]].append((r["token"], r["left_model"]))
    voted = collections.defaultdict(set)  # pair -> persons with a vote on it
    for run in out["runs"].values():
        for e in run["entries"]:
            if "a" in e:
                voted[next(p["pair_id"] for p in mapping["pairs"] if p["clips"][secret[e["l"]]][:-4] == e["l"])].add(
                    run["p"])
    for p in mapping["pairs"]:
        f = first[p["pair_id"]]
        assert len({t for t, _ in f}) == len(f) == len(voted[p["pair_id"]]), (p["pair_id"], f)
        if len(f) == 3:
            assert sorted(collections.Counter(s for _, s in f).values()) == [1, 2], (p["pair_id"], f)
    short = [pid for pid, f in first.items() if len(f) < 3] + [p["pair_id"] for p in mapping["pairs"]
                                                               if p["pair_id"] not in first]
    assert len(short) <= 1, short  # only the pair person 6 skipped, unless its repeat brought it back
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
    assert labelled == n - len(short), (labelled, short)
    assert {lab["overall"] for v in rep["labels"].values() for lab in v.values()} == {prefer}
    deliberate = sum(1 for sid, run in out["runs"].items() if sid != "0" * 12
                     for st, e in zip(run["plan"], run["entries"])
                     if st["rep"] >= 0 and "a" in e and "a" in run["entries"][st["rep"]])
    c = rep["consistency"]
    assert c["repeats"] == deliberate and c["rate"] == 1.0, (c, deliberate)  # the second browser's same-side ones not
    return out


def check_runs(root, site, out):
    """The same files over two import runs, the later browser's first: the earlier browser's votes, imported later,
    become the first votes and the stored ones are relinked as repeats; the end state is the one-run state. A file
    that lost lines in a chat lists them as missing, but not steps stored by an earlier run."""
    one = {r["id"]: r["repeat_of"] for r in rows_of(os.path.join(root, "db", "votes.sqlite"))}
    root2 = os.path.join(os.path.dirname(root), "data_runs2")
    shutil.copytree(os.path.join(root, "private"), os.path.join(root2, "private"))
    os.makedirs(os.path.join(root2, "db"))
    later = [f for f in out["files"] if f["sid"] == "0" * 12]
    part = [f for f in out["files"] if f["p"] == 2 and f["n"] == 10]
    rest = [f for f in out["files"] if f["sid"] != "0" * 12]
    f1, f2 = os.path.join(root2, "a.txt"), os.path.join(root2, "b.txt")
    open(f1, "w").write("".join(f["text"] for f in later + part))
    open(f2, "w").write("".join(f["text"] for f in rest))
    assert import_codes.main(["--data", root2, f1]) == 0
    early = {r["id"]: r["repeat_of"] for r in rows_of(os.path.join(root2, "db", "votes.sqlite"))}
    assert sum(1 for i, v in early.items() if i.startswith("0" * 12) and v is None) == 5, "first votes for now"
    whole = next(f["text"] for f in rest if f["p"] == 2 and f["n"] > 10).splitlines()
    lost = [ln for ln in whole if not re.match(r"\d+\t", ln) or int(ln.split("\t")[0]) >= 10]
    f0 = os.path.join(root2, "c.txt")
    open(f0, "w").write("\n".join(lost) + "\n")
    assert "missing" not in run_main(["--data", root2, f0, "--dry-run"], 0), "steps 0-9 are stored"
    root3 = os.path.join(os.path.dirname(root), "data_runs3")
    shutil.copytree(os.path.join(root, "private"), os.path.join(root3, "private"))
    said = run_main(["--data", root3, f0, "--dry-run"], 1)
    assert f"{2:012x}: steps 0-9" in said, said
    assert import_codes.main(["--data", root2, f2]) == 0
    two = {r["id"]: r["repeat_of"] for r in rows_of(os.path.join(root2, "db", "votes.sqlite"))}
    assert two == one, [(i, one.get(i), two.get(i)) for i in set(one) | set(two) if one.get(i) != two.get(i)][:5]


def check_bad_files(root, out):
    mapping = json.load(open(os.path.join(root, "private", "mapping.json")))
    by_clip = {c: (p, side) for p in mapping["pairs"] for side, c in p["clips"].items()}
    good = next(f for f in out["files"] if f["p"] == 1)["text"]
    head, lines = import_codes.v3_blocks(good)[0]
    meta = json.loads(head)
    row0 = lines[0].split("\t")

    def refused(h, ls, why):
        try:
            import_codes.parse_v3(h, ls, by_clip)
        except import_codes.Bad as e:
            return str(e)
        raise AssertionError(why)

    def row(**change):  # row 0 with fields changed by index
        r = list(row0)
        for i, v in change.items():
            r[int(i[1:])] = v
        return "\t".join(r)

    refused(head[:20], lines, "a cut-off header")
    for change in ({"v": 2}, {"sid": "xyz"}, {"p": -1}, {"t0": "x"}, {"name": None}):
        refused(json.dumps({**meta, **change}), lines, change)
    other = next(c[:-4] for c in by_clip if c[:-4] not in row0[1:3])
    assert "not the two clips of one pair" in refused(head, [row(f2=other)], "clips of two pairs")
    refused(head, [row(f3="-999999999")], "a time far out of range")
    for change in ({"f5": "3"}, {"f6": "x"}, {"f9": "bored"}, {"f3": "1e99"}, {"f1": "x" * 16}):
        assert import_codes.parse_v3(head, [row(**change)], by_clip)[1] == [], ("not a step line", change)
    for change in ({"n": "x"}, {"n": meta["of"] + 1}, {"of": None}):
        refused(json.dumps({**meta, **change}), lines, change)
    assert "twice" in refused(head, [lines[0], lines[0]], "a step twice")
    assert import_codes.parse_v3(head, [row(f3="-5")], by_clip)[1][0]["created"] == meta["t0"] / 1000, \
        "a clock set back a little: clamped to the start, not refused"
    assert import_codes.parse_v3(head, [row(f4="-3")], by_clip)[1][0]["finished"] == \
        meta["t0"] / 1000 + int(row0[3]), "seconds below 0 (a clock set back): taken as 0, the step kept"
    skip = import_codes.parse_v3(head, [row(f4="-", f5="-", f6="-", f7="-", f8="-", f9="play")], by_clip)[1][0]
    assert skip["status"] == "skipped" and skip["skip_reason"] == "play", skip
    # the same session again under another name, then a step that differs from the copy already read: both refused,
    # the genuine file (read first) goes in as it is; a version 2 code of the same steps adds nothing
    root2 = os.path.join(os.path.dirname(root), "data_bad")
    shutil.copytree(os.path.join(root, "private"), os.path.join(root2, "private"))
    os.makedirs(os.path.join(root2, "db"))
    flipped = row(**{f"f{i}": str(-int(row0[i]) or 2) for i in range(5, 9)})
    renamed = good.replace(head, json.dumps({**meta, "name": "别人"}))
    differs = good.replace(lines[0], flipped)

    def ent(ln):
        x = ln.split("\t")
        return [x[1], x[2], int(x[3]), int(x[4]), *map(int, x[5:9]), -1, " ".join(x[10:])] if x[9] == "-" else \
            [x[1], x[2], int(x[3]), -1, x[9]]
    v2 = {"v": 2, "sid": meta["sid"], "p": meta["p"], "name": meta["name"], "t0": meta["t0"], "k": 0,
          "e": [ent(ln) for ln in lines]}
    code = "BV2-" + base64.urlsafe_b64encode(json.dumps(v2).encode()).decode().rstrip("=")
    f = os.path.join(root2, "bad.txt")
    open(f, "w").write(good + renamed + differs + code + "\n")
    said = run_main(["--data", root2, f], 1)
    assert "session already seen under another link number or name" in said, said
    assert said.count("differs from an earlier copy") == 1, said
    rows = rows_of(os.path.join(root2, "db", "votes.sqlite"))
    assert len(rows) == len(lines) and {r["token"] for r in rows} == {f"static-p{meta['p']}"}
    r0 = next(r for r in rows if r["id"] == f"{meta['sid']}-0000")
    assert [r0[k] for k in tally.ASPECTS] == [int(v) for v in row0[5:9]], "the copy read first is kept"
    # lost in a chat: the last lines (listed against the header's count), the header line glued to the line before
    # (two results pasted back to back), a chat line shaped a bit like a step line, and a file with nothing in it
    two = next(f for f in out["files"] if f["p"] == 4)["text"]
    cases = {
        "tail.txt": (good.rsplit("\n", 4)[0] + "\n", 1, f"{meta['sid']}: steps {meta['n'] - 3}-{meta['n'] - 1}"),
        "glued.txt": (good.rstrip("\n") + two, 0, None),
        "chat.txt": (good + "3 个 视频 里 左边 那个 手 不太 对 劲 吧 我 觉得\n", 0, None),
        "empty.txt": ("好的，我晚上发\n", 1, "nothing found in"),
    }
    root4 = os.path.join(os.path.dirname(root), "data_lost")  # (nothing stored yet that would fill the gaps)
    shutil.copytree(os.path.join(root, "private"), os.path.join(root4, "private"))
    for name, (text, rc, say) in cases.items():
        f = os.path.join(root4, name)
        open(f, "w", encoding="utf-8").write(text)
        said = run_main(["--data", root4, f, "--dry-run"], rc)
        assert (say or "missing") in said if say else "missing" not in said and "refused" not in said, (name, said)
    f = os.path.join(root4, "good.txt")
    open(f, "w", encoding="utf-8").write(good)
    alone = run_main(["--data", root4, f, "--dry-run"], 0).splitlines()[0]
    said = run_main(["--data", root4, os.path.join(root4, "glued.txt"), "--dry-run"], 0)
    assert alone.startswith("#1 ") and alone in said.splitlines(), (alone, said)  # nothing lost at the seam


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
            check_uneven(*production_site(os.path.join(tmp, "uneven")))
            check_plan(*secrets_of(root), site)
            out = check_round_trip(root, site, "A")
            check_runs(root, site, out)
            check_bad_files(root, out)
            root_b = os.path.join(tmp, "data_b")
            make_data(root_b)
            check_round_trip(root_b, check_site(root_b), "B")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("vote pages: all checks passed")


if __name__ == "__main__":
    main()
