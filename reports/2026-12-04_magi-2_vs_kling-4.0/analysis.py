"""Statistics of the MAGI-2 vs Kling 4.0 comparison under the Claude judge -> analysis.json.

  python analysis.py <report dir>

Reads claude_verdicts.json (from server_finish.py: for each judging pass, per video, item id -> 1 pass / 0 fail /
null) and, for the judge comparison, the DeepSeek verdicts of the same Kling 4.0 videos from the Kling report's
paper_data.json. Pass A grouped the videos by model (each subagent judged one model), pass B crossed them (each
subagent judged both models, on different prompts); B is the main comparison, A a second judgment of every video.
Scoring and intervals use the repository's own batch/judge_report.py and batch/stats.py (prompt-clustered Poisson
bootstrap, B = 2000, seed 0; stats.py gives no interval below 10 prompts, so I2V, with 6, has point estimates only).
"""
import collections
import json
import os
import sys

from scipy.stats import binomtest

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "batch"))
import judge_report  # noqa: E402
import stats  # noqa: E402

CV = json.load(open(os.path.join(ROOT, "claude_verdicts.json")))
DSV = json.load(open(os.path.join(ROOT, "deepseek_verdicts.json")))  # MAGI-2 under the DeepSeek judge (server_collect_ds.py)
PASSES = CV["passes"]  # {"A": {...}, "B": {...}}
KD = json.load(open(os.path.join(REPO, "reports", "2026-12-02_kling-4.0_core_technical_report", "paper_data.json")))
SUITES = ["t2v", "i2v"]
MODELS = ["magi-2", "kling-4.0"]
TIE = 0.0005
E = {s: {e["id"]: e for e in json.load(open(os.path.join(REPO, "batch", "datasets", f"core_{s}_v2.json"),
                                            encoding="utf-8"))} for s in SUITES}
KIND = {s: {i["id"]: i for e in E[s].values() for i in e["items"]} for s in SUITES}
JUDGED = ("judge", "event", "count")  # camera and order items are measured or derived, not judged


def dim_scores(suite, pid, items):
    return judge_report.video_dim_scores(E[suite][pid], {"items": {k: {"pass": None if x is None else bool(x)}
                                                                  for k, x in items.items()}})


def clusters(rows):
    """rows: [(pid, {dim: score})] -> {dim: Clusters}; several rows per prompt are averaged within the prompt."""
    by = collections.defaultdict(list)
    for p, ds in rows:
        for d, x in ds.items():
            by[d].append((p, x))
    return {d: stats.Clusters(r) for d, r in by.items()}


def summarize(suite, cl):
    fn = judge_report.totals_fn(suite)
    dci, tci = stats.bootstrap(cl, fn)
    scores = {d: c.mean for d, c in cl.items()}
    return {"dims": {d: {"score": scores[d], "ci": dci.get(d), "prompts": len(cl[d].prompts)} for d in cl},
            "totals": {k: {"score": v, "ci": (tci or {}).get(k)} for k, v in fn(scores).items()}}


def total_of(suite, ds):
    return judge_report.totals_fn(suite)(ds)["total"]


def agreement(suite, pids, a, b):
    """Item agreement and Cohen's kappa between two sets of verdicts {pid: {item: 0/1/None}} on judged items."""
    pairs, flips = [], collections.Counter()
    for p in pids:
        for iid, x in a[p].items():
            y = b[p].get(iid)
            if KIND[suite][iid]["kind"] not in JUDGED or x is None or y is None:
                continue
            pairs.append((x, y))
            if x != y:
                flips["fail" if y else "pass", KIND[suite][iid]["dim"]] += 1  # fail: a says no, b says yes
    n = len(pairs)
    po = sum(x == y for x, y in pairs) / n
    pa, pb = sum(x for x, _ in pairs) / n, sum(y for _, y in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return {"items": n, "agree": po, "kappa": (po - pe) / (1 - pe) if pe < 1 else None, "pass_a": pa, "pass_b": pb,
            "only_b_pass": sum(x == 0 and y == 1 for x, y in pairs), "only_a_pass": sum(x == 1 and y == 0 for x, y in pairs),
            "flip_dims": {f"{w}|{d}": c for (w, d), c in sorted(flips.items(), key=lambda kv: -kv[1])}}


out = {"suites": {}, "passes": sorted(PASSES)}
for s in SUITES:
    pids = sorted({k.split("/")[2] for k in PASSES["A"] if k.split("/")[1] == s})
    v = {k: {m: {p: PASSES[k][f"{m}/{s}/{p}"] for p in pids} for m in MODELS} for k in PASSES}
    kds = {x["p"]: x["items"] for x in KD["suites"][s]["videos"] if x["s"] == 0 and x["p"] in pids}
    assert set(kds) == set(pids)
    assert all(x["ver"] == "v2" for x in KD["suites"][s]["videos"] if x["s"] == 0)
    rows = {(k, m): [(p, dim_scores(s, p, v[k][m][p])) for p in pids] for k in PASSES for m in MODELS}
    for m in MODELS:
        rows["both", m] = [r for k in PASSES for r in rows[k, m]]
    ds_rows = [(p, dim_scores(s, p, kds[p])) for p in pids]
    cl = {key: clusters(r) for key, r in rows.items()}
    cds = clusters(ds_rows)
    fn = judge_report.totals_fn(s)
    res = {"prompts": pids, "n": len(pids), "kling_deepseek": summarize(s, cds), "by_pass": {}}
    for k in list(PASSES) + ["both"]:
        per = {m: {p: total_of(s, ds) for p, ds in rows[k, m]} if k != "both" else
               {p: sum(total_of(s, dict(dim_scores(s, p, v[kk][m][p]))) for kk in PASSES) / len(PASSES) for p in pids}
               for m in MODELS}
        diffs = [per["magi-2"][p] - per["kling-4.0"][p] for p in pids]
        pos, neg = sum(d > TIE for d in diffs), sum(d < -TIE for d in diffs)
        res["by_pass"][k] = {
            "claude": {m: summarize(s, cl[k, m]) for m in MODELS},
            "paired": stats.paired(cl[k, "kling-4.0"], cl[k, "magi-2"], fn),  # magi - kling
            "judges": stats.paired(cds, cl[k, "kling-4.0"], fn),  # claude - deepseek, Kling videos
            "per_prompt": per,
            "sign": {"magi_better": pos, "kling_better": neg, "ties": len(diffs) - pos - neg,
                     "p": binomtest(pos, pos + neg, 0.5).pvalue if pos + neg else 1.0}}
        kinds = {}
        for m in MODELS:
            c = collections.Counter()
            for kk in (PASSES if k == "both" else [k]):
                for p in pids:
                    for iid, x in v[kk][m][p].items():
                        if x is not None:
                            c[KIND[s][iid]["kind"], x] += 1
            kinds[m] = {kd: {"n": c[kd, 1] + c[kd, 0], "pass": c[kd, 1] / (c[kd, 1] + c[kd, 0])}
                        for kd in ("judge", "event", "order", "count", "camera") if c[kd, 1] + c[kd, 0]}
        res["by_pass"][k]["kinds"] = kinds
    # Claude vs DeepSeek on the same Kling videos (each pass), Claude with itself (pass A vs pass B, both models)
    res["vs_deepseek"] = {k: agreement(s, pids, v[k]["kling-4.0"], kds) for k in PASSES}
    if len(PASSES) > 1:
        res["self"] = {m: agreement(s, pids, v["A"][m], v["B"][m]) for m in MODELS}
    # DeepSeek judge (the Kling technical report's judge, same settings hash) for both models
    mds = {p: DSV["items"][f"magi-2/{s}/{p}"] for p in pids}
    k01 = [(x["p"], dim_scores(s, x["p"], x["items"])) for x in KD["suites"][s]["videos"] if x["s"] in (0, 1) and x["p"] in pids]
    cm = clusters([(p, dim_scores(s, p, mds[p])) for p in pids])
    per_m = {p: total_of(s, dim_scores(s, p, mds[p])) for p in pids}
    per_k = {p: total_of(s, dim_scores(s, p, kds[p])) for p in pids}
    diffs = [per_m[p] - per_k[p] for p in pids]
    pos, neg = sum(d > TIE for d in diffs), sum(d < -TIE for d in diffs)
    kinds = {}
    for m, src in (("magi-2", mds), ("kling-4.0", kds)):
        c = collections.Counter()
        for p in pids:
            for iid, x in src[p].items():
                if x is not None and iid in KIND[s]:
                    c[KIND[s][iid]["kind"], x] += 1
        kinds[m] = {kd: {"n": c[kd, 1] + c[kd, 0], "pass": c[kd, 1] / (c[kd, 1] + c[kd, 0])}
                    for kd in ("judge", "event", "order", "count", "camera") if c[kd, 1] + c[kd, 0]}
    res["deepseek"] = {"magi": summarize(s, cm), "kling": res["kling_deepseek"],
                       "paired": stats.paired(cds, cm, fn),  # magi - kling (sample 0)
                       "paired_s01": stats.paired(clusters(k01), cm, fn),  # magi - kling's two v2 samples
                       "kling_s01": summarize(s, clusters(k01)),
                       "per_prompt": {"magi-2": per_m, "kling-4.0": per_k}, "kinds": kinds,
                       "sign": {"magi_better": pos, "kling_better": neg, "ties": len(diffs) - pos - neg,
                                "p": binomtest(pos, pos + neg, 0.5).pvalue if pos + neg else 1.0},
                       "status": DSV["status"][s]}
    res["claude_vs_deepseek_magi"] = {k: agreement(s, pids, v[k]["magi-2"], mds) for k in PASSES}
    # camera items are tool-measured: their share of the total difference
    cam = {m: [x for p in pids for iid, x in v["B"][m][p].items() if KIND[s][iid]["kind"] == "camera"] for m in MODELS}
    res["camera"] = {m: {"n": len(cam[m]), "pass": sum(cam[m])} for m in MODELS}
    res["unscorable"] = {k: sum(x is None for m in MODELS for p in pids for x in v[k][m][p].values()) for k in PASSES}
    out["suites"][s] = res
json.dump(out, open(os.path.join(ROOT, "analysis.json"), "w"), indent=1, ensure_ascii=False)
for s in SUITES:
    r = out["suites"][s]
    for k in r["by_pass"]:
        b = r["by_pass"][k]
        print(s, k, {m: round(100 * b["claude"][m]["totals"]["total"]["score"], 1) for m in MODELS},
              "diff", round(100 * b["paired"]["totals"]["total"]["diff"], 1), b["paired"]["totals"]["total"]["ci"],
              "sign", b["sign"])
    dd = r["deepseek"]
    print(s, "DeepSeek", round(100 * dd["magi"]["totals"]["total"]["score"], 1), "vs", round(100 * dd["kling"]["totals"]["total"]["score"], 1),
          "diff", round(100 * dd["paired"]["totals"]["total"]["diff"], 1), dd["paired"]["totals"]["total"]["ci"], dd["sign"])
    print(s, "vs deepseek", {k: round(100 * x["agree"], 1) for k, x in r["vs_deepseek"].items()},
          "self", {m: round(100 * x["agree"], 1) for m, x in r.get("self", {}).items()})
