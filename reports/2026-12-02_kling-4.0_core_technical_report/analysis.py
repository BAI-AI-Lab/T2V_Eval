"""All statistics of the Kling 4.0 core report, from paper_data.json, written to analysis.json.

  python analysis.py <paper dir>

Scores and intervals use the repo's own code (batch/stats.py: cluster bootstrap over prompts, B = 2000, seed 0;
batch/judge_report.py: a video's dimension score is the share of passed items, a dimension is the mean over videos,
the overall scores are plain means of dimensions), and the script stops if it does not reproduce the run's
report.json. Prompt-version comparison: per prompt, v2 (samples 0 and 1) against v1 (sample 2), paired bootstrap
over prompts plus an exact sign test (ties: |difference| < 0.05 points).
"""
import collections
import json
import os
import re
import sys

import numpy as np
from scipy.stats import binomtest

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "batch"))
import judge_report  # noqa: E402
import stats  # noqa: E402

D = json.load(open(os.path.join(ROOT, "paper_data.json")))
TIE = 0.0005  # 0.05 points on the 0-100 scale
DIMS = {"t2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "content",
                "attribute", "spatial"],
        "i2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "subject_fidelity",
                "background_fidelity", "text_change"]}
CUT_Q = "There is no sudden jump, cut, or scene change"
# Frame-by-frame inspection of every video flagged by the judge's cut item or by the frame-difference detector
# (figures/fig7_cuts.jpg, made by server_strips.py): a visible cut means the shot switches (wide shot -> close-up ->
# wide shot) between two consecutive frames. The flags at t12 are a figure rushing past the camera and leaving the
# frame; i02-2 (judge only) is a continuous fast pull-back (frame difference steady around the change, no spike).
VISUAL_CUTS = {"t2v": {"t02-2.mp4", "t10-2.mp4", "t14-2.mp4"}, "i2v": set()}
VISUAL_UNCLEAR = {"t2v": set(), "i2v": set()}
BLUR = re.compile(r"motion[- ]?(blur|smear)|motion-blurred|smeared motion", re.I)


def text_entries(suite):
    return {e["id"]: e for e in json.load(open(os.path.join(REPO, "batch", "datasets", f"core_{suite}_v2.json"),
                                               encoding="utf-8"))}


def video_scores(entry, v):
    return judge_report.video_dim_scores(entry, {"items": {k: {"pass": None if x is None else bool(x)}
                                                           for k, x in v["items"].items()}})


def clusters_of(suite, videos, entries):
    rows = collections.defaultdict(list)
    for v in videos:
        for d, s in video_scores(entries[v["p"]], v).items():
            rows[d].append((v["p"], s))
    return {d: stats.Clusters(rows[d]) for d in DIMS[suite] if rows.get(d)}


def summarize(suite, videos, entries):
    cl = clusters_of(suite, videos, entries)
    dim_ci, tot_ci = stats.bootstrap(cl, judge_report.totals_fn(suite))
    scores = {d: c.mean for d, c in cl.items()}
    tot = judge_report.totals_fn(suite)(scores)
    return {"dims": {d: {"score": scores[d], "ci": dim_ci.get(d), "prompts": len(cl[d].prompts),
                         "videos": int(cl[d].counts.sum())} for d in cl},
            "totals": {k: {"score": tot[k], "ci": (tot_ci or {}).get(k)} for k in tot}}, cl


def per_prompt_total(suite, videos, entries):
    """prompt -> total (mean over dimensions of the prompt's mean video score in that dimension)."""
    acc = collections.defaultdict(lambda: collections.defaultdict(list))
    for v in videos:
        for d, s in video_scores(entries[v["p"]], v).items():
            acc[v["p"]][d].append(s)
    return {p: float(np.mean([np.mean(x) for x in ds.values()])) for p, ds in acc.items()}


def video_total(entry, v):
    s = video_scores(entry, v)
    return float(np.mean(list(s.values())))


def sign_test(diffs):
    pos = sum(d > TIE for d in diffs)
    neg = sum(d < -TIE for d in diffs)
    p = binomtest(pos, pos + neg, 0.5).pvalue if pos + neg else 1.0
    return {"better": pos, "worse": neg, "ties": len(diffs) - pos - neg, "p": p}


def quantiles(xs):
    xs = np.asarray([x for x in xs if x is not None], dtype=float)
    return {"n": int(len(xs)), "median": float(np.median(xs)), "q1": float(np.quantile(xs, 0.25)),
            "q3": float(np.quantile(xs, 0.75)), "min": float(xs.min()), "max": float(xs.max()),
            "mean": float(xs.mean()), "sum": float(xs.sum())}


A = {"suites": {}}
for suite, x in D["suites"].items():
    entries = text_entries(suite)
    vids = x["videos"]
    meta_items = {i["id"]: i for e in x["prompts"] for i in e["items"]}
    out = {}

    # 1. main scores, checked against the run's own report
    main, cl = summarize(suite, vids, entries)
    rep = x["report"]
    for r in rep["dimensions"]:
        m = main["dims"][r["dimension"]]
        assert abs(m["score"] - r["score"]) < 1e-12 and np.allclose(m["ci"], r["ci"]), (suite, r["dimension"])
    for k, v in rep["overall"].items():
        assert abs(main["totals"][k]["score"] - v) < 1e-12 and np.allclose(main["totals"][k]["ci"], rep["overall_ci"][k])
    out["main"] = main
    out["reproduced_report"] = True

    # 2. prompt version: v2 (samples 0, 1) vs v1 (sample 2), paired over prompts
    v1 = [v for v in vids if v["ver"] == "v1"]
    v2 = [v for v in vids if v["ver"] == "v2"]
    s1, c1 = summarize(suite, v1, entries)
    s2, c2 = summarize(suite, v2, entries)
    pr = stats.paired(c1, c2, judge_report.totals_fn(suite))
    t1, t2 = per_prompt_total(suite, v1, entries), per_prompt_total(suite, v2, entries)
    diffs = [t2[p] - t1[p] for p in sorted(t1)]
    dim_sign = {}
    for d in DIMS[suite]:
        a = collections.defaultdict(list)
        b = collections.defaultdict(list)
        for v in v1:
            s = video_scores(entries[v["p"]], v)
            if d in s:
                a[v["p"]].append(s[d])
        for v in v2:
            s = video_scores(entries[v["p"]], v)
            if d in s:
                b[v["p"]].append(s[d])
        dim_sign[d] = sign_test([np.mean(b[p]) - np.mean(a[p]) for p in sorted(a) if p in b])
    cis = [v["ci"] for v in list(pr["dims"].values()) + list((pr["totals"] or {}).values()) if v.get("ci")]
    out["version_ci_excluding_zero"] = [sum(c[0] > 0 or c[1] < 0 for c in cis), len(cis)]
    out["version"] = {"v1": s1, "v2": s2, "paired": pr, "sign_total": sign_test(diffs), "sign_dims": dim_sign,
                      "prompt_diffs": dict(zip(sorted(t1), diffs))}

    # cuts: the checklist's generic temporal item, and the frame-difference detector (separate measure)
    cut_items = {e["id"]: [i["id"] for i in e["items"] if i["q"].startswith(CUT_Q)] for e in entries.values()}
    assert all(len(v) == 1 for v in cut_items.values())
    cut = {}
    for ver, vs in (("v1", v1), ("v2", v2)):
        fail = [v["v"] for v in vs if v["items"].get(cut_items[v["p"]][0]) == 0]
        flagged = [v["v"] for v in vs if v["spikes"]]
        cut[ver] = {"videos": len(vs), "judge_fail": fail, "detector": flagged,
                    "visual": sorted(v["v"] for v in vs if v["v"] in VISUAL_CUTS[suite]),
                    "visual_unclear": sorted(v["v"] for v in vs if v["v"] in VISUAL_UNCLEAR[suite])}
    out["cuts"] = cut

    # 3. spread across the 3 videos of a prompt
    tot = collections.defaultdict(list)
    for v in vids:
        tot[v["p"]].append(video_total(entries[v["p"]], v))
    k = 3
    groups = [np.array(tot[p]) for p in sorted(tot)]
    grand = np.mean(np.concatenate(groups))
    msb = k * sum((g.mean() - grand) ** 2 for g in groups) / (len(groups) - 1)
    msw = sum(((g - g.mean()) ** 2).sum() for g in groups) / (len(groups) * (k - 1))
    icc = (msb - msw) / (msb + (k - 1) * msw)
    sd = [float(np.std(g, ddof=1)) for g in groups]
    rng = [float(g.max() - g.min()) for g in groups]
    agree = [0, 0]
    for e in entries.values():
        vs = [v for v in vids if v["p"] == e["id"]]
        for i in e["items"]:
            o = [v["items"].get(i["id"]) for v in vs]
            o = [z for z in o if z is not None]
            if len(o) == 3:
                agree[0] += len(set(o)) == 1
                agree[1] += 1
    out["spread"] = {"per_prompt": {p: tot[p] for p in sorted(tot)}, "icc1": float(icc), "msb": float(msb),
                     "msw": float(msw), "sd_median": float(np.median(sd)), "sd_max": float(max(sd)),
                     "range_median": float(np.median(rng)), "range_max": float(max(rng)),
                     "range_max_prompt": sorted(tot)[int(np.argmax(rng))],
                     "item_unanimous": agree[0] / agree[1], "item_triples": agree[1]}

    # same, the two v2 videos only (k = 2): sampling variation without the prompt change
    g2 = [np.array([video_total(entries[v["p"]], v) for v in v2 if v["p"] == p]) for p in sorted(tot)]
    grand2 = np.mean(np.concatenate(g2))
    msb2 = 2 * sum((g.mean() - grand2) ** 2 for g in g2) / (len(g2) - 1)
    msw2 = sum(((g - g.mean()) ** 2).sum() for g in g2) / len(g2)
    agree2 = [0, 0]
    for e in entries.values():
        vs = [v for v in v2 if v["p"] == e["id"]]
        for i in e["items"]:
            o = [v["items"].get(i["id"]) for v in vs]
            if None not in o:
                agree2[0] += o[0] == o[1]
                agree2[1] += 1
    out["spread"]["icc1_v2"] = float((msb2 - msw2) / (msb2 + msw2))
    out["spread"]["item_agree_v2"] = agree2[0] / agree2[1]
    out["spread"]["absdiff_v2_median"] = float(np.median([abs(g[0] - g[1]) for g in g2]))
    # composition of the prompt set
    ents = list(entries.values())
    out["composition"] = {"camera": dict(collections.Counter(e["camera"].split("_")[0] for e in ents)),
                          "motion": dict(collections.Counter(e["motion_level"] for e in ents)),
                          "styled": sum(bool(e["style"]) for e in ents),
                          "ordered": sum(bool(e["events_ordered"]) for e in ents),
                          "image_types": len({e.get("image_type") for e in ents if e.get("image_type")}),
                          "count_items": sum(i["kind"] == "count" for e in ents for i in e["items"]),
                          "event_items": sum(i["kind"] == "event" for e in ents for i in e["items"])}

    # 4. pass rates by item kind and source, and per dimension generic vs prompt-specific
    by = collections.defaultdict(lambda: [0, 0])
    for v in vids:
        for iid, o in v["items"].items():
            if o is None:
                continue
            m = meta_items[iid]
            for key in (("kind", m["kind"]), ("source", m["source"]), ("dim_source", m["dim"] + "|" + m["source"])):
                by[key][0] += o
                by[key][1] += 1
    out["pass_by"] = {f"{a}:{b}": {"pass": p / n, "n": n} for (a, b), (p, n) in sorted(by.items())}
    null = sum(o is None for v in vids for o in v["items"].values())
    out["unanswered_items"] = null
    out["items_per_video"] = quantiles([sum(o is not None for o in v["items"].values()) for v in vids])

    # items failed by all three videos of their prompt
    allfail = []
    for e in entries.values():
        vs = [v for v in vids if v["p"] == e["id"]]
        for i in e["items"]:
            o = [v["items"].get(i["id"]) for v in vs]
            if all(z == 0 for z in o):
                allfail.append(i["id"])
    out["all_fail_items"] = allfail
    out["n_items"] = sum(len(e["items"]) for e in entries.values())

    # 5. camera: requested vs measured
    cam = collections.Counter()
    cam_pass = collections.defaultdict(lambda: [0, 0])
    for v in vids:
        req = entries[v["p"]]["camera"]
        cam[(req, v["cam"][0])] += 1
        iid = [i["id"] for i in entries[v["p"]]["items"] if i["kind"] == "camera"][0]
        o = v["items"].get(iid)
        fam = req.split("_")[0]
        cam_pass[fam][0] += o == 1
        cam_pass[fam][1] += o is not None
    out["camera"] = {"confusion": [[a, b, n] for (a, b), n in sorted(cam.items())],
                     "pass_by_family": {f: {"pass": p / n, "n": n} for f, (p, n) in cam_pass.items()}}

    # by motion level and by T2V style / I2V image type: mean total per video
    grp = collections.defaultdict(list)
    for v in vids:
        e = entries[v["p"]]
        grp["motion:" + e["motion_level"]].append(video_total(e, v))
        if suite == "t2v":
            grp["style:" + ("styled" if e["style"] else "realistic")].append(video_total(e, v))
        else:
            grp["image:" + e["image_type"]].append(video_total(e, v))
    out["groups"] = {g: {"mean": float(np.mean(s)), "videos": len(s)} for g, s in sorted(grp.items())}

    # 6. generation (Kling's own task records) and outputs
    out["kling"] = {"sec": quantiles([v["kling"]["sec"] for v in vids]),
                    "sec_v2": quantiles([v["kling"]["sec"] for v in v2]),
                    "sec_v1": quantiles([v["kling"]["sec"] for v in v1]),
                    "units": sum(v["kling"]["units"] for v in vids), "videos": len(vids),
                    "out_s": sorted({v["kling"]["out_s"] for v in vids}),
                    "mb": quantiles([v["bytes"] / 1e6 for v in vids]),
                    "frames": sorted({v["frames"] for v in vids}), "fps": sorted({v["fps"] for v in vids})}

    # 7. judge usage: per call [dim, sec, prompt tokens, cache hit tokens, completion, reasoning, cost USD, t]
    calls = [c for v in vids for c in v["calls"]]
    cost_v = [sum(c[6] for c in v["calls"]) for v in vids]
    out["judge"] = {"calls": len(calls), "calls_per_video": quantiles([len(v["calls"]) for v in vids]),
                    "prompt_tokens": sum(c[2] for c in calls), "cache_hit": sum(c[3] or 0 for c in calls),
                    "completion": sum(c[4] for c in calls), "reasoning": sum(c[5] or 0 for c in calls),
                    "sec": quantiles([c[1] for c in calls]), "cost": sum(c[6] for c in calls),
                    "cost_per_video": quantiles(cost_v),
                    "prompt_per_call": quantiles([c[2] for c in calls]),
                    "completion_per_call": quantiles([c[4] for c in calls]),
                    "errors": sum(v["errors"] for v in vids), "status": x["judge"]}
    per_dim_calls = collections.defaultdict(list)
    for c in calls:
        per_dim_calls[c[0]].append(c)
    out["judge"]["per_dim"] = {d: {"calls": len(cs), "completion_median": float(np.median([c[4] for c in cs])),
                                   "sec_median": float(np.median([c[1] for c in cs]))}
                               for d, cs in sorted(per_dim_calls.items())}
    # generic items one by one, and two dimensions by requested motion level
    GEN = {"sharp": "Every frame is sharp", "artifact": "There are no rendering artifacts",
           "caption": "No watermark, logo, caption", "small": "The small motions described are visible",
           "appear": "No object or person appears or disappears"}
    gi = {}
    for key, prefix in GEN.items():
        ok = n = 0
        for v in vids:
            for i in entries[v["p"]]["items"]:
                if i["source"] == "generic" and i["q"].startswith(prefix) and v["items"].get(i["id"]) is not None:
                    ok += v["items"][i["id"]]
                    n += 1
        gi[key] = {"pass": ok / n if n else None, "n": n}
    out["generic_items"] = gi
    rs = x["sharp_fail_reasons"]
    out["sharp_reasons"] = {"failed": len(rs), "motion_blur": sum(bool(BLUR.search(w)) for w in rs.values()),
                            "compression": sum("compression" in w.lower() for w in rs.values())}
    lvl = {}
    for d in ("motion", "temporal"):
        g = collections.defaultdict(list)
        for v in vids:
            sc = video_scores(entries[v["p"]], v)
            if d in sc:
                g[entries[v["p"]]["motion_level"]].append(sc[d])
        lvl[d] = {k: {"mean": float(np.mean(x)), "videos": len(x)} for k, x in g.items()}
    out["by_motion_level"] = lvl
    out["correlations"] = x["report"]["correlations"]
    out["top_fails"] = x["report"]["top_fails"]
    out["per_prompt"] = x["report"]["per_prompt"]
    A["suites"][suite] = out

# both suites together
allj = [A["suites"][s]["judge"] for s in A["suites"]]
A["total"] = {"videos": sum(A["suites"][s]["kling"]["videos"] for s in A["suites"]),
              "kling_units": sum(A["suites"][s]["kling"]["units"] for s in A["suites"]),
              "judge_calls": sum(j["calls"] for j in allj), "judge_cost": sum(j["cost"] for j in allj),
              "judge_prompt_tokens": sum(j["prompt_tokens"] for j in allj),
              "judge_cache_hit": sum(j["cache_hit"] for j in allj),
              "judge_completion": sum(j["completion"] for j in allj),
              "judge_reasoning": sum(j["reasoning"] for j in allj)}
# DeepSeek list prices per 1M tokens (pricing page, accessed 2026-12-02); all calls ran in off-peak hours
P = {"USD": {"hit": 0.003, "miss": 0.15, "out": 0.6}, "CNY": {"hit": 0.02, "miss": 1.0, "out": 4.0}}
t = A["total"]
for cur, p in P.items():
    t[f"judge_list_{cur}"] = (t["judge_cache_hit"] * p["hit"] + (t["judge_prompt_tokens"] - t["judge_cache_hit"]) * p["miss"]
                              + t["judge_completion"] * p["out"]) / 1e6
t["kling_cny"] = t["kling_units"] * 1.0  # ¥1.0 per second at 720p, 1 unit = 1 s
json.dump(A, open(os.path.join(ROOT, "analysis.json"), "w"), ensure_ascii=False, indent=1,
          default=lambda o: o.item() if hasattr(o, "item") else o)
print(os.path.join(ROOT, "analysis.json"))
