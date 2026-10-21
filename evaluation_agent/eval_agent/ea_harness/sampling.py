"""Harness-side sampling for the Evaluation Agent: the code, not the language model, decides which videos to score.

Why: when an LLM picks the prompts, it picks easy, familiar ones, and the average comes out too high. A uniformly
random draw has no such bias (Kossen et al., "Active Testing", ICML 2021, show that selected test points bias the
estimate unless reweighted; tinyBenchmarks, ICML 2024, uses uniform random sampling as its unbiased baseline).

A dimension's population is every video full VBench would score for it: each of its prompts x 5 samples. Videos are
drawn in one uniformly random order without replacement, so no prompt/sample is scored twice, and later rounds on
the same dimension continue the same order. The interval is the without-replacement betting confidence sequence
(confseq_lite.betting_cs with N = population size), whose target is exactly the full-VBench score of that
population; stopping is decided from that interval.
"""
import json
import os
import random

import numpy as np

from .confseq_lite import betting_cs

SAMPLES = 5  # VBench scores 5 videos per prompt
TIER_NAMES = ["Very High", "High", "Moderate", "Low", "Very Low"]
# videos where VBench's color tool detects no object are dropped from its average, so the population behind the
# score is not known in advance: use the (more conservative) with-replacement interval for it
UNKNOWN_POPULATION = {"color"}


def load_tiers(tsv_path):
    """dim -> [(tier, lower bound)], highest tier first, from vbench_dimension_scores.tsv."""
    out = {}
    with open(tsv_path, encoding="utf-8") as f:
        labels = f.readline().rstrip("\n").split("\t")[1:]
        for line in f:
            cells = line.rstrip("\n").split("\t")
            if len(cells) > 1:
                out[cells[0].strip().lower().replace(" ", "_")] = [
                    (lab, float(c.strip().strip("[)").split(",")[0])) for lab, c in zip(labels, cells[1:])]
    return out


def tier_of(bounds, score):
    return next((lab for lab, low in bounds if score >= low), bounds[-1][0])


def tiers_between(bounds, lo, hi):
    """Every tier the interval [lo, hi] touches, highest first."""
    top, bottom = tier_of(bounds, hi), tier_of(bounds, lo)
    names = [lab for lab, _ in bounds]
    return names[names.index(top): names.index(bottom) + 1]


def load_prompts(full_info, dim):
    """[{prompt, auxiliary_info?}] of one dimension, in VBench_full_info.json order."""
    out = []
    for item in json.load(open(full_info, encoding="utf-8")):
        if dim not in item["dimension"]:
            continue
        rec = {"prompt": item["prompt_en"]}
        aux = item.get("auxiliary_info", {}).get(dim)
        if aux:
            rec["auxiliary_info"] = next(iter(aux.values()))
        out.append(rec)
    return out


class DimensionSample:
    """The random draw for one dimension, kept across rounds."""

    def __init__(self, dim, prompts, available, seed, alpha=0.05):
        """available(prompt) -> sample indices the model can provide for it (replay) or range(SAMPLES) (generator)."""
        self.dim = dim
        self.alpha = alpha
        self.aux = {p["prompt"]: p.get("auxiliary_info") for p in prompts}
        pool = [(p["prompt"], i) for p in prompts for i in available(p["prompt"])]
        # a per-dimension stream, so asking about dimensions in another order does not change each one's draw
        self.seed = f"{seed}:{dim}"
        random.Random(self.seed).shuffle(pool)
        self.order = pool
        self.N = len(pool)
        self.drawn = 0
        self.values = []    # per-video scores in [0, 1], in draw order
        self.videos = []    # [{prompt, sample, video_path, video_results}] in draw order

    def next_batch(self, k):
        batch = self.order[self.drawn: self.drawn + k]
        self.drawn += len(batch)
        return batch

    def add(self, records):
        for r in records:
            v = r["video_results"]
            v = float(v) if isinstance(v, (bool, int, float)) else float("nan")
            if np.isnan(v):
                continue
            self.values.append(min(1.0, max(0.0, v)))
            self.videos.append(r)

    @property
    def n(self):
        return len(self.values)

    def estimate(self):
        return float(np.mean(self.values)) if self.values else None

    def interval(self):
        if not self.values:
            return None
        lo, hi = betting_cs(self.values, alpha=self.alpha,
                            N=None if self.dim in UNKNOWN_POPULATION else self.N)
        return [float(lo[-1]), float(hi[-1])]

    def exhausted(self):
        return self.drawn >= self.N


def evidence(sample, bounds, stop_reason=None):
    """What the harness knows about a dimension: estimate, interval, the tiers it spans, and why sampling stopped."""
    ci = sample.interval()
    est = sample.estimate()
    tiers = tiers_between(bounds, *ci) if ci else []
    return {"dimension": sample.dim, "estimate": est, "ci": ci, "tiers": tiers, "decided": len(tiers) == 1,
            "n": sample.n, "population": sample.N, "drawn": sample.drawn, "stop": stop_reason,
            "exact": sample.exhausted() and sample.dim not in UNKNOWN_POPULATION, "mode": "sampled"}


def describe(ev, alpha=0.05):
    """Plain-English lines appended to the observation the planner sees (inside <information>)."""
    pct = int(round(100 * (1 - alpha)))
    if ev["mode"] == "full_results":
        return [f"- Exact: computed from all {ev['n']} videos of this dimension in the finished batch run "
                f"(no sampling, no new videos).",
                f"- Tier: {ev['tiers'][0]}."]
    lines = [f"- Videos scored for this dimension so far: {ev['n']}, drawn uniformly at random without replacement "
             f"from its {ev['population']} benchmark videos (prompts x samples), so the average is unbiased."]
    if ev.get("unavailable"):
        lines.append(f"- {ev['unavailable']} drawn videos could not be obtained this round and were skipped.")
    if ev["ci"]:
        lo, hi = ev["ci"]
        lines.append(f"- {pct}% confidence interval for the full-benchmark score: [{lo:.4f}, {hi:.4f}] "
                     f"(valid at every round, so it can be used to decide when to stop).")
        if ev["decided"]:
            lines.append(f"- Tier: {ev['tiers'][0]} (the whole interval lies in this tier).")
        else:
            lines.append(f"- Tier: not yet determined; the interval spans {ev['tiers'][0]} to {ev['tiers'][-1]}. "
                         f"Do not report a single tier for this dimension.")
    return lines
