"""Open-EA with a statistical harness: the planner chooses what to look at, the code decides how much and when to stop.

Same planner (EA-3B), same 15 VBench tools and the same trajectory format as upstream eval_agent_for_vbench_open.py,
which stays as the baseline. What changes for each tool call:

1. Sampling (#12, #14): videos are drawn uniformly at random without replacement from the dimension's whole
   benchmark population (prompts x 5 samples), by a seeded random order that later rounds continue. No language
   model picks prompts, so there is no selection bias and nothing is drawn twice.
2. Interval and stopping (#13): after each batch, an anytime-valid 95% confidence sequence for the full-benchmark
   score (Waudby-Smith & Ramdas, NeurIPS 2020 / JRSS-B 2024, via confseq_lite). Sampling stops once the interval
   lies inside one tier, or at the per-call budget; then the planner sees the tier or "not yet determined".
3. Finished batch runs (#15): for `run:<name>` with the dimension already evaluated, the exact score from all of
   the run's videos, plus its weakest and strongest prompts. No new scoring.
4. Constrained planner output (#19): vLLM structured outputs restrict EA-3B to its trained tag format and the 15
   tool names (ea_harness/guided.py).

  python t2v_agent.py --user_query "How well does the model handle spatial relationships?" --model modelscope-official
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from eval_agent_for_vbench_open import OpenEvalAgent, SCRIPT_DIR
from ea_harness import run_results
from ea_harness.guided import GuidedPlanner
from ea_harness.sampling import DimensionSample, describe, evidence, load_prompts, load_tiers, SAMPLES
from open_ea_utils import save_json
from system_prompts import sys_prompts

VERSION = "harness-1"
FULL_INFO = SCRIPT_DIR / "eval_tools" / "vbench" / "VBench_full_info.json"


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--user_query", required=True)
    p.add_argument("--model", default="modelscope-official")
    p.add_argument("--planner-base-url", default=os.environ.get("OPEN_EA_PLANNER_URL", "http://127.0.0.1:12333/v1"))
    p.add_argument("--planner-model", default=os.environ.get("OPEN_EA_PLANNER_MODEL", "eval-agent"))
    p.add_argument("--max-rounds", type=int, default=10)
    p.add_argument("--max-agent-attempts", type=int, default=3)
    p.add_argument("--temperature", type=float, default=0.5)
    p.add_argument("--batch", type=int, default=int(os.environ.get("EA_BATCH", 8)),
                   help="videos scored per step inside one tool call (default 8)")
    p.add_argument("--max-videos", type=int, default=int(os.environ.get("EA_MAX_VIDEOS", 24)),
                   help="most new videos one tool call may score before it reports back (default 24)")
    p.add_argument("--alpha", type=float, default=0.05, help="1 - confidence level (default 0.05 for 95%%)")
    p.add_argument("--seed", default=os.environ.get("EA_SEED"), help="sampling seed (default: random, recorded)")
    p.add_argument("--no-guided", action="store_true", help="do not constrain the planner's output")
    p.add_argument("--output-dir", type=Path, default=SCRIPT_DIR / "eval_vbench_results")
    p.add_argument("--score-table", type=Path, default=SCRIPT_DIR / "vbench_dimension_scores.tsv")
    a = p.parse_args()
    if a.batch < 1 or a.max_videos < 1 or a.max_rounds < 1:
        p.error("--batch, --max-videos and --max-rounds must be at least 1")
    return a


def safe_name(prompt, sample):
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:10]
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", prompt.strip()).strip("._-")[:120] or "sample"
    return f"{clean}_{digest}-{sample}.mp4"


class HarnessAgent(OpenEvalAgent):
    def __init__(self, args):
        super().__init__(sample_model=args.model, planner_base_url=args.planner_base_url,
                         planner_model=args.planner_model, prompt_base_url="http://127.0.0.1:1/v1",
                         prompt_model="unused", score_table=args.score_table, output_dir=args.output_dir,
                         max_rounds=args.max_rounds, max_agent_attempts=args.max_agent_attempts,
                         temperature=args.temperature)
        self.prompt_agent = None  # prompts are sampled by the harness, not chosen by a model
        if not args.no_guided:
            self.planner = GuidedPlanner(
                system_prompt=sys_prompts["eval-agent-vbench-training-sys_v1"] + sys_prompts["eval-agent-format-sys"],
                use_history=True, temp=args.temperature, base_url=args.planner_base_url,
                model_name=args.planner_model)
        self.args = args
        self.exit_code = 0  # 3: stopped because videos could not be obtained
        self.seed = args.seed or hashlib.sha256(os.urandom(16)).hexdigest()[:12]
        self.tiers = load_tiers(args.score_table)
        self.samples = {}   # dim -> DimensionSample
        self.evidence = {}  # dim -> latest evidence
        self.run_name = args.model[len("run:"):] if args.model.startswith("run:") else None
        self.full_run = False
        if self.run_name:
            meta = json.load(open(os.path.join(run_results.RUNS, self.run_name, "run.json")))
            if meta.get("full_info"):
                raise SystemExit(f"batch run {self.run_name} uses its own prompt list ({meta['full_info']}); the agent "
                                 "works on VBench's prompt list only")
            self.full_run = meta.get("suite") == "t2v" and not meta.get("per_dim") and meta.get("samples") == SAMPLES

    # ---- which videos the model can provide
    def available(self, prompt):
        predictor = self.tools.gen.predictor
        if hasattr(predictor, "samples"):  # replay models: the official / batch-run samples that exist
            return predictor.samples(prompt)
        return range(SAMPLES)  # a generator: any of the 5 virtual samples full VBench would draw

    def fetch(self, prompt, sample, folder):
        path = os.path.join(folder, safe_name(prompt, sample))
        predictor = self.tools.gen.predictor
        if hasattr(predictor, "samples"):
            predictor.predict(prompt, path, sample=sample)
        else:
            predictor.predict(prompt, path)
        return path

    # ---- one tool call
    def evaluate_dimension(self, tool, folder):
        s = self.samples.get(tool)
        if s is None:
            s = self.samples[tool] = DimensionSample(tool, load_prompts(FULL_INFO, tool), self.available,
                                                     self.seed, self.args.alpha)
        bounds = self.tiers[tool]
        new, stop, failures = [], None, []
        while True:
            batch = s.next_batch(min(self.args.batch, self.args.max_videos - len(new)))
            if not batch:
                stop = "population_exhausted"
                break
            pairs, got = [], []
            for prompt, sample in batch:
                try:
                    path = self.fetch(prompt, sample, folder)
                except Exception as e:  # noqa: BLE001 -- e.g. Google Drive quota, a failed generation
                    # skipping is unbiased as long as the failure does not depend on the video's score
                    failures.append({"prompt": prompt, "sample": sample, "error": f"{type(e).__name__}: {e}"[:300]})
                    continue
                pair = {"prompt": prompt, "content_path": path}
                if s.aux.get(prompt) is not None:
                    pair["auxiliary_info"] = s.aux[prompt]
                pairs.append(pair)
                got.append((prompt, sample))
            if not pairs:
                stop = "videos_unavailable"
                break
            scored = self.tools.eval(tool, pairs)["score"][1]
            by_path = {os.path.realpath(r["video_path"]): r for r in scored}
            records = []
            for (prompt, sample), pair in zip(got, pairs):
                r = by_path.get(os.path.realpath(pair["content_path"]))
                if r is not None:  # e.g. color drops videos where no object is detected
                    records.append({"prompt": prompt, "sample": sample, "video_path": pair["content_path"],
                                    "video_results": r["video_results"]})
            s.add(records)
            new += records
            ev = evidence(s, bounds)
            if ev["decided"]:
                stop = "tier_decided"
                break
            if len(new) >= self.args.max_videos:
                stop = "call_budget"
                break
        ev = evidence(s, bounds, stop)
        if failures:
            ev["unavailable"] = len(failures)
            ev["unavailable_examples"] = failures[:3]
        return ev, new

    def full_dimension(self, tool, folder):
        res = run_results.full_results(self.run_name, tool)
        if res is None:
            return None, []
        tier = self.tiers[tool]
        from ea_harness.sampling import tier_of
        t = tier_of(tier, res["score"])
        ev = {"dimension": tool, "estimate": res["score"], "ci": [res["score"], res["score"]], "tiers": [t],
              "decided": True, "n": res["n"], "population": res["n"], "drawn": res["n"], "stop": "full_results",
              "exact": True, "mode": "full_results", "result_file": res["result_file"]}
        shown = res["prompts"][:5] + [p for p in res["prompts"][-5:] if p not in res["prompts"][:5]]
        records = []
        for prompt, mean, vids in shown:
            sample, score, src = min(vids, key=lambda v: v[1]) if mean <= res["score"] else max(vids, key=lambda v: v[1])
            dst = os.path.join(folder, safe_name(prompt, sample))
            if os.path.exists(src):
                shutil.copyfile(src, dst)  # only these few, for previews in the web UI
            records.append({"prompt": prompt, "sample": sample, "video_path": dst, "video_results": score,
                            "prompt_mean": mean})
        return ev, records

    def observation(self, tool, ev, records):
        display, reference = self._format_reference_table(self._scores, tool)
        if ev["estimate"] is None:
            why = (ev.get("unavailable_examples") or [{}])[0].get("error", "unknown error")
            return (f"<information>Scoring Reference Table of '{display}': {reference}\n\nResults:\n"
                    f"- No video of this dimension could be obtained, so it was not scored ({why}).\n"
                    f"- Do not draw conclusions about this dimension.\n</information>")
        if ev["mode"] == "full_results":
            listed = [{"prompt": r["prompt"], "video_results": r["prompt_mean"]} for r in records]
        else:
            # every video of this dimension so far, averaged per prompt, as in upstream's per-prompt lines
            per = {}
            for r in self.samples[tool].videos:
                per.setdefault(r["prompt"], []).append(float(r["video_results"]))
            listed = [{"prompt": p, "video_results": sum(v) / len(v)} for p, v in per.items()]
        block = self._format_eval_results(display, {"score": [ev["estimate"], listed]}, reference)
        extra = "\n".join(describe(ev, self.args.alpha))
        return block.replace("</information>", extra + "\n</information>")

    def run(self, query):
        video_folder, result_file = self._prepare_output(query)
        import pandas as pd
        self._scores = pd.read_csv(self.score_table, sep="\t")
        meta = {"runner": VERSION, "seed": self.seed, "alpha": self.args.alpha, "batch": self.args.batch,
                "max_videos_per_call": self.args.max_videos, "model": self.sample_model,
                "full_run_results": self.full_run}
        transcript = [{"user_query": query, "harness": meta}]
        planner_input, started, rounds = query, time.time(), 0
        while True:
            plan, responses = self._request_plan(planner_input)
            plan["raw_response"] = responses[-1]
            if len(responses) > 1:
                plan["planner_responses"] = responses
            plan["round"] = rounds + 1
            meta["guided_decoding"] = getattr(self.planner, "guided", None) or False
            if "summary" in plan or rounds >= self.max_rounds:
                if "summary" not in plan:
                    plan["not_executed"] = "max_rounds_reached"
                plan["elapsed_seconds"] = time.time() - started
                plan["evidence"] = list(self.evidence.values())
                transcript.append(plan)
                if "summary" not in plan:
                    transcript.append({"stopped": "max_rounds_reached", "max_rounds": self.max_rounds,
                                       "elapsed_seconds": plan["elapsed_seconds"]})
                save_json(transcript, result_file)
                print(plan.get("summary") or f"Stopped after {self.max_rounds} tool rounds without a <summary> response.")
                print(f"{'Results' if 'summary' in plan else 'Partial results'} saved to {result_file}")
                return transcript
            tool = plan["tool"]
            ev, records = (self.full_dimension(tool, str(video_folder)) if self.full_run else (None, []))
            if ev is None:
                ev, records = self.evaluate_dimension(tool, str(video_folder))
            self.evidence[tool] = ev
            plan["harness"] = ev
            # upstream's shape, so the web UI and older readers keep working: [estimate, this round's videos]
            plan["eval_results"] = {"score": [ev["estimate"], records]}
            plan["selected_prompts"] = [{"prompt": r["prompt"], "sample": r["sample"]} for r in records]
            plan["observation"] = self.observation(tool, ev, records)
            transcript.append(plan)
            if ev["estimate"] is None:
                # an infrastructure failure (e.g. Google Drive quota), not a property of the model: stop here rather
                # than let the planner read "no data" as "the model failed" (it did, in testing)
                why = (ev.get("unavailable_examples") or [{}])[0].get("error", "no videos")
                transcript.append({"stopped": "videos_unavailable", "dimension": tool, "error": why,
                                   "elapsed_seconds": time.time() - started, "evidence": list(self.evidence.values())})
                save_json(transcript, result_file)
                print(f"Stopped: no video of {tool} could be obtained ({why}).")
                print(f"Partial results saved to {result_file}")
                self.exit_code = 3
                return transcript
            save_json(transcript, result_file)
            planner_input = plan["observation"]
            rounds += 1


def main():
    args = parse_args()
    args.output_dir = args.output_dir.resolve()
    args.score_table = args.score_table.resolve()
    os.chdir(SCRIPT_DIR)  # the model and metric adapters resolve their assets relative to eval_agent/
    agent = HarnessAgent(args)
    agent.run(args.user_query)
    return agent.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
