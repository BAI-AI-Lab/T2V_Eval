"""95% intervals for batch scores, and paired differences between two runs.

Method: cluster bootstrap over prompts, as recommended for benchmark evals by Miller, "Adding Error Bars to Evals"
(arXiv 2411.00640): the videos of one prompt are one cluster, because videos of the same prompt are far more alike
than videos of different prompts. Each replicate gives every prompt a Poisson(1) weight (the Poisson bootstrap)
and recomputes each dimension as the weighted mean of its videos. The weights are drawn per prompt text, so
- a prompt shared by several dimensions gets the same weight in all of them (VBench's overall scores combine
  dimensions, and their errors are correlated through shared prompts), and
- two runs over the same prompts get the same weights, which gives a paired interval for their difference.
Intervals are percentile intervals over B replicates with a fixed seed, so a report is reproducible.

Only numpy is needed.
"""
import hashlib
import json
import os
import re

import numpy as np

B = 2000
SEED = 0
LEVEL = 0.95
# Percentile bootstrap intervals are too narrow with very few clusters; below this many prompts we give none.
MIN_PROMPTS = 10
_SAMPLE = re.compile(r"^(.*)-(\d+)\.mp4$")


def prompt_of(video_path):
    m = _SAMPLE.match(os.path.basename(video_path))
    return m.group(1) if m else os.path.basename(video_path)


# VBench stores imaging_quality's per-video MUSIQ scores on a 0-100 scale and divides only the average by 100
PER_VIDEO_SCALE = {"imaging_quality": 0.01}


def per_video(result_file, dim):
    """(official score, [(prompt, score)]) from a VBench *_eval_results.json, or (None, []) when the file has no
    single overall number (e.g. per-class results)."""
    data = json.load(open(result_file))[dim]
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[0], (int, float)) or \
            not isinstance(data[1], list):
        return None, []
    scale = PER_VIDEO_SCALE.get(dim, 1.0)
    rows = []
    for v in data[1]:
        s = v.get("video_results") if isinstance(v, dict) else None
        if isinstance(s, (bool, int, float)):
            rows.append((prompt_of(v["video_path"]), float(s) * scale))
    return float(data[0]), rows


class Clusters:
    """One dimension's videos grouped by prompt: sums and counts per prompt."""

    def __init__(self, rows, official=None):
        sums, counts = {}, {}
        for p, s in rows:
            sums[p] = sums.get(p, 0.0) + s
            counts[p] = counts.get(p, 0) + 1
        self.prompts = sorted(sums)
        self.sums = np.array([sums[p] for p in self.prompts])
        self.counts = np.array([counts[p] for p in self.prompts], dtype=float)
        self.mean = float(self.sums.sum() / self.counts.sum()) if self.prompts else None
        # VBench's own number; a few dimensions weight videos by frame count, so it can differ slightly from mean
        self.score = official if official is not None else self.mean
        self.rows = rows

    def restrict(self, prompts):
        keep = set(prompts)
        return Clusters([(p, s) for p, s in self.rows if p in keep])

    def replicates(self, weights):
        """weights: prompt -> array of B weights. Returns B weighted means (nan when every weight is 0)."""
        w = np.stack([weights[p] for p in self.prompts])  # prompts x B
        num = (w * self.sums[:, None]).sum(0)
        den = (w * self.counts[:, None]).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            return num / den


def poisson_weights(prompts, b=B, seed=SEED):
    """prompt -> B Poisson(1) weights. Each prompt's weights depend only on (prompt, b, seed), so the same prompt gets
    the same weights in every dimension, in every run and in every report."""
    out = {}
    for p in set(prompts):
        h = int.from_bytes(hashlib.sha1(p.encode("utf-8")).digest()[:8], "little")
        out[p] = np.random.default_rng([seed, h]).poisson(1.0, size=b).astype(float)
    return out


def interval(values, level=LEVEL):
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    if not len(v):
        return None
    a = (1 - level) / 2
    return [float(np.quantile(v, a)), float(np.quantile(v, 1 - a))]


def bootstrap(clusters, totals_fn=None, b=B, seed=SEED):
    """clusters: dim -> Clusters. Returns ({dim: [lo, hi]}, {total key: [lo, hi]} or None).

    totals_fn(scores: dim -> float) -> {key: float}; it is applied to every replicate, so the overall scores
    get intervals through VBench's own normalisation and weighting."""
    weights = poisson_weights([p for c in clusters.values() for p in c.prompts], b, seed)
    reps = {d: c.replicates(weights) for d, c in clusters.items() if c.prompts}
    dims = {d: interval(r) if len(clusters[d].prompts) >= MIN_PROMPTS else None for d, r in reps.items()}
    totals = None
    if totals_fn and reps:
        rows = []
        for i in range(b):
            scores = {d: float(r[i]) for d, r in reps.items()}
            if any(np.isnan(s) for s in scores.values()):
                continue
            rows.append(totals_fn(scores))
        if rows and all(len(clusters[d].prompts) >= MIN_PROMPTS for d in reps):
            totals = {k: interval([r[k] for r in rows]) for k in rows[0]}
    return dims, totals


def paired(clusters_a, clusters_b, totals_fn=None, b=B, seed=SEED):
    """Difference B - A per dimension (and overall), with intervals from shared prompt weights.

    Only dimensions present in both runs are compared. When the two runs scored different prompts for a dimension,
    the comparison uses only the prompts both have (`shared_only`), and the scores shown are on those prompts.
    Returns {"dims": {dim: {...}}, "totals": {...} or None}."""
    common = [d for d in clusters_a if d in clusters_b and clusters_a[d].prompts and clusters_b[d].prompts]
    out, ca_used, cb_used = {}, {}, {}
    for d in common:
        ca, cb = clusters_a[d], clusters_b[d]
        shared = sorted(set(ca.prompts) & set(cb.prompts))
        same = len(shared) == len(ca.prompts) == len(cb.prompts)
        ca_used[d], cb_used[d] = (ca, cb) if same else (ca.restrict(shared), cb.restrict(shared))
        out[d] = {"prompts_a": len(ca.prompts), "prompts_b": len(cb.prompts), "prompts_shared": len(shared),
                  "shared_only": not same}
    weights = poisson_weights([p for d in common for p in ca_used[d].prompts], b, seed)
    reps_a, reps_b = {}, {}
    for d in common:
        ca, cb = ca_used[d], cb_used[d]
        if not ca.prompts:
            out[d].update({"a": None, "b": None, "diff": None, "ci": None})
            continue
        a, bb = (ca.score, cb.score) if not out[d]["shared_only"] else (ca.mean, cb.mean)
        reps_a[d], reps_b[d] = ca.replicates(weights), cb.replicates(weights)
        enough = len(ca.prompts) >= MIN_PROMPTS
        out[d].update({"a": a, "b": bb, "diff": bb - a, "ci": interval(reps_b[d] - reps_a[d]) if enough else None})
    totals = None
    full = common and len(common) == len(clusters_a) == len(clusters_b) and len(reps_a) == len(common) and \
        not any(x["shared_only"] for x in out.values())
    if totals_fn and full:
        ta = totals_fn({d: out[d]["a"] for d in common})
        tb = totals_fn({d: out[d]["b"] for d in common})
        diffs = []
        for i in range(b):
            sa = {d: float(reps_a[d][i]) for d in common}
            sb = {d: float(reps_b[d][i]) for d in common}
            if any(np.isnan(v) for v in list(sa.values()) + list(sb.values())):
                continue
            ra, rb = totals_fn(sa), totals_fn(sb)
            diffs.append({k: rb[k] - ra[k] for k in ra})
        enough = all(len(ca_used[d].prompts) >= MIN_PROMPTS for d in common)
        totals = {k: {"a": ta[k], "b": tb[k], "diff": tb[k] - ta[k],
                      "ci": interval([x[k] for x in diffs]) if enough else None} for k in ta}
    return {"dims": out, "totals": totals}
