"""Raters' answers -> results per model. Standard library only: the vote server's admin page and export.py share it.

An answer is stored as the rater saw it: -2 left much better, -1 left a bit better, 0 about the same, 1 right a bit
better, 2 right much better, together with which run (A or B) the server put on the left. b_side() turns it to B's
side: positive means B is better. A vote counts once per rater and pair (the first time the pair was shown to them);
the repeats the server mixes in only measure how consistent each rater is.
"""
import statistics

ASPECTS = ["overall", "quality", "motion", "prompt"]
ZH = {"overall": "整体", "quality": "画面质量", "motion": "运动与物理", "prompt": "提示词遵循"}
SUITE_ZH = {"t2v": "文生视频", "i2v": "图生视频", "all": "全部"}
# the side-by-side judge's dimensions (pairwise.DIMS) each aspect stands for when writing human.json
DIMS = {
    "t2v": {"quality": ["visual", "aesthetics", "realism", "structure"], "motion": ["temporal", "motion", "physics"],
            "prompt": ["content", "attribute", "spatial", "action", "camera_style"]},
    "i2v": {"quality": ["visual", "aesthetics", "realism", "structure"], "motion": ["temporal", "motion", "physics"],
            "prompt": ["subject_fidelity", "background_fidelity", "text_change", "action", "camera_style"]},
}
MIN_RATERS = 3  # a pair gets a human label once this many raters voted on it


def b_side(answer, left):
    return answer if left == "A" else -answer


def winner(x):
    return "B" if x > 0 else "A" if x < 0 else "tie"


def score(x):
    """The judge's win-rate scale: B better 1, about the same 0.5, A better 0."""
    return 1.0 if x > 0 else 0.0 if x < 0 else 0.5


def load_rows(db, pairs):
    """Every assignment with its pair's suite and prompt. db: sqlite3 connection; pairs: pair_id -> mapping entry."""
    cur = db.execute("SELECT a.*, r.name AS rater_name FROM assignments a JOIN raters r ON r.id = a.rater "
                     "ORDER BY a.created, a.id")
    names = [c[0] for c in cur.description]
    out = []
    for row in cur.fetchall():
        r = dict(zip(names, row))
        p = pairs.get(r["pair_id"])
        if p is None:
            continue
        r.update(suite=p["suite"], prompt_id=p["prompt_id"], pair=p["pair"])
        out.append(r)
    return out


def first_votes(rows):
    """The counted votes: voted, not a repeat. Each gets "b": {aspect: answer on B's side}."""
    out = []
    for r in rows:
        if r["status"] == "voted" and r["repeat_of"] is None:
            out.append({**r, "b": {k: b_side(r[k], r["left_model"]) for k in ASPECTS}})
    return out


def summary(votes):
    """{suite or "all": {aspect: counts, mean answer on B's side, B's win rate}}."""
    out = {}
    for suite in ("t2v", "i2v", "all"):
        vs = [v for v in votes if suite == "all" or v["suite"] == suite]
        if not vs:
            continue
        out[suite] = {}
        for k in ASPECTS:
            xs = [v["b"][k] for v in vs]
            w = [winner(x) for x in xs]
            out[suite][k] = {"votes": len(xs), "pairs": len({v["pair_id"] for v in vs}),
                             "prompts": len({(v["suite"], v["prompt_id"]) for v in vs}),
                             "A": w.count("A"), "tie": w.count("tie"), "B": w.count("B"),
                             "mean": sum(xs) / len(xs), "win_rate_b": sum(score(x) for x in xs) / len(xs)}
    return out


def labels(votes, min_raters=MIN_RATERS):
    """{suite: {pair: {"overall": w, <judge dimension>: w}}} for the pairs at least min_raters raters voted on.
    w is the winner of the median of the raters' answers taken as -1 / 0 / 1 (with an even number of raters, the
    middle two's mean), so a label is what the middle rater said, and how strongly they said it does not count."""
    by_pair = {}
    for v in votes:
        by_pair.setdefault((v["suite"], v["pair"]), []).append(v)
    out = {}
    for (suite, pair), vs in sorted(by_pair.items()):
        if len({v["rater"] for v in vs}) < min_raters:
            continue
        lab = {}
        for k in ASPECTS:
            w = winner(statistics.median([(x > 0) - (x < 0) for x in (v["b"][k] for v in vs)]))
            for d in ["overall"] if k == "overall" else DIMS[suite][k]:
                lab[d] = w
        out.setdefault(suite, {})[pair] = lab
    return out


def consistency(rows, aspect="overall"):
    """Repeats against the rater's first vote on the same pair, sides swapped (a pair seen again on the same sides,
    e.g. in another browser, is left out): how often the winner is the same, and how often it is the other model."""
    by_id = {r["id"]: r for r in rows}
    same = other = n = 0
    for r in rows:
        if r["repeat_of"] is None or r["status"] != "voted":
            continue
        o = by_id.get(r["repeat_of"])
        if not o or o["status"] != "voted" or o["left_model"] == r["left_model"]:
            continue  # (a pair seen again on the same sides, e.g. from another browser, does not test consistency)
        a = winner(b_side(o[aspect], o["left_model"]))
        b = winner(b_side(r[aspect], r["left_model"]))
        n += 1
        same += a == b
        other += {a, b} == {"A", "B"}
    return {"repeats": n, "same": same, "opposite": other, "rate": same / n if n else None}


def left_share(votes, aspect="overall"):
    """Of the votes that prefer one side, the share preferring the left video (0.5 = no position preference)."""
    xs = [v[aspect] for v in votes if v[aspect] != 0]
    return {"votes": len(xs), "left": sum(x < 0 for x in xs), "rate": sum(x < 0 for x in xs) / len(xs) if xs else None}


def agreement(votes, aspect="overall"):
    """Between raters: over every two raters who voted on the same pair, how often they named the same winner."""
    by_pair = {}
    for v in votes:
        by_pair.setdefault(v["pair_id"], []).append(winner(v["b"][aspect]))
    same = n = 0
    for ws in by_pair.values():
        for i in range(len(ws)):
            for j in range(i + 1, len(ws)):
                n += 1
                same += ws[i] == ws[j]
    return {"comparisons": n, "same": same, "rate": same / n if n else None}


def per_rater(rows):
    """Votes, skips, repeat consistency and median seconds per rater, most votes first."""
    by = {}
    for r in rows:
        by.setdefault(r["rater"], []).append(r)
    out = []
    for rid, rs in by.items():
        first = [r for r in rs if r["repeat_of"] is None]
        voted = [r for r in first if r["status"] == "voted"]
        secs = [r["finished"] - r["created"] for r in voted if r["finished"]]
        out.append({"rater": rid, "name": rs[0]["rater_name"] or "", "votes": len(voted),
                    "skips": sum(r["status"] == "skipped" for r in first),
                    "consistency": consistency(rs), "left": left_share(voted),
                    "median_seconds": statistics.median(secs) if secs else None})
    return sorted(out, key=lambda x: -x["votes"])


def coverage(votes, n_pairs):
    """{votes per pair: number of pairs}, pairs without votes included."""
    per = {}
    for v in votes:
        per[v["pair_id"]] = per.get(v["pair_id"], 0) + 1
    hist = {0: n_pairs - len(per)}
    for c in per.values():
        hist[c] = hist.get(c, 0) + 1
    return dict(sorted(hist.items()))
