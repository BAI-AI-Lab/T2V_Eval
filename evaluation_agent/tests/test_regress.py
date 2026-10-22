"""Checks for regress/regress.py grading on synthetic transcripts (no GPU, no language model).
Run: python evaluation_agent/tests/test_regress.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "regress"))
import regress  # noqa: E402

TSV = ("Dimension\tVery High\tHigh\tModerate\tLow\tVery Low\n"
       "Spatial Relationship\t[0.6635, 1.0)\t[0.5350, 0.6635)\t[0.4332, 0.5350)\t[0.3586, 0.4332)\t[0.0, 0.3586)\n"
       "Color\t[0.9057, 1.0)\t[0.8749, 0.9057)\t[0.8531, 0.8749)\t[0.7957, 0.8531)\t[0.0, 0.7957)\n")
G = {"id": "spatial_1", "question": "q", "model": "modelscope-official", "expect_dims": ["spatial_relationship"]}


def upstream(score, tool="spatial_relationship"):
    return [{"user_query": "q"}, {"tool": tool, "round": 1, "eval_results": {"score": [score, [{}, {}, {}]]}},
            {"thought": "t", "summary": "s"}]


def harness(est, ci, tiers, tool="spatial_relationship"):
    h = {"estimate": est, "ci": ci, "tiers": tiers, "decided": len(tiers) == 1, "n": 72}
    return [{"user_query": "q", "harness": {"seed": "x"}},
            {"tool": tool, "round": 1, "harness": h, "eval_results": {"score": [est, []]}},
            {"thought": "t", "summary": "s", "evidence": [h]}]


def main():
    with tempfile.TemporaryDirectory() as d:
        tsv = os.path.join(d, "t.tsv")
        open(tsv, "w").write(TSV)
        bounds = regress.load_tiers(tsv)
        truth = regress.PAPER_MODELSCOPE
        # upstream: 0.70 -> Very High vs truth 0.3368 Very Low: wrong, 4 tiers off
        r = regress.grade_trial(upstream(0.70), G, truth, bounds)
        assert not r["passed"] and not r["rows"][0]["within_one"] and r["rows"][0]["true_tier"] == "Very Low", r
        assert regress.grade_trial(upstream(0.30), G, truth, bounds)["passed"]
        # harness: interval covers the truth and the tier range holds the true tier -> passes, but undecided
        r = regress.grade_trial(harness(0.286, [0.109, 0.38], ["Low", "Very Low"]), G, truth, bounds)
        assert r["passed"] and r["rows"][0]["covered"] and r["rows"][0]["span"] == 2 and not r["rows"][0]["decided"], r
        r = regress.grade_trial(harness(0.6, [0.55, 0.65], ["High"]), G, truth, bounds)
        assert not r["passed"] and not r["rows"][0]["covered"], r
        # wrong dimension only: not relevant, so it fails even if its claim was right
        r = regress.grade_trial(upstream(0.82, tool="color"), G, truth, bounds)
        assert r["rows"][0]["claim_right"] and not r["relevant"] and not r["passed"], r
        # end to end: two runners x 2 trials on disk, then score
        out = os.path.join(d, "out")
        cases = {"harness": [harness(0.286, [0.109, 0.38], ["Low", "Very Low"]), harness(0.30, [0.2, 0.36], ["Low", "Very Low"])],
                 "upstream": [upstream(0.70), upstream(0.30)]}
        for runner, ts in cases.items():
            for k, t in enumerate(ts):
                p = os.path.join(regress.trial_dir(out, runner, "spatial_1", k), "modelscope-official", "run")
                os.makedirs(p)
                json.dump(t, open(os.path.join(p, "eval_results.json"), "w"))
                json.dump({"rc": 0, "seconds": 10 + k}, open(os.path.join(p, "..", "..", "trial.json"), "w"))
        regress.load_golden = lambda path=None: [G]

        class A:
            pass
        a = A()
        a.out = out
        md = regress.score(a, tsv)
        rep = json.load(open(os.path.join(out, "report.json")))
        assert rep["harness"]["pass_k"] == 1.0 and rep["upstream"]["pass_k"] == 0.0, rep
        assert rep["upstream"]["pass1"] == 0.5 and rep["harness"]["coverage"] == 1.0 and rep["harness"]["k"] == 2
        assert "pass^k" in md
        # a run stopped by missing videos is infrastructure, not a failure of the agent
        p = os.path.join(regress.trial_dir(out, "harness", "spatial_1", 2), "modelscope-official", "run")
        os.makedirs(p)
        json.dump([{"user_query": "q", "harness": {}}, {"stopped": "videos_unavailable"}],
                  open(os.path.join(p, "eval_results.json"), "w"))
        regress.score(a, tsv)
        rep = json.load(open(os.path.join(out, "report.json")))
        assert rep["harness"]["infrastructure"] == 1 and rep["harness"]["trials"] == 2, rep["harness"]
        assert regress.grade_trial(harness(None, None, []), G, truth, bounds)["rows"] == []
    print("ok")


if __name__ == "__main__":
    main()
