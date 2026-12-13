"""Batch evaluation: generate the VBench prompt suite through a model's video API, then score every video on
every dimension with VBench and write a report.

  t2v-batch models                                   model configs in /etc/t2v_eval/models/
  t2v-batch estimate --model M --suite t2v|i2v       videos, cost and time before spending anything
  t2v-batch generate --model M --suite t2v [--yes]   resumable; rerun the same command to continue
  t2v-batch evaluate --run RUN                       all dimensions, one per free GPU (resumable)
  t2v-batch report   --run RUN
  t2v-batch compare  --run A --vs B [--json]         B - A per dimension with 95% intervals (same prompts)
  t2v-batch pairwise --run A --vs B [--yes]          core sets: side-by-side judge, per dimension, with evidence
  t2v-batch pairwise-report --run A --vs B           its report (win rates, evidence chain, cited frames)
  t2v-batch run      --model M --suite t2v [--yes]   generate + evaluate + report
  t2v-batch status   --run RUN | list | stop --run RUN

Options for a run: --prompts (prompt list: vbench, composite_v1, core_t2v_v2 / core_i2v_v2 (v1: without the one-shot
sentence) or a .json path; see
datasets/), --samples (default 5 as VBench, 4 for the core sets), --per-dim K (only the first K prompts of each
dimension, for a quick check), --ratio (I2V input images, default 16-9), --run (name; default model-suite-time),
--judge (core sets only: judge config in /etc/t2v_eval/judges/, default deepseek-flash). Videos are generated round
by round (every prompt's 1st video, then every 2nd, ...); generate --rounds K stops after the first K rounds.

The core sets (core_t2v_v2, core_i2v_v2, and v1: 20 prompts each) are not scored by VBench: `evaluate` measures the camera
movement with a tool and asks a judge model one call per dimension about each prompt's checklist (judge.py), and
`report` / `compare` give the judge scores per dimension (judge_report.py). `pairwise` compares two runs of the same
core set side by side (pairwise.py): the judge sees both videos of a prompt at once, per dimension, in both positions,
and must cite the frames behind every verdict; `pairwise-report` gives win rates and the evidence chain.

Paid videos are kept (generate.py): a video the API finished is recorded with its job id before it is downloaded, a
failed download is retried on the next run without paying again, and nothing with a job id is submitted twice
unless --retry-failed (jobs the API failed) or --resubmit-lost (generated videos the API no longer hands out) says
so. A judge run that stops (kill, crash, no balance) resumes with only the calls it is missing (judge.py).

Exit codes of generate / run: 0 all videos done (or failed for good), 1 some not finished (rerun to continue),
2 needs --yes, 3 stopped on a key / balance / permission error or on downloads that keep failing, 4 stopped by
request (STOP file or Ctrl-C), 5 another generate is already running on the same run.
"""
import argparse
import json
import os
import re
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import suites  # noqa: E402

RUNS = os.environ.get("T2V_RUNS_DIR", "/opt/t2v_runs")
MODELS_DIR = os.environ.get("T2V_MODELS_DIR", "/etc/t2v_eval/models")
SECRETS = os.environ.get("T2V_SECRETS", "/etc/t2v_eval/secrets.env")
CONFIRM_OVER = 200
CONFIRM_COST = 200  # also ask for --yes when the new videos cost more than this (price_per_video's currency)
PAIRWISE_CONFIRM_CALLS = 200  # pairwise: ask for --yes above this many judge calls


def positive_int(v):
    n = int(v)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def needs_yes(n_new, cfg):
    price = cfg.get("price_per_video")
    return n_new > CONFIRM_OVER or bool(price) and n_new * price > CONFIRM_COST


def yes_hint(n_new, cfg):
    price = cfg.get("price_per_video")
    cost = f", about {n_new * price:.0f} to pay" if price else ""
    return f"{n_new} new videos{cost} (more than {CONFIRM_OVER} videos or {CONFIRM_COST} to pay): add --yes to start"


# ---- config
def load_model(name_or_path):
    path = name_or_path if name_or_path.endswith(".json") else os.path.join(MODELS_DIR, name_or_path + ".json")
    if not os.path.exists(path):
        sys.exit(f"no model config {path} (see {HERE}/models.example/)")
    cfg = json.load(open(path, encoding="utf-8"))
    cfg.setdefault("name", os.path.basename(path)[:-5])
    return cfg


def api_key(cfg):
    var = cfg.get("api_key_env")
    if not var:
        return None
    if os.environ.get(var):
        return os.environ[var]
    if os.path.exists(SECRETS):
        for line in open(SECRETS, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and k.strip().removeprefix("export ").strip() == var:
                return v.strip().strip("'\"")
    sys.exit(f"API key {var} is not set (environment or {SECRETS})")


def public_cfg(cfg):
    return {k: v for k, v in cfg.items() if "key" not in k.lower() or k == "api_key_env"}


# ---- runs
def run_dir(run):
    return run if os.path.isabs(run) else os.path.join(RUNS, run)


def default_run(args):
    return f"{args.model}-{args.suite}-{time.strftime('%Y%m%d-%H%M%S')}"


def open_run(args, create, write=True):
    """Load run.json, or create it from the command-line options. A run's options can't change later."""
    rid = args.run or default_run(args)
    d = run_dir(rid)
    want = {"suite": args.suite, "samples": args.samples, "per_dim": args.per_dim,
            "ratio": args.ratio if args.suite == "i2v" else None, "full_info": args.full_info}
    meta_path = os.path.join(d, "run.json")
    if os.path.exists(meta_path):
        meta = json.load(open(meta_path))
        diff = {k: (meta.get(k), v) for k, v in want.items() if v is not None and meta.get(k) != v}
        if args.model and meta["model"] != args.model:
            diff["model"] = (meta["model"], args.model)
        if diff:
            sys.exit(f"run {rid} was created with other options: " +
                     ", ".join(f"{k}: {a!r} (now {b!r})" for k, (a, b) in diff.items()))
        return d, meta
    if not create:
        sys.exit(f"no run {d}")
    cfg = load_model(args.model)
    reasons = []
    judged = suites.is_judged(args.full_info)
    if judged:
        reasons.append(f"核心题库 {suites.prompt_set_name(args.full_info)}，由 judge 模型按检查表打分，"
                       f"只能和同一题库、同一 judge 的其他运行比较")
    elif args.samples != suites.SAMPLES_STANDARD:
        reasons.append(f"每条提示词只有 {args.samples} 个视频（VBench 是 {suites.SAMPLES_STANDARD} 个）")
    if args.per_dim:
        reasons.append(f"只用了每个维度的前 {args.per_dim} 条提示词")
    if args.full_info and not judged:
        reasons.append(f"用的是自定义题库 {suites.prompt_set_name(args.full_info)}，分数和等级都不能和 VBench 排行榜比较，"
                       f"只能和同一题库的其他运行比较")
    meta = {"run": os.path.basename(d), "model": args.model, "model_config": public_cfg(cfg), **want,
            "prompts": suites.prompt_set_name(args.full_info) if args.suite == "t2v" or args.full_info else None,
            "scorer": "judge" if judged else "vbench", "judge": (getattr(args, "judge", None) or None) if judged else None,
            "created": time.strftime("%Y-%m-%d %H:%M:%S"), "standard": not reasons, "nonstandard_reasons": reasons}
    if write:
        os.makedirs(os.path.join(d, "logs"), exist_ok=True)
        json.dump(meta, open(meta_path, "w"), indent=1, ensure_ascii=False)
    return d, meta


def run_tasks(meta):
    return suites.tasks(meta["suite"], meta["samples"], meta["per_dim"], meta.get("ratio") or "16-9",
                        meta.get("full_info"))


def logger(path):
    f = open(path, "a", encoding="utf-8")

    def log(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        f.write(line + "\n")
        f.flush()
    return log


# ---- commands
def cmd_models(args):
    if not os.path.isdir(MODELS_DIR):
        return print(f"no model configs yet: put them in {MODELS_DIR}/<name>.json (examples in {HERE}/models.example/)")
    for f in sorted(os.listdir(MODELS_DIR)):
        if f.endswith(".json"):
            c = json.load(open(os.path.join(MODELS_DIR, f)))
            print(f"{f[:-5]:24s} {c.get('adapter', 'openai'):8s} {c.get('base_url', '')}  model={c.get('model')}")


def describe_plan(meta, gen_plan, cfg):
    left = gen_plan["in_flight"] + gen_plan["to_submit"]
    price = cfg.get("price_per_video")
    per_video = cfg.get("avg_seconds_per_video", 120)
    conc = cfg.get("concurrency", 2)
    hours = gen_plan["to_submit"] * per_video / conc / 3600
    lines = [f"run        {meta['run']}  ({meta['suite']}, {meta['samples']} per prompt"
             + (f", first {meta['per_dim']} prompts per dimension" if meta["per_dim"] else "") + ")",
             f"videos     {gen_plan['total']} in total: {gen_plan['done']} done, {gen_plan['failed']} failed earlier, "
             f"{gen_plan['in_flight']} in flight, {gen_plan['to_submit']} to submit"
             + (f" ({gen_plan['to_download']} of those in flight are generated and only need downloading, no new cost)"
                if gen_plan.get("to_download") else ""),
             f"cost       " + (f"about {gen_plan['to_submit'] * price:,.2f} for the {gen_plan['to_submit']} new videos "
                              f"(price_per_video {price})" if price is not None else "unknown (set price_per_video in the model config)"),
             f"time       about {hours:.1f} h at concurrency {conc} and {per_video}s per video (avg_seconds_per_video)"]
    if meta.get("scorer") == "judge":
        import judge
        try:
            jc = judge.load_judge(meta.get("judge"))
            per = jc.get("est_cost_per_video")
            lines.append(f"judge      {jc['name']} ({jc['model']}), " + (
                f"about {gen_plan['total'] * per:,.2f} for {gen_plan['total']} videos (est_cost_per_video {per})"
                if per is not None else "cost unknown (set est_cost_per_video in the judge config)"))
        except SystemExit as e:
            lines.append(f"judge      {e}")
    if not meta["standard"]:
        lines.append("note       not a standard VBench run: " + "; ".join(meta["nonstandard_reasons"]))
    return "\n".join(lines), left


def make_generator(d, meta, retry_failed=False, log=print, resubmit_lost=False, rounds=None):
    """Videos go round by round: every prompt's 1st video, then every prompt's 2nd, ... so a run stopped early
    still covers every prompt. rounds=K generates only the first K rounds this time."""
    from adapters import make
    from generate import Generator
    cfg = load_model(meta["model"])
    tasks = sorted((t for t in run_tasks(meta) if not rounds or t["sample"] < rounds), key=lambda t: t["sample"])
    return Generator(d, make(cfg, api_key(cfg)), tasks, cfg, meta["run"], retry_failed, log, resubmit_lost), cfg


def cmd_estimate(args):
    import shutil
    import tempfile
    d, meta = open_run(args, create=True, write=False)
    scratch = None
    if not os.path.exists(os.path.join(d, "run.json")):  # estimating a new run leaves nothing behind
        scratch = d = tempfile.mkdtemp(prefix="t2v_estimate_")
    try:
        gen, cfg = make_generator(d, meta, rounds=args.rounds)
        gen.reconcile()
        plan = gen.plan()
        text = describe_plan(meta, plan, cfg)[0]
        if args.json:
            price, per_video, conc = cfg.get("price_per_video"), cfg.get("avg_seconds_per_video", 120), cfg.get("concurrency", 2)
            print(json.dumps({"run": meta["run"], "plan": plan, "text": text, "needs_yes": needs_yes(plan["to_submit"], cfg),
                              "cost": round(plan["to_submit"] * price, 2) if price is not None else None,
                              "hours": round(plan["to_submit"] * per_video / conc / 3600, 2),
                              "standard": meta["standard"], "nonstandard_reasons": meta["nonstandard_reasons"]},
                             ensure_ascii=False))
        else:
            print(text)
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def cmd_generate(args):
    d, meta = open_run(args, create=True, write=False)
    if not os.path.exists(os.path.join(d, "run.json")):
        n = sum(1 for t in run_tasks(meta) if not args.rounds or t["sample"] < args.rounds)
        cfg = load_model(meta["model"])
        if needs_yes(n, cfg) and not args.yes:  # refuse before creating the run, so nothing is left behind
            print(f"new run {meta['run']}: {n} videos to generate (see `t2v-batch estimate`)", flush=True)
            print(f"\n{yes_hint(n, cfg)}", file=sys.stderr)
            return 2
        d, meta = open_run(args, create=True)
    import fcntl
    lock = open(os.path.join(d, ".generate.lock"), "w")  # held until this function returns
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(f"another generate is already running on {meta['run']}: two at once could pay twice for a video",
              file=sys.stderr)
        return 5
    log = logger(os.path.join(d, "logs", "generate.log"))
    gen, cfg = make_generator(d, meta, args.retry_failed, log, args.resubmit_lost, args.rounds)
    gen.reconcile()
    text, _ = describe_plan(meta, gen.plan(), cfg)
    print(text, flush=True)
    if needs_yes(gen.plan()["to_submit"], cfg) and not args.yes:
        print(f"\n{yes_hint(gen.plan()['to_submit'], cfg)}", file=sys.stderr)
        return 2
    stop_file = os.path.join(d, "STOP")
    if os.path.exists(stop_file):
        os.remove(stop_file)
    old_handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in old_handlers:
        signal.signal(sig, lambda *_: (log("stopping: workers finish their current step"), gen.stop.set()))
    log(f"generating with {cfg.get('concurrency', 2)} workers")
    try:
        s = gen.run()
    finally:  # `run` goes on to evaluate: Ctrl-C and SIGTERM must reach the judge again
        for sig, h in old_handlers.items():
            signal.signal(sig, h)
    if s["fatal"]:
        log(f"STOPPED: {s['fatal']}")
        return 3
    if s["stopping"]:  # STOP file or Ctrl-C: in-flight jobs are recorded and resumed next time
        log(f"stopped by request: {s['done']}/{s['total']} videos done, {s['in_flight']} in flight, "
            f"{s['to_submit']} not submitted")
        return 4
    log(f"finished: {s['done']}/{s['total']} videos, {s['failed']} failed, "
        f"{s['in_flight'] + s['to_submit']} not finished")
    return 0 if s["done"] + s["failed"] == s["total"] else 1


def cmd_status(args):
    d = run_dir(args.run)
    meta = json.load(open(os.path.join(d, "run.json")))
    print(json.dumps({"run": meta["run"], "model": meta["model"], "suite": meta["suite"], "standard": meta["standard"]},
                     ensure_ascii=False))
    for name in ("generate_status.json", "evaluate_status.json"):
        p = os.path.join(d, name)
        if os.path.exists(p):
            print(name, json.dumps(json.load(open(p)), ensure_ascii=False))
    if os.path.exists(os.path.join(d, "report.md")):
        print(f"report: {os.path.join(d, 'report.md')}")


def cmd_list(args):
    if not os.path.isdir(RUNS):
        return print("no runs yet")
    for rid in sorted(os.listdir(RUNS)):
        p = os.path.join(RUNS, rid, "run.json")
        if os.path.exists(p):
            m = json.load(open(p))
            g = os.path.join(RUNS, rid, "generate_status.json")
            g = json.load(open(g)) if os.path.exists(g) else {}
            rep = "report" if os.path.exists(os.path.join(RUNS, rid, "report.json")) else ""
            print(f"{rid:48s} {m['suite']} {g.get('done', 0)}/{g.get('total', '?')} {'standard' if m['standard'] else 'quick'} {rep}")


def cmd_stop(args):
    d = run_dir(args.run)
    open(os.path.join(d, "STOP"), "w").close()
    print(f"asked {args.run} to stop; in-flight jobs stay recorded and are resumed by the next generate")


def judged_run(d):
    return json.load(open(os.path.join(d, "run.json"))).get("scorer") == "judge"


def _load_json(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def cmd_evaluate(args):
    d = run_dir(args.run)
    if args.cmd == "evaluate" and os.path.exists(os.path.join(d, "STOP")):
        os.remove(os.path.join(d, "STOP"))  # left by an earlier stop; `run` clears it when it starts generating
    if judged_run(d):
        import judge
        return judge.evaluate(d, getattr(args, "judge", None), args.gpus, logger(os.path.join(d, "logs", "judge.log")))
    import bench_eval
    return bench_eval.evaluate(d, args.gpus, args.dims)


def cmd_report(args):
    d = run_dir(args.run)
    if judged_run(d):
        import judge_report
        return print(judge_report.write(d))
    import report
    print(report.write(d))


def cmd_compare(args):
    a, b = run_dir(args.run), run_dir(args.vs)
    if judged_run(a) != judged_run(b):
        sys.exit("one run is scored by VBench and the other by the judge: they cannot be compared")
    if judged_run(a):
        import judge_report as report
    else:
        import report
    c = report.compare(a, b)
    print(json.dumps(c, ensure_ascii=False, indent=1) if args.json else report.compare_markdown(c))


def cmd_pairwise(args):
    import judge
    import pairwise
    a, b = run_dir(args.run), run_dir(args.vs)
    if not (judged_run(a) and judged_run(b)):
        sys.exit("pairwise compares runs of the core prompt sets (judge-scored runs) only")
    samples = [int(x) for x in args.pair_samples.split(",")] if args.pair_samples else None
    prompts = set(args.only.split(",")) if args.only else None
    dims = args.dims.split(",") if args.dims else None
    cfg = judge.load_judge(args.judge)
    try:
        calib = pairwise.load_calib(args.calib, json.load(open(os.path.join(a, "run.json")))["suite"]) if args.calib else None
        est = pairwise.estimate(a, b, cfg, samples, prompts, dims, calib)
    except (ValueError, OSError) as e:
        sys.exit(str(e))
    print(f"pairwise: {est['pairs']} pairs x {len(est['dims'])} dimensions x 2 orderings = up to {est['calls']} judge "
          f"calls ({cfg['name']}, {cfg['model']})")
    if calib:
        c = est["calib"]
        print(f"calibration {calib['name']} ({calib['sha']}): rules on {', '.join(c['rules']) or 'no dimension'}; "
              f"{c['items']} extra checks on {c['prompts']} prompts")
    if args.estimate:
        return 0
    if est["calls"] > PAIRWISE_CONFIRM_CALLS and not args.yes:
        print(f"more than {PAIRWISE_CONFIRM_CALLS} judge calls: add --yes to start", file=sys.stderr)
        return 2
    out = pairwise.out_dir(a, b, calib and calib["name"])
    os.makedirs(out, exist_ok=True)
    print(f"to stop: touch {os.path.join(out, 'STOP')} (the pairs being judged finish first)")
    rc = pairwise.evaluate(a, b, args.judge, samples, prompts, dims, logger(os.path.join(out, "pairwise.log")), out,
                           calib)
    if rc in (0, 1):
        import pairwise_report
        pairwise_report.write(out)
        print(f"report: {os.path.join(out, 'report.md')}")
    return rc


def cmd_pairwise_report(args):
    import pairwise
    import pairwise_report
    if args.calib_name and not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,39}", args.calib_name):
        sys.exit("--calib-name: 1-40 letters, digits, '_', '-', '.' (not starting with '.')")
    out = pairwise.out_dir(run_dir(args.run), run_dir(args.vs), args.calib_name)
    pairwise_report.write(out)
    print(os.path.join(out, "report.md"))


def cmd_run(args):
    args.run = args.run or default_run(args)
    meta = _load_json(os.path.join(run_dir(args.run), "run.json"))
    if (meta.get("scorer") == "judge") if meta else suites.is_judged(getattr(args, "full_info", None)):
        import judge  # check the judge's config and key now, before any video is paid for
        judge.judge_key(judge.load_judge(args.judge or (meta or {}).get("judge")))
    rc = cmd_generate(args)
    if rc not in (0, 1):  # 2: needs --yes, 3: stopped on a key/billing error, 4: stopped by request, 5: already running
        return rc
    rc = cmd_evaluate(args)
    cmd_report(args)
    return rc


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def run_opts(p, need_model=True):
        p.add_argument("--model", required=need_model, help="name in /etc/t2v_eval/models/ or a .json path")
        p.add_argument("--suite", choices=["t2v", "i2v"], required=need_model)
        p.add_argument("--samples", type=int, default=None,
                       help=f"videos per prompt (default {suites.SAMPLES_STANDARD}, {suites.SAMPLES_JUDGED} for core sets)")
        p.add_argument("--per-dim", type=int, default=None, help="only the first K prompts of each dimension")
        p.add_argument("--ratio", choices=suites.I2V_RATIOS, default="16-9", help="I2V input image crop")
        p.add_argument("--prompts", default=None,
                       help=f"prompt list: vbench (default), {', '.join(suites.PROMPT_SETS)}, or a .json path")
        p.add_argument("--judge", default=None, help="core sets: judge config name or .json path (default deepseek-flash)")
        p.add_argument("--full-info", default=None, help=argparse.SUPPRESS)  # same as --prompts <path> (tests)
        p.add_argument("--run", default=None, help="run name or directory")
        p.add_argument("--rounds", type=positive_int, default=None,
                       help="generate only the first K videos of each prompt this time (videos go round by round)")

    sub.add_parser("models")
    p = sub.add_parser("estimate")
    run_opts(p)
    p.add_argument("--json", action="store_true", help="machine-readable output (used by the web UI)")
    for name in ("generate", "run"):
        p = sub.add_parser(name)
        run_opts(p)
        p.add_argument("--yes", action="store_true",
                       help=f"needed when more than {CONFIRM_OVER} new videos or more than {CONFIRM_COST} to pay")
        p.add_argument("--retry-failed", action="store_true", help="resubmit tasks that failed before")
        p.add_argument("--resubmit-lost", action="store_true",
                       help="generate again (and pay again for) videos that were generated but can't be downloaded "
                            "(run once without it first: that retries the downloads)")
        p.add_argument("--gpus", default=None, help="for run: GPUs to evaluate on, e.g. 0,1,2,3 (default: idle ones)")
        p.add_argument("--dims", default=None, help=argparse.SUPPRESS)
    p = sub.add_parser("evaluate")
    p.add_argument("--run", required=True)
    p.add_argument("--judge", default=None, help="core sets: judge config name or .json path (default: the run's)")
    p.add_argument("--gpus", default=None, help="e.g. 0,1,2,3 (default: the GPUs that are idle)")
    p.add_argument("--dims", default=None, help="comma-separated subset of dimensions")
    for name in ("report", "status", "stop"):
        sub.add_parser(name).add_argument("--run", required=True)
    p = sub.add_parser("compare")
    p.add_argument("--run", required=True, help="run A")
    p.add_argument("--vs", required=True, help="run B; differences are B - A")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("pairwise")
    p.add_argument("--run", required=True, help="run A")
    p.add_argument("--vs", required=True, help="run B (win rates are B's)")
    p.add_argument("--judge", default=None, help="judge config name or .json path (default deepseek-flash)")
    p.add_argument("--samples", dest="pair_samples", default=None,
                   help="sample indices to pair, e.g. 0,1 (default: all both runs have)")
    p.add_argument("--only", default=None, help="prompt ids, e.g. t01,t07 (default: all)")
    p.add_argument("--dims", default=None, help="comma-separated subset of dimensions")
    p.add_argument("--estimate", action="store_true", help="print the number of calls and stop")
    p.add_argument("--yes", action="store_true", help=f"needed above {PAIRWISE_CONFIRM_CALLS} judge calls")
    p.add_argument("--calib", default=None, help="calibration file from human ratings (JSON: one-line rules per "
                                                  "dimension, extra checks per prompt phrased so that yes = pass; see "
                                                  "pairwise.load_calib); results go to <out>__calib-<name>")
    p = sub.add_parser("pairwise-report")
    p.add_argument("--run", required=True)
    p.add_argument("--vs", required=True)
    p.add_argument("--calib-name", default=None, help="report of the calibrated comparison of that name")
    sub.add_parser("list")
    args = ap.parse_args()
    if getattr(args, "prompts", None):
        try:
            args.full_info = suites.resolve_prompts(args.prompts)
        except ValueError as e:
            sys.exit(str(e))
        if args.full_info and suites.suite_of_prompts(args.full_info) != args.suite:
            sys.exit(f"prompt list {args.prompts} is for {suites.suite_of_prompts(args.full_info)} runs, not {args.suite}")
    if getattr(args, "full_info", None) and suites.is_judged(args.full_info) and args.suite == "i2v" \
            and args.ratio != suites.CORE_I2V_RATIO:
        sys.exit(f"the core I2V checklists were written for the {suites.CORE_I2V_RATIO} input images: use --ratio "
                 f"{suites.CORE_I2V_RATIO}")
    existing = os.path.join(run_dir(args.run), "run.json") if getattr(args, "run", None) else None
    if hasattr(args, "samples") and args.samples is None and existing and os.path.exists(existing):
        args.samples = json.load(open(existing)).get("samples")  # resuming: the run's own count, not a default
    if hasattr(args, "samples") and args.samples is None:
        args.samples = suites.SAMPLES_JUDGED if suites.is_judged(getattr(args, "full_info", None)) \
            else suites.SAMPLES_STANDARD
    sys.exit(globals()[f"cmd_{args.cmd.replace('-', '_')}"](args) or 0)


if __name__ == "__main__":
    main()
