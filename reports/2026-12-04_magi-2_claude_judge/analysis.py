"""Statistics of the MAGI-2 vs Kling 4.0 comparison under the Claude judge -> analysis.json.

  python analysis.py <report dir>

Reads claude_verdicts.json (from server_finish.py: per video, item id -> 1 pass / 0 fail / null) and, for the
judge comparison, the DeepSeek verdicts of the same Kling 4.0 videos from the Kling report's paper_data.json.
Scoring and intervals use the repository's own batch/judge_report.py and batch/stats.py (prompt-clustered Poisson
bootstrap, B = 2000, seed 0; stats.py gives no interval below 10 prompts, so I2V, with 6, has point estimates only).
"""
import collections
import json
import os
import sys

import numpy as np

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "batch"))
import judge_report  # noqa: E402
import stats  # noqa: E402

V = json.load(open(os.path.join(ROOT, "claude_verdicts.json")))["items"]
KD = json.load(open(os.path.join(REPO, "reports", "2026-12-02_kling-4.0_core_technical_report", "paper_data.json")))
SUITES = ["t2v", "i2v"]
MODELS = ["magi-2", "kling-4.0"]
TIE = 0.0005
E = {s: {e["id"]: e for e in json.load(open(os.path.join(REPO, "batch", "datasets", f"core_{s}_v2.json"),
                                            encoding="utf-8"))} for s in SUITES}
KIND = {s: {i["id"]: i for e in E[s].values() for i in e["items"]} for s in SUITES}


def dim_scores(suite, pid, items):
    return judge_report.video_dim_scores(E[suite][pid], {"items": {k: {"pass": None if x is None else bool(x)}
                                                                  for k, x in items.items()}})


def clusters(rows):
    """rows: [(pid, {dim: score})] -> {dim: Clusters}"""
    by = collections.defaultdict(list)
    for p, ds in rows:
        for d, x in ds.items():
            by[d].append((p, x))
    return {d: stats.Clusters(r) for d, r in by.items()}


def summarize(suite, cl):
    fn = judge_report.totals_fn(suite)
    dci, tci = stats.bootstrap(cl, fn)
    scores = {d: c.mean for d, c in cl.items()}
    tot = fn(scores)
    return {"dims": {d: {"score": scores[d], "ci": dci.get(d), "prompts": len(cl[d].prompts)} for d in cl},
            "totals": {k: {"score": v, "ci": (tci or {}).get(k)} for k, v in tot.items()}}


def total_of(suite, ds):
    return judge_report.totals_fn(suite)(ds)["total"]


out = {"suites": {}}
for s in SUITES:
    pids = sorted({k.split("/")[2] for k in V if k.split("/")[1] == s})
    claude = {m: {p: V[f"{m}/{s}/{p}"] for p in pids} for m in MODELS}
    kds = {v["p"]: v["items"] for v in KD["suites"][s]["videos"] if v["s"] == 0 and v["p"] in pids}
    assert set(kds) == set(pids) and all(KD["suites"][s]["videos"][0]["ver"] for _ in [0])
    assert all(v["ver"] == "v2" for v in KD["suites"][s]["videos"] if v["s"] == 0)
    rows = {m: [(p, dim_scores(s, p, claude[m][p])) for p in pids] for m in MODELS}
    rows["kling-4.0@deepseek"] = [(p, dim_scores(s, p, kds[p])) for p in pids]
    cl = {k: clusters(r) for k, r in rows.items()}
    res = {"prompts": pids, "n": len(pids),
           "claude": {m: summarize(s, cl[m]) for m in MODELS},
           "kling_deepseek": summarize(s, cl["kling-4.0@deepseek"]),
           "paired": stats.paired(cl["kling-4.0"], cl["magi-2"], judge_report.totals_fn(s)),  # magi - kling
           "judges": stats.paired(cl["kling-4.0@deepseek"], cl["kling-4.0"], judge_report.totals_fn(s))}  # claude - ds
    # per prompt totals and the sign test
    per = {m: {p: total_of(s, ds) for p, ds in rows[m]} for m in rows}
    diffs = [per["magi-2"][p] - per["kling-4.0"][p] for p in pids]
    from scipy.stats import binomtest
    pos, neg = sum(d > TIE for d in diffs), sum(d < -TIE for d in diffs)
    res["per_prompt"] = per
    res["sign"] = {"magi_better": pos, "kling_better": neg, "ties": len(diffs) - pos - neg,
                   "p": binomtest(pos, pos + neg, 0.5).pvalue if pos + neg else 1.0}
    # item agreement, Claude vs DeepSeek on the same Kling videos (judged items only: camera and order are not judged)
    agree = collections.Counter()
    flips = collections.Counter()
    flip_dims = collections.Counter()  # ("fail" = only DeepSeek passed / "pass" = only Claude passed, dim) -> items
    for p in pids:
        for iid, c in claude["kling-4.0"][p].items():
            k = KIND[s][iid]["kind"]
            d = kds[p].get(iid)
            if k in ("camera", "order") or c is None or d is None:
                continue
            agree[k, c == d] += 1
            if c != d:
                flips["claude_fail_deepseek_pass" if d else "claude_pass_deepseek_fail"] += 1
                flip_dims["fail" if d else "pass", KIND[s][iid]["dim"]] += 1
    n_all = sum(agree.values())
    po = sum(v for (k, ok), v in agree.items() if ok) / n_all
    pc = sum(claude["kling-4.0"][p][i] for p in pids for i in claude["kling-4.0"][p]
             if KIND[s][i]["kind"] not in ("camera", "order") and claude["kling-4.0"][p][i] is not None
             and kds[p].get(i) is not None) / n_all
    pd = sum(kds[p][i] for p in pids for i in claude["kling-4.0"][p]
             if KIND[s][i]["kind"] not in ("camera", "order") and claude["kling-4.0"][p][i] is not None
             and kds[p].get(i) is not None) / n_all
    pe = pc * pd + (1 - pc) * (1 - pd)
    res["agreement"] = {"items": n_all, "agree": po, "kappa": (po - pe) / (1 - pe) if pe < 1 else None,
                        "claude_pass_rate": pc, "deepseek_pass_rate": pd, **flips,
                        "flip_dims": {f"{w}|{d}": n for (w, d), n in sorted(flip_dims.items(), key=lambda kv: -kv[1])},
                        "by_kind": {k: {"items": agree[k, True] + agree[k, False],
                                        "agree": agree[k, True] / (agree[k, True] + agree[k, False])}
                                    for k in ("judge", "event", "count") if agree[k, True] + agree[k, False]}}
    # pass rate by item kind, per model (Claude)
    kinds = {}
    for m in MODELS:
        c = collections.Counter()
        for p in pids:
            for iid, x in claude[m][p].items():
                if x is not None:
                    c[KIND[s][iid]["kind"], x] += 1
        kinds[m] = {k: {"n": c[k, 1] + c[k, 0], "pass": c[k, 1] / (c[k, 1] + c[k, 0])}
                    for k in ("judge", "event", "order", "count", "camera") if c[k, 1] + c[k, 0]}
    res["kinds"] = kinds
    res["unscorable"] = {m: sum(x is None for p in pids for x in claude[m][p].values()) for m in MODELS}
    out["suites"][s] = res
json.dump(out, open(os.path.join(ROOT, "analysis.json"), "w"), indent=1, ensure_ascii=False)
for s in SUITES:
    r = out["suites"][s]
    print(s, "n", r["n"], {m: round(100 * r["claude"][m]["totals"]["total"]["score"], 1) for m in MODELS},
          "ds kling", round(100 * r["kling_deepseek"]["totals"]["total"]["score"], 1),
          "diff", round(100 * r["paired"]["totals"]["total"]["diff"], 1) if r["paired"]["totals"] else None,
          "agree", round(100 * r["agreement"]["agree"], 1))
