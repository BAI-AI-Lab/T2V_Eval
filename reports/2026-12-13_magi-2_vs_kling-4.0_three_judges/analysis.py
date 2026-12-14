"""paper_data.json -> analysis.json. Bootstrap resamples prompts within each suite (B=2000, seed 0);
sign tests are exact binomial at the prompt level, ties dropped. +: MAGI-2 better."""
import collections
import json, sys, os, random, math
from collections import Counter
D = os.path.dirname(os.path.abspath(__file__)) if len(sys.argv) < 2 else sys.argv[1]
PD = json.load(open(os.path.join(D, "paper_data.json"))); P = PD["pairs"]; POS = PD["position"]
SUITES = ("t2v", "i2v"); ITEMS = ("overall", "quality", "motion", "prompt")
QUALITY = {"aesthetics", "visual", "realism", "structure"}
MOTION = {"temporal", "motion", "physics"}
sgn = lambda x: (x > 0) - (x < 0)
B, SEED = 2000, 0

def lean(p, ev, item=0):
    """pair-level lean of one evaluator: +1 MAGI-2, -1 Kling, 0 tie, None missing"""
    if ev == "human":
        if "human" not in p: return None
        return sgn(sum(r["s"][item] for r in p["human"]))
    if ev == "astra":
        return sgn(p["astra"]["s"][item]) if "astra" in p else None
    if ev == "claude":
        if "claude" not in p: return None
        dims = p["claude"]
        if item == 0: keep = dims
        elif item == 1: keep = {k: v for k, v in dims.items() if k in QUALITY}
        elif item == 2: keep = {k: v for k, v in dims.items() if k in MOTION}
        else: keep = {k: v for k, v in dims.items() if k not in QUALITY | MOTION}
        return sgn(sum(v["w"] or 0 for v in keep.values()))
def common(p): return all(k in p for k in ("claude", "human", "astra"))

def tally(vals):
    c = Counter(vals); return {"magi": c[1], "tie": c[0], "kling": c[-1], "n": len(vals)}
def winrate(vals): return (sum(v == 1 for v in vals) + 0.5 * sum(v == 0 for v in vals)) / len(vals) if vals else float("nan")
def binom_p(k, n):
    if n == 0: return 1.0
    t = sum(math.comb(n, i) for i in range(0, n + 1) if abs(i - n / 2) >= abs(k - n / 2)) / 2 ** n
    return min(1.0, t)

def fisher_p(a, b, c, d):
    """exact two-sided Fisher test for the 2x2 table [[a, b], [c, d]]"""
    r1, c1, n = a + b, a + c, a + b + c + d
    f = lambda x: math.comb(c1, x) * math.comb(n - c1, r1 - x) / math.comb(n, r1)
    p0 = f(a); return min(1.0, sum(f(x) for x in range(max(0, r1 + c1 - n), min(r1, c1) + 1) if f(x) <= p0 * (1 + 1e-9)))

def by_prompt(pairs):
    g = {}
    for pid, p in pairs.items(): g.setdefault(p["prompt"], []).append(pid)
    return g
def boot(pairs, stat):
    """prompt-cluster bootstrap of stat(list of pair ids) -> [lo, hi]"""
    g = by_prompt(pairs); keys = sorted(g); rng = random.Random(SEED); xs = []
    for _ in range(B):
        ids = [i for k in (rng.choice(keys) for _ in keys) for i in g[k]]
        v = stat(ids)
        if v == v: xs.append(v)
    xs.sort(); return [xs[int(0.025 * len(xs))], xs[int(0.975 * len(xs)) - 1]]

A = {"suites": {}}
for suite in SUITES:
    S = {k: v for k, v in P.items() if v["suite"] == suite}
    C = {k: v for k, v in S.items() if common(v)}
    out = {"n_pairs_all": len(S), "n_pairs_common": len(C)}
    # 1. pair-level lean on the common 80-pair set and Astra on all 120
    out["lean"] = {}
    for ev in ("human", "claude", "astra"):
        for item, name in enumerate(ITEMS):
            vals = [lean(C[k], ev, item) for k in C]
            wr = lambda ids, ev=ev, item=item: winrate([lean(S[i], ev, item) for i in ids])
            out["lean"][f"{ev}/{name}"] = {**tally(vals), "magi_winrate": winrate(vals), "ci": boot(C, wr)}
    for item, name in enumerate(ITEMS):
        vals = [lean(S[k], "astra", item) for k in S]
        out["lean"][f"astra120/{name}"] = {**tally(vals), "magi_winrate": winrate(vals), "ci": boot(S, lambda ids, item=item: winrate([lean(S[i], "astra", item) for i in ids]))}
    # 2. prompt-level: sign of the summed pair leans; sign test over prompts
    out["prompt"] = {}
    for ev, pool in (("human", C), ("claude", C), ("astra", C), ("astra120", S)):
        e = "astra" if ev == "astra120" else ev
        g = by_prompt(pool); per = {k: sgn(sum(lean(pool[i], e) for i in ids)) for k, ids in g.items()}
        t = tally(list(per.values())); n = t["magi"] + t["kling"]
        out["prompt"][ev] = {**t, "p_sign": binom_p(t["magi"], n), "per_prompt": per}
    # baseline guess: the suite's majority human lean (over all human-decisive pairs); scored on each comparison's own pairs
    hv = [lean(C[k], "human") for k in C if lean(C[k], "human")]
    maj = max((1, -1), key=lambda s: hv.count(s))
    out["baseline_majority"] = {"guess": maj, "agree": hv.count(maj), "n": len(hv), "rate": hv.count(maj) / len(hv)}
    # 3. agreement on overall lean, decisive pairs of both evaluators
    def agree(e1, e2, item1=0, item2=0, pool=C):
        ids = [k for k in pool if lean(pool[k], e1, item1) and lean(pool[k], e2, item2)]
        a = sum(lean(pool[k], e1, item1) == lean(pool[k], e2, item2) for k in ids)
        def st(sel):
            s = [k for k in sel if lean(S[k], e1, item1) and lean(S[k], e2, item2)]
            return sum(lean(S[k], e1, item1) == lean(S[k], e2, item2) for k in s) / len(s) if s else float("nan")
        r = {"agree": a, "n": len(ids), "rate": a / len(ids) if ids else None, "ci": boot({k: pool[k] for k in pool}, st)}
        if e2 == "human" and item2 == 0:   # always-guess-majority baseline on exactly these pairs
            r["baseline"] = sum(lean(pool[k], "human") == maj for k in ids)
        return r
    out["agree"] = {f"{a}~{b}": agree(a, b) for a, b in (("claude", "human"), ("astra", "human"), ("claude", "astra"))}
    out["agree_items"] = {}
    for item, name in enumerate(ITEMS[1:], 1):
        out["agree_items"][f"astra~human/{name}"] = agree("astra", "human", item, item)
        out["agree_items"][f"claude~human/{name}"] = agree("claude", "human", item, item)
    # ceiling: every two raters on the same pair, both decisive (a pair with 3 raters gives 3 rater pairs)
    def h2h(ids):
        v = []
        for k in ids:
            sg = [sgn(r["s"][0]) for r in S[k].get("human", [])]
            v += [a == b for i, a in enumerate(sg) for b in sg[i + 1:] if a and b]
        return v
    def h2h_rate(ids): v = h2h(ids); return sum(v) / len(v) if v else float("nan")
    nr = collections.Counter(len(C[k]["human"]) for k in C)
    out["human_pairs"] = {"one_rater": nr[1], "two_raters": nr[2], "three_raters": nr[3],
                          "h2h_agree": sum(h2h(list(C))), "h2h_n": len(h2h(list(C))), "h2h_ci": boot(C, h2h_rate)}
    assert sum(nr.values()) == len(C) and max(nr) <= 3
    rep = [r for k in S for r in S[k].get("human_repeat", [])]
    out["human_repeat"] = {"n": len(rep), "same_sign": sum(sgn(r["first"][0]) == sgn(r["second"][0]) for r in rep),
                           "tie_tie": sum(sgn(r["first"][0]) == sgn(r["second"][0]) == 0 for r in rep)}
    # judge properties
    cv = [v["consistent"] for k in C for v in C[k]["claude"].values() if v["consistent"] is not None]
    out["claude_consistent"] = {"n": len(cv), "consistent": sum(cv), "flip": sum(bool(v.get("flip")) for k in C for v in C[k]["claude"].values())}
    s2 = [lean(S[k], "astra") for k in S if S[k]["sample"] == 2]
    out["astra_sample2"] = tally(s2)
    dimw = {}
    for k in C:
        for d, v in C[k]["claude"].items():
            x = dimw.setdefault(d, {"magi": 0, "tie": 0, "kling": 0}); x[{1: "magi", 0: "tie", -1: "kling", None: "tie"}[v["w"]]] += 1
    out["claude_dims"] = dimw
    # position: does the side on which MAGI-2 is shown change how often MAGI-2 is picked? (Fisher exact, 2x2)
    q = POS[suite]["astra"]; (n1, t1), (n2, t2) = q["magi_top"], q["kling_top"]   # picked MAGI-2: t1 of n1, n2 - t2 of n2
    out["astra_position"] = {"magi_top": [n1, t1], "kling_top": [n2, t2], "picked_magi_when_top": t1, "picked_magi_when_bottom": n2 - t2,
                             "top_rate_balanced": (t1 / n1 + t2 / n2) / 2, "p": fisher_p(t1, n1 - t1, n2 - t2, t2)}
    q = POS[suite]["human"]; (n1, t1), (n2, t2) = q["magi_right"], q["magi_left"]
    out["human_position"] = {"magi_right": [n1, t1], "magi_left": [n2, t2], "picked_magi_when_right": t1, "picked_magi_when_left": n2 - t2,
                             "right_rate_balanced": (t1 / n1 + t2 / n2) / 2, "p": fisher_p(t1, n1 - t1, n2 - t2, t2)}
    out["astra_strength"] = Counter(abs(S[k]["astra"]["s"][0]) for k in S)
    A["suites"][suite] = out
# pooled over both suites
POOL = {}
for key in ("claude~human", "astra~human", "claude~astra"):
    a = sum(A["suites"][s]["agree"][key]["agree"] for s in SUITES); n = sum(A["suites"][s]["agree"][key]["n"] for s in SUITES)
    POOL[key] = {"agree": a, "n": n, "rate": a / n}
    if key.endswith("human"): POOL[key]["baseline"] = sum(A["suites"][s]["agree"][key]["baseline"] for s in SUITES)
a = sum(A["suites"][s]["human_pairs"]["h2h_agree"] for s in SUITES); n = sum(A["suites"][s]["human_pairs"]["h2h_n"] for s in SUITES)
POOL["human~human"] = {"agree": a, "n": n, "rate": a / n}
a = sum(A["suites"][s]["baseline_majority"]["agree"] for s in SUITES); n = sum(A["suites"][s]["baseline_majority"]["n"] for s in SUITES)
POOL["baseline"] = {"agree": a, "n": n, "rate": a / n}
a = sum(A["suites"][s]["human_repeat"]["same_sign"] for s in SUITES); n = sum(A["suites"][s]["human_repeat"]["n"] for s in SUITES)
POOL["human_repeat"] = {"agree": a, "n": n, "tie_tie": sum(A["suites"][s]["human_repeat"]["tie_tie"] for s in SUITES)}
c = sum(A["suites"][s]["claude_consistent"]["consistent"] for s in SUITES); n = sum(A["suites"][s]["claude_consistent"]["n"] for s in SUITES)
POOL["claude_consistent"] = {"consistent": c, "n": n, "flip": sum(A["suites"][s]["claude_consistent"]["flip"] for s in SUITES)}
# pooled intervals: resample prompts within each suite (stratified), statistic over both suites together
CALL = {k: v for k, v in P.items() if common(v)}
def boot_pooled(stat):
    groups = {s: by_prompt({k: v for k, v in CALL.items() if v["suite"] == s}) for s in SUITES}
    rng = random.Random(SEED); xs = []
    for _ in range(B):
        ids = [i for s in SUITES for k in (rng.choice(sorted(groups[s])) for _ in groups[s]) for i in groups[s][k]]
        v = stat(ids)
        if v == v: xs.append(v)
    xs.sort(); return [xs[int(0.025 * len(xs))], xs[int(0.975 * len(xs)) - 1]]
def agree_rate(e1, e2):
    def st(ids):
        s = [k for k in ids if lean(P[k], e1) and lean(P[k], e2)]
        return sum(lean(P[k], e1) == lean(P[k], e2) for k in s) / len(s) if s else float("nan")
    return st
for key in ("claude~human", "astra~human", "claude~astra"): POOL[key]["ci"] = boot_pooled(agree_rate(*key.split("~")))
def h2h_pooled(ids):
    v = []
    for k in ids:
        sg = [sgn(r["s"][0]) for r in P[k].get("human", [])]
        v += [a == b for i, a in enumerate(sg) for b in sg[i + 1:] if a and b]
    return sum(v) / len(v) if v else float("nan")
POOL["human~human"]["ci"] = boot_pooled(h2h_pooled)
A["pooled"] = POOL
json.dump(A, open(os.path.join(D, "analysis.json"), "w"), ensure_ascii=False, indent=1)
for s in SUITES:
    o = A["suites"][s]; print("==", s, o["n_pairs_common"], o["n_pairs_all"])
    for k in ("human/overall", "claude/overall", "astra/overall", "astra120/overall"): print(" ", k, o["lean"][k])
    print("  prompt", {k: {x: v[x] for x in ("magi", "tie", "kling", "p_sign")} for k, v in o["prompt"].items()})
    print("  agree", o["agree"]); print("  items", {k: (v["agree"], v["n"]) for k, v in o["agree_items"].items()})
    print("  base", o["baseline_majority"], "hp", o["human_pairs"], "rep", o["human_repeat"]); print("  cons", o["claude_consistent"], "pos", o["astra_position"])
print({x: (A["suites"][x]["astra_position"], A["suites"][x]["human_position"]) for x in SUITES}); print(A["pooled"]); print({x: A["suites"][x]["astra_sample2"] for x in SUITES})
