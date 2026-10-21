"""Checks for stats.py (no GPU, no VBench): interval coverage on simulated benchmarks, paired comparisons,
and reading VBench result files. Run: python batch/tests/test_stats.py"""
import json
import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import stats  # noqa: E402


def simulated_run(rng, n_prompts, samples, difficulty, shift=0.0):
    """Per-video scores in [0, 1]: each prompt has its own success rate (prompts differ a lot), videos are draws."""
    rows = []
    for i, p in enumerate(difficulty[:n_prompts]):
        for k in range(samples):
            rows.append((f"prompt {i}", float(rng.random() < min(1.0, p + shift))))
    return rows


def test_coverage():
    # The interval should cover the score of the whole prompt population about 95% of the time.
    rng = np.random.default_rng(1)
    trials, hits = 200, 0
    for t in range(trials):
        population = rng.beta(0.8, 1.2, size=5000)          # a large pool of prompts with mixed difficulty
        truth = float(population.mean())
        prompts = rng.choice(population, size=80, replace=False)
        c = {"spatial_relationship": stats.Clusters(simulated_run(rng, 80, 5, prompts))}
        ci = stats.bootstrap(c, b=1000, seed=t)[0]["spatial_relationship"]
        hits += ci[0] <= truth <= ci[1]
    cov = hits / trials
    assert 0.90 <= cov <= 0.99, cov
    return cov


def test_ignoring_clusters_is_too_narrow():
    # Treating the 5 videos of a prompt as independent understates the error: the clustered interval must be wider.
    rng = np.random.default_rng(2)
    prompts = rng.beta(0.5, 0.5, size=60)
    rows = simulated_run(rng, 60, 5, prompts)
    clustered = stats.bootstrap({"d": stats.Clusters(rows)}, b=2000)[0]["d"]
    naive = stats.bootstrap({"d": stats.Clusters([(f"v{i}", s) for i, (_, s) in enumerate(rows)])}, b=2000)[0]["d"]
    assert clustered[1] - clustered[0] > 1.3 * (naive[1] - naive[0]), (clustered, naive)


def test_paired():
    rng = np.random.default_rng(3)
    prompts = rng.beta(1, 1, size=90)
    a = simulated_run(rng, 90, 5, prompts)
    same = stats.paired({"d": stats.Clusters(a)}, {"d": stats.Clusters(list(a))})["dims"]["d"]
    assert same["diff"] == 0 and same["ci"] == [0.0, 0.0], same
    better = simulated_run(rng, 90, 5, prompts, shift=0.12)
    res = stats.paired({"d": stats.Clusters(a)}, {"d": stats.Clusters(better)})["dims"]["d"]
    assert res["ci"][0] > 0, res
    # pairing removes the prompt-difficulty spread, so the paired interval is narrower than two separate ones
    sep_a = stats.bootstrap({"d": stats.Clusters(a)}, b=2000, seed=11)[0]["d"]
    sep_b = stats.bootstrap({"d": stats.Clusters(better)}, b=2000, seed=12)[0]["d"]
    assert res["ci"][1] - res["ci"][0] < (sep_a[1] - sep_a[0]) + (sep_b[1] - sep_b[0])


def test_shared_prompts_and_small_sets():
    rng = np.random.default_rng(5)
    prompts = rng.beta(1, 1, size=40)
    a = stats.Clusters(simulated_run(rng, 40, 2, prompts))
    b = stats.Clusters([r for r in simulated_run(rng, 40, 2, prompts) if r[0] != "prompt 0"])
    res = stats.paired({"d": a}, {"d": b})["dims"]["d"]
    assert res["shared_only"] and res["prompts_shared"] == 39 and res["ci"], res
    assert abs(res["a"] - a.restrict(b.prompts).mean) < 1e-12
    small = stats.Clusters(simulated_run(rng, stats.MIN_PROMPTS - 1, 5, prompts))
    assert stats.bootstrap({"d": small})[0]["d"] is None
    assert stats.paired({"d": small}, {"d": small})["dims"]["d"]["ci"] is None


def test_totals_and_weights():
    rng = np.random.default_rng(4)
    pa, pb = rng.beta(2, 2, size=40), rng.beta(5, 2, size=40)
    c = {"x": stats.Clusters(simulated_run(rng, 40, 3, pa)), "y": stats.Clusters(simulated_run(rng, 40, 3, pb))}
    dims, totals = stats.bootstrap(c, lambda s: {"total": (s["x"] + s["y"]) / 2}, b=500)
    lo, hi = totals["total"]
    point = (c["x"].mean + c["y"].mean) / 2
    assert lo < point < hi and hi - lo < dims["x"][1] - dims["x"][0] + dims["y"][1] - dims["y"][0]
    w1 = stats.poisson_weights(["a", "b"], b=50)
    w2 = stats.poisson_weights(["b", "c", "a"], b=50)
    assert (w1["a"] == w2["a"]).all() and (w1["b"] == w2["b"]).all()


def test_result_file():
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "x_eval_results.json")
        json.dump({"dynamic_degree": [0.5, [
            {"video_path": "/r/videos/a dog running-0.mp4", "video_results": True},
            {"video_path": "/r/videos/a dog running-1.mp4", "video_results": False},
            {"video_path": "/r/videos/a cat-0.mp4", "video_results": 1.0}]]}, open(f, "w"))
        official, rows = stats.per_video(f, "dynamic_degree")
        assert official == 0.5 and rows == [("a dog running", 1.0), ("a dog running", 0.0), ("a cat", 1.0)], rows
        c = stats.Clusters(rows, official)
        assert c.prompts == ["a cat", "a dog running"] and c.score == 0.5 and abs(c.mean - 2 / 3) < 1e-9


if __name__ == "__main__":
    cov = test_coverage()
    test_ignoring_clusters_is_too_narrow()
    test_paired()
    test_shared_prompts_and_small_sets()
    test_totals_and_weights()
    test_result_file()
    print(f"ok (coverage {cov:.3f})")
