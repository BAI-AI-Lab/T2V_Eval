"""Checks for the agent harness (eval_agent/ea_harness): no GPU, no VBench, no language model.
Run: python evaluation_agent/tests/test_harness.py"""
import json
import os
import re
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval_agent"))
from ea_harness import run_results  # noqa: E402
from ea_harness.confseq_lite import betting_cs  # noqa: E402
from ea_harness.plan_format import PLAN_REGEX  # noqa: E402
from ea_harness.sampling import DimensionSample, describe, evidence, tier_of, tiers_between  # noqa: E402

# spatial_relationship row of vbench_dimension_scores.tsv
SPATIAL = [("Very High", 0.6635), ("High", 0.5350), ("Moderate", 0.4332), ("Low", 0.3586), ("Very Low", 0.0)]


def test_matches_confseq():
    # reference values from confseq.betting.betting_cs (github.com/gostevehoward/confseq @ 5ffe733)
    x = np.random.default_rng(0).random(50)
    lo, hi = betting_cs(x, running_intersection=True)
    assert np.allclose(lo[[9, 24, 49]], [0.237, 0.311, 0.396]) and np.allclose(hi[[9, 24, 49]], [0.795, 0.677, 0.642])
    lo, hi = betting_cs(x, N=200, running_intersection=True)
    assert np.allclose(lo[[9, 24, 49]], [0.24, 0.321, 0.41]) and np.allclose(hi[[9, 24, 49]], [0.788, 0.668, 0.629])
    lo, hi = betting_cs(x[:20], N=20)  # the whole population seen: the interval is the exact mean
    assert abs(lo[-1] - x[:20].mean()) < 1e-9 and abs(hi[-1] - x[:20].mean()) < 1e-9


def population(rng, n_prompts=84, binary=True):
    """Per-video scores of one dimension: prompts differ a lot, the 5 samples of a prompt vary around it."""
    p = rng.beta(0.6, 0.9, size=n_prompts)
    if binary:
        return [(f"prompt {i}", k, float(rng.random() < p[i])) for i in range(n_prompts) for k in range(5)]
    return [(f"prompt {i}", k, float(np.clip(p[i] * 0.4 + 0.3 + rng.normal(0, 0.05), 0, 1)))
            for i in range(n_prompts) for k in range(5)]


def run_policy(values_by_item, sample, batch=8, budget=96):
    """The runner's stopping rule: score in batches, stop when the interval sits in one tier or at the budget."""
    while sample.n < budget:
        b = sample.next_batch(batch)
        if not b:
            break
        sample.add([{"prompt": p, "sample": k, "video_path": "", "video_results": values_by_item[(p, k)]}
                    for p, k in b])
        if evidence(sample, SPATIAL)["decided"]:
            break
    return evidence(sample, SPATIAL)


def test_coverage_with_adaptive_stopping():
    # Anytime validity: even when we stop as soon as the interval looks decided, it covers the full score >= 95%.
    rng = np.random.default_rng(7)
    trials, hits, wrong_tier, decided = 300, 0, 0, 0
    for t in range(trials):
        pop = population(rng, binary=t % 2 == 0)
        truth = float(np.mean([v for _, _, v in pop]))
        values = {(p, k): v for p, k, v in pop}
        prompts = sorted({p for p, _, _ in pop}, key=lambda s: int(s.split()[1]))
        s = DimensionSample("spatial_relationship", [{"prompt": p} for p in prompts], lambda p: range(5), seed=t)
        ev = run_policy(values, s)
        hits += ev["ci"][0] <= truth <= ev["ci"][1]
        if ev["decided"]:
            decided += 1
            wrong_tier += ev["tiers"][0] != tier_of(SPATIAL, truth)
    assert hits / trials >= 0.95, hits / trials
    assert wrong_tier <= 0.05 * max(decided, 1), (wrong_tier, decided)
    return hits / trials, decided / trials


def test_sampling_order():
    prompts = [{"prompt": f"p{i}"} for i in range(30)]
    a = DimensionSample("color", prompts, lambda p: range(5), seed="s1")
    first, second = a.next_batch(8), a.next_batch(8)
    assert len(set(first + second)) == 16, "a later round must not repeat an earlier draw"
    b = DimensionSample("color", prompts, lambda p: range(5), seed="s1")
    assert b.next_batch(16) == first + second, "same seed, same order"
    c = DimensionSample("scene", prompts, lambda p: range(5), seed="s1")
    assert c.next_batch(16) != first + second, "each dimension has its own stream"
    replay = DimensionSample("color", prompts, lambda p: [0, 2] if p == "p0" else [], seed="x")
    assert replay.N == 2 and sorted(replay.next_batch(10)) == [("p0", 0), ("p0", 2)] and replay.exhausted()


def test_tiers_and_text():
    assert tier_of(SPATIAL, 0.70) == "Very High" and tier_of(SPATIAL, 0.30) == "Very Low"
    assert tiers_between(SPATIAL, 0.40, 0.60) == ["High", "Moderate", "Low"]
    s = DimensionSample("spatial_relationship", [{"prompt": "a"}], lambda p: range(5), seed=1)
    s.add([{"prompt": "a", "sample": 0, "video_path": "", "video_results": 1.0}])
    text = "\n".join(describe(evidence(s, SPATIAL)))
    assert "not yet determined" in text and "Do not report a single tier" in text, text


def test_plan_format():
    ok = ["<think>Start with the basics.</think><tool>Spatial Relationship</tool>",
          "<think>Enough evidence.</think>\n<summary>The model handles color well.</summary>",
          "<think>x</think><tool>Basic Spatial Relationships</tool>"]  # the name is mapped (or retried) later
    bad = ["<tool>Color</tool>", "<think>x</think><tool>Color</tool> extra", "<think>x</think>Color",
           "<think>x</think><tool>Color</tool><summary>y</summary>"]
    assert all(re.fullmatch(PLAN_REGEX, x) for x in ok)
    assert not any(re.fullmatch(PLAN_REGEX, x) for x in bad)
    past = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ea3b_responses.json")))
    assert all(re.fullmatch(PLAN_REGEX, x.strip()) for x in past), "every past EA-3B answer must stay allowed"


def test_full_results():
    with tempfile.TemporaryDirectory() as d:
        run_results.RUNS = d
        out = os.path.join(d, "r1", "eval", "imaging_quality")
        os.makedirs(out)
        rows = [{"video_path": f"/x/videos/a cat-{i}.mp4", "video_results": 70.0 + i} for i in range(5)] + \
               [{"video_path": f"/x/videos/a dog-{i}.mp4", "video_results": 40.0} for i in range(5)]
        json.dump({"imaging_quality": [0.561, rows]}, open(os.path.join(out, "x_eval_results.json"), "w"))
        r = run_results.full_results("r1", "imaging_quality")
        assert r["score"] == 0.561 and r["n"] == 10
        assert [p for p, _, _ in r["prompts"]] == ["a dog", "a cat"] and abs(r["prompts"][1][1] - 0.72) < 1e-9
        assert run_results.full_results("r1", "color") is None


if __name__ == "__main__":
    test_matches_confseq()
    cov, dec = test_coverage_with_adaptive_stopping()
    test_sampling_order()
    test_tiers_and_text()
    test_plan_format()
    test_full_results()
    print(f"ok (coverage with adaptive stopping {cov:.3f}, decided in {dec:.0%} of runs)")
