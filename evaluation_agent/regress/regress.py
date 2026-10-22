"""Regression suite for the Evaluation Agent itself (#18): fixed questions, known answers, several trials per runner.

Each golden question (golden.jsonl) is about a model whose full-benchmark scores are known, so every dimension the
agent visits can be graded. For modelscope-official the answer is VBench's published full score (all prompts x 5
samples of the same official videos the agent replays); for `run:<name>` it is that batch run's report.

Per trial, for every dimension the agent scored:
- tier from the agent's point estimate vs the true tier: exact / within one tier;
- harness runner only: does its 95% interval contain the true score (coverage), how many tiers it spans, and did it
  commit to a single tier (decided) -- and if so, was that tier right;
- did the agent look at a dimension the question is about (relevant).
Trials that stopped or crashed because videos could not be obtained (e.g. Google Drive quota) say nothing about the
agent; they are counted as "infrastructure" and left out of every other number.
A trial passes when it was relevant and every claim it made was right: for the upstream runner the single tier of
each dimension; for the harness runner the tier range of each dimension (the true tier inside it).
pass^k is the share of questions that pass in all k trials (Yao et al., tau-bench, arXiv 2406.12045): it measures
whether the agent is reliably right, not just sometimes right. Also reported: videos scored and seconds per trial.

  # in the activated vbench env, with `open_ea.sh start` running; scores on GPU $EVAL_GPU (default 1)
  python regress.py run   [--runners harness,upstream] [--trials 3] [--only id,id] [--out DIR]
  python regress.py score [--out DIR]                                                           # offline; writes report.md
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.environ.get("EA_AGENT_DIR", os.path.join(HERE, "..", "eval_agent"))
OUT = os.environ.get("EA_REGRESS_DIR", "/var/log/open-ea/regress")
RUNS = os.environ.get("T2V_RUNS_DIR", "/opt/t2v_runs")
SCRIPTS = {"harness": "t2v_agent.py", "upstream": "eval_agent_for_vbench_open.py"}
# VBench paper, ModelScope row (the videos modelscope-official replays)
PAPER_MODELSCOPE = {
    "subject_consistency": 0.8987, "background_consistency": 0.9529, "motion_smoothness": 0.9579,
    "dynamic_degree": 0.6639, "aesthetic_quality": 0.5206, "imaging_quality": 0.5857, "object_class": 0.8225,
    "multiple_objects": 0.3898, "human_action": 0.9240, "color": 0.8172, "spatial_relationship": 0.3368,
    "scene": 0.3926, "appearance_style": 0.2339, "temporal_style": 0.2537, "overall_consistency": 0.2567,
}
TIER_ORDER = ["Very High", "High", "Moderate", "Low", "Very Low"]


def load_golden(path=os.path.join(HERE, "golden.jsonl")):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def load_tiers(tsv):
    out = {}
    with open(tsv, encoding="utf-8") as f:
        labels = f.readline().rstrip("\n").split("\t")[1:]
        for line in f:
            cells = line.rstrip("\n").split("\t")
            if len(cells) > 1:
                out[cells[0].strip().lower().replace(" ", "_")] = [
                    (lab, float(c.strip().strip("[)").split(",")[0])) for lab, c in zip(labels, cells[1:])]
    return out


def tier_of(bounds, score):
    return next((lab for lab, low in bounds if score >= low), bounds[-1][0])


def truth_for(model):
    if model == "modelscope-official":
        return PAPER_MODELSCOPE
    if model.startswith("run:"):
        rep = json.load(open(os.path.join(RUNS, model[4:], "report.json")))
        return {d["dimension"]: d["score"] for d in rep["dimensions"] if d["score"] is not None}
    raise ValueError(f"no known full-benchmark scores for {model}")


# ---- running
def trial_dir(out, runner, qid, k):
    return os.path.join(out, runner, qid, f"t{k}")


def transcript_of(d):
    hits = sorted(glob.glob(os.path.join(d, "*", "*", "eval_results.json")))
    return hits[-1] if hits else None


def run(args):
    golden = [g for g in load_golden() if not args.only or g["id"] in args.only.split(",")]
    # scoring GPU like open_ea.sh ask; GRiT must not look for BERT online
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": os.environ.get("EVAL_GPU", "1"), "HF_HUB_OFFLINE": "1"}
    for runner in args.runners.split(","):
        for g in golden:
            for k in range(args.trials):
                d = trial_dir(args.out, runner, g["id"], k)
                t = transcript_of(d)
                if t and is_finished(json.load(open(t))):
                    continue  # resumable: finished trials are kept
                os.makedirs(d, exist_ok=True)
                cmd = [sys.executable, SCRIPTS[runner], "--user_query", g["question"], "--model", g["model"],
                       "--output-dir", d]
                if runner == "harness":
                    cmd += ["--seed", f"regress-{g['id']}-{k}"]
                t0 = time.time()
                with open(os.path.join(d, "log.txt"), "w") as log:
                    rc = subprocess.run(cmd, cwd=AGENT, stdout=log, stderr=subprocess.STDOUT, env=env).returncode
                json.dump({"rc": rc, "seconds": round(time.time() - t0, 1), "cmd": cmd[1:]},
                          open(os.path.join(d, "trial.json"), "w"), indent=1)
                print(f"{runner} {g['id']} t{k}: rc={rc} {time.time() - t0:.0f}s", flush=True)


def is_finished(transcript):
    last = transcript[-1] if transcript else {}
    return bool(last.get("summary") or last.get("stopped"))


# ---- scoring
def grade_trial(transcript, g, truth, bounds):
    """Claims of one trial, one row per dimension scored, plus whether the trial passes."""
    harness = bool((transcript[0] or {}).get("harness"))
    last = {}
    for step in transcript[1:]:
        if isinstance(step, dict) and step.get("eval_results") and step.get("tool"):
            last[step["tool"]] = step
    rows = []
    for dim, step in last.items():
        if dim not in truth or dim not in bounds:
            continue
        t = truth[dim]
        true_tier = tier_of(bounds[dim], t)
        h = step.get("harness")
        est = h["estimate"] if h else step["eval_results"]["score"][0]
        if est is None:
            continue
        est = float(est)
        est_tier = tier_of(bounds[dim], est)
        gap = abs(TIER_ORDER.index(est_tier) - TIER_ORDER.index(true_tier))
        row = {"dimension": dim, "truth": t, "true_tier": true_tier, "estimate": est, "estimate_tier": est_tier,
               "exact": gap == 0, "within_one": gap <= 1}
        if h:
            lo, hi = h["ci"]
            row.update({"ci": h["ci"], "covered": lo - 1e-9 <= t <= hi + 1e-9, "tiers": h["tiers"],
                        "span": len(h["tiers"]), "decided": h["decided"],
                        "claim_right": true_tier in h["tiers"], "videos": h["n"]})
        else:
            row.update({"claim_right": gap == 0, "videos": len(step["eval_results"]["score"][1])})
        rows.append(row)
    relevant = any(d in g["expect_dims"] for d in last)
    return {"harness": harness, "rows": rows, "relevant": relevant, "finished": is_finished(transcript),
            "passed": relevant and bool(rows) and all(r["claim_right"] for r in rows)}


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def score(args, tsv):
    bounds = load_tiers(tsv)
    golden = load_golden()
    out = {}
    runners = sorted(r for r in os.listdir(args.out) if os.path.isdir(os.path.join(args.out, r))) \
        if os.path.isdir(args.out) else []
    for runner in runners:
        per_q, trials, infra = {}, [], []
        for g in golden:
            for d in sorted(glob.glob(os.path.join(args.out, runner, g["id"], "t*"))):
                t = transcript_of(d)
                meta = json.load(open(os.path.join(d, "trial.json"))) if os.path.exists(os.path.join(d, "trial.json")) else {}
                logf = os.path.join(d, "log.txt")
                log = open(logf, errors="replace").read() if os.path.exists(logf) else ""
                tr = json.load(open(t)) if t else None
                if (tr and (tr[-1] or {}).get("stopped") == "videos_unavailable") or (meta.get("rc") and "QuotaExceeded" in log):
                    infra.append(g["id"])
                    continue
                if not tr:
                    trials.append({"id": g["id"], "missing": True, "passed": False, "rows": [], "relevant": False})
                    per_q.setdefault(g["id"], []).append(False)
                    continue
                r = grade_trial(tr, g, truth_for(g["model"]), bounds)
                r.update({"id": g["id"], "seconds": meta.get("seconds")})
                trials.append(r)
                per_q.setdefault(g["id"], []).append(r["passed"])
        rows = [row for t in trials for row in t["rows"]]
        hrows = [row for row in rows if "covered" in row]
        k = min((len(v) for v in per_q.values()), default=0)
        out[runner] = {
            "questions": len(per_q), "trials": len(trials), "k": k, "infrastructure": len(infra),
            "finished": mean(t.get("finished", False) for t in trials),
            "relevant": mean(t["relevant"] for t in trials),
            "dims_graded": len(rows),
            "exact": mean(r["exact"] for r in rows), "within_one": mean(r["within_one"] for r in rows),
            "claims_right": mean(r["claim_right"] for r in rows),
            "coverage": mean(r["covered"] for r in hrows), "mean_span": mean(r["span"] for r in hrows),
            "decided": mean(r["decided"] for r in hrows),
            "decided_right": mean(r["exact"] for r in hrows if r["decided"]),
            "pass1": mean(t["passed"] for t in trials),
            "pass_k": mean(all(v[:k]) for v in per_q.values()) if k else None,
            "videos_per_trial": mean(sum(r["videos"] for r in t["rows"]) for t in trials if not t.get("missing")),
            "seconds_per_trial": mean(t["seconds"] for t in trials if t.get("seconds")),
            "per_question": {q: v for q, v in per_q.items()}, "trial_rows": trials,
        }
    json.dump(out, open(os.path.join(args.out, "report.json"), "w"), indent=1, ensure_ascii=False)
    md = markdown(out)
    open(os.path.join(args.out, "report.md"), "w", encoding="utf-8").write(md)
    return md


def markdown(res):
    f = lambda x: "—" if x is None else f"{100 * x:.0f}%"
    g = lambda x, n=1: "—" if x is None else f"{x:.{n}f}"
    lines = ["# Agent 回归测试", "",
             "| 指标 | " + " | ".join(res) + " |", "|---|" + "---|" * len(res)]
    rows = [("问题数 × 次数", lambda r: f"{r['questions']} × {r['k']}"),
            ("因取不到视频而停下或崩溃（不计入下面的指标）", lambda r: str(r["infrastructure"])),
            ("跑完（有结论或到轮数上限）", lambda r: f(r["finished"])),
            ("看了问题相关的维度", lambda r: f(r["relevant"])),
            ("评过的维度数", lambda r: str(r["dims_graded"])),
            ("按估计值的等级：完全对", lambda r: f(r["exact"])),
            ("按估计值的等级：差一级以内", lambda r: f(r["within_one"])),
            ("给出的结论是对的（原版：单一等级；改进版：等级范围含真值）", lambda r: f(r["claims_right"])),
            ("改进版：区间盖住全量分数", lambda r: f(r["coverage"])),
            ("改进版：区间平均跨几个等级", lambda r: g(r["mean_span"])),
            ("改进版：定到单一等级的比例", lambda r: f(r["decided"])),
            ("改进版：定了等级时等级对", lambda r: f(r["decided_right"])),
            ("pass^1", lambda r: f(r["pass1"])),
            ("pass^k（k 次全对的问题比例）", lambda r: f(r["pass_k"])),
            ("每次评测的视频数", lambda r: g(r["videos_per_trial"])),
            ("每次评测的秒数", lambda r: g(r["seconds_per_trial"], 0))]
    for name, fn in rows:
        lines.append(f"| {name} | " + " | ".join(fn(r) for r in res.values()) + " |")
    lines += ["", "真值：modelscope-official 用 VBench 论文里 ModelScope 的全量分数（同一批官方视频，全部提示词 × 5 个样本）。",
              "改进版定不下等级时只给等级范围，所以「结论是对的」对它更容易；要同时看「区间平均跨几个等级」和「定到单一等级的比例」。"]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--runners", default="harness,upstream")
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--only", default=None, help="comma-separated question ids")
    p.add_argument("--out", default=OUT)
    p = sub.add_parser("score")
    p.add_argument("--out", default=OUT)
    p.add_argument("--score-table", default=os.path.join(AGENT, "vbench_dimension_scores.tsv"))
    a = ap.parse_args()
    if a.cmd == "run":
        run(a)
    else:
        print(score(a, a.score_table))


if __name__ == "__main__":
    main()
