"""Batch-evaluation endpoints of the web UI: a thin layer over the t2v-batch command (/opt/t2v_batch).

Every option is validated and passed as an argument, never through a shell. Starting a run that would submit
more than t2v-batch's confirmation threshold needs `confirm: true` from the page; t2v-batch itself refuses
such runs without --yes, so the UI can't start one by accident either.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time

BATCH = os.environ.get("T2V_BATCH_DIR", "/opt/t2v_batch")
CMD = [f"{BATCH}/t2v-batch.sh"]
RUNS = os.environ.get("T2V_RUNS_DIR", "/opt/t2v_runs")
MODELS_DIR = os.environ.get("T2V_MODELS_DIR", "/etc/t2v_eval/models")
LOG_DIR = "/var/log/open-ea/webui_batch"
SAFE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")  # no "." / ".." (os.path.join(RUNS, "..") is /opt)
RATIOS = ["1-1", "8-5", "7-4", "16-9", "3-2"]
# t2v-batch --prompts -> the suite it is for (None: both); the files are in batch/datasets/
PROMPT_SETS = {"vbench": None, "composite_v1": "t2v", "composite_v1_atomic": "t2v", "core_t2v_v1": "t2v",
               "core_i2v_v1": "i2v", "core_t2v_v2": "t2v", "core_i2v_v2": "i2v"}
CORE_SETS = {"core_t2v_v1", "core_i2v_v1", "core_t2v_v2", "core_i2v_v2"}  # scored by the judge model (batch/judge.py), up to 8 videos per prompt
JUDGES_DIR = os.environ.get("T2V_JUDGES_DIR", "/etc/t2v_eval/judges")
PROCS = {}  # run name -> Popen started by this UI
LOCK = threading.Lock()


def available():
    return os.path.exists(CMD[0])


def models():
    out = []
    if not os.path.isdir(MODELS_DIR):
        return out
    for f in sorted(os.listdir(MODELS_DIR)):
        if not f.endswith(".json") or not SAFE.match(f[:-5]):
            continue
        try:
            c = json.load(open(os.path.join(MODELS_DIR, f), encoding="utf-8"))
        except ValueError:
            continue
        out.append({"name": f[:-5], "model": c.get("model"), "base_url": c.get("base_url"),
                    "concurrency": c.get("concurrency", 2), "price_per_video": c.get("price_per_video")})
    return out


def judges():
    """Judge configs in JUDGES_DIR with whether their API key is set (never the key itself)."""
    import model_config
    out = []
    if not os.path.isdir(JUDGES_DIR):
        return out
    for f in sorted(os.listdir(JUDGES_DIR)):
        if not f.endswith(".json") or not SAFE.match(f[:-5]):
            continue
        try:
            c = json.load(open(os.path.join(JUDGES_DIR, f), encoding="utf-8"))
        except ValueError:
            continue
        var = c.get("api_key_env")
        out.append({"name": f[:-5], "model": c.get("model"), "base_url": c.get("base_url"), "api_key_env": var,
                    "key_set": bool(var) and model_config._key_set(var), "reasoning_effort": c.get("reasoning_effort"),
                    "frames": c.get("frames"), "est_cost_per_video": c.get("est_cost_per_video")})
    return out


def set_judge_key(body):
    """Save the API key of a judge config into the secrets file (the key is never sent back)."""
    import model_config
    name, key = str(body.get("name") or ""), str(body.get("key") or "").strip()
    path = os.path.join(JUDGES_DIR, name + ".json")
    if not SAFE.match(name) or not os.path.exists(path):
        return 404, {"error": f"没有这个 judge 配置：{name}"}
    var = json.load(open(path, encoding="utf-8")).get("api_key_env")
    if not var or not model_config.ENV_NAME.match(var):
        return 400, {"error": "这个 judge 配置没有 api_key_env"}
    if not key or len(key) > 500 or any(c.isspace() for c in key):
        return 400, {"error": "key 不能为空，也不能有空格"}
    model_config._write_secret(var, key)
    return 200, {"ok": True}


def options(body):
    """Validated command-line options for a run, or raise ValueError with a message for the page."""
    model = str(body.get("model") or "")
    if not SAFE.match(model) or not os.path.exists(os.path.join(MODELS_DIR, model + ".json")):
        raise ValueError(f"没有这个模型配置：{model}（放在 {MODELS_DIR}/）")
    suite = body.get("suite")
    if suite not in ("t2v", "i2v"):
        raise ValueError("类型只能是 t2v 或 i2v")
    try:
        samples = int(body.get("samples") or (4 if body.get("prompts") in CORE_SETS else 5))
        per_dim = int(body["per_dim"]) if body.get("per_dim") not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        raise ValueError("每条视频数、每个维度条数要是整数")
    prompts = body.get("prompts") or "vbench"
    if prompts not in PROMPT_SETS:
        raise ValueError(f"题库只能是 {' / '.join(PROMPT_SETS)}")
    top = 8 if prompts in CORE_SETS else 5
    if not 1 <= samples <= top:
        raise ValueError(f"每条提示词的视频数要在 1 到 {top} 之间")
    if per_dim is not None and not 1 <= per_dim <= 500:
        raise ValueError("每个维度的条数要在 1 到 500 之间")
    run = str(body.get("run") or "").strip() or f"{model}-{suite}-{time.strftime('%Y%m%d-%H%M%S')}"
    if not SAFE.match(run):
        raise ValueError("运行名只能用字母、数字和 . _ -")
    args = ["--model", model, "--suite", suite, "--samples", str(samples), "--run", run]
    if PROMPT_SETS[prompts] not in (None, suite):
        raise ValueError(f"题库 {prompts} 只用于{'文生视频' if PROMPT_SETS[prompts] == 't2v' else '图生视频'}")
    if prompts != "vbench":
        args += ["--prompts", prompts]
    if prompts in CORE_SETS:
        judge = str(body.get("judge") or "")
        if not judge:  # e.g. resuming a run: the judge it was created (or scored) with
            judge = _run_judge(run) or "deepseek-flash"
        if not SAFE.match(judge) or not os.path.exists(os.path.join(JUDGES_DIR, judge + ".json")):
            raise ValueError(f"没有这个 judge 配置：{judge}（放在 {JUDGES_DIR}/）")
        args += ["--judge", judge]
    if per_dim:
        args += ["--per-dim", str(per_dim)]
    if suite == "i2v":
        ratio = body.get("ratio") or "16-9"
        if ratio not in RATIOS:
            raise ValueError(f"图片比例只能是 {' '.join(RATIOS)}")
        if prompts in ("core_i2v_v1", "core_i2v_v2") and ratio != "16-9":
            raise ValueError(f"核心题库 {prompts} 的检查项是按 16-9 的输入图写的，只能用 16-9")
        args += ["--ratio", ratio]
    return run, args


def _run_judge(run):
    """The judge a run was created with (run.json), else the one it was scored with (judge_status.json)."""
    if not SAFE.match(run):
        return None
    meta = _load(os.path.join(RUNS, run, "run.json")) or {}
    js = _load(os.path.join(RUNS, run, "judge_status.json")) or {}
    return meta.get("judge") or js.get("judge")


def _judge_key_missing(args):
    """The key variable of the run's judge when it is not set (videos would be paid for and then not scored)."""
    if "--judge" not in args:
        return None
    import model_config
    name = args[args.index("--judge") + 1]
    cfg = _load(os.path.join(JUDGES_DIR, name + ".json")) or {}
    var = cfg.get("api_key_env")
    return var if var and not model_config._key_set(var) else None


def estimate(body):
    try:
        run, args = options(body)
    except ValueError as e:
        return 400, {"error": str(e)}
    r = subprocess.run(CMD + ["estimate", *args, "--json"], capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        return 400, {"error": (r.stderr or r.stdout).strip()[-800:]}
    return 200, json.loads(r.stdout.strip().splitlines()[-1])


def active(run):
    with LOCK:
        p = PROCS.get(run)
        if p is not None and p.poll() is None:
            return True
    out = subprocess.run(["pgrep", "-f", rf"t2v_batch\.py \w+ .*--run {re.escape(run)}( |$)"],
                         capture_output=True, text=True).stdout
    return bool(out.strip())


def start(body):
    try:
        run, args = options(body)
    except ValueError as e:
        return 400, {"error": str(e)}
    if active(run):
        return 409, {"error": f"{run} 已经在运行"}
    var = _judge_key_missing(args)
    if var:
        return 400, {"error": f"judge 的 key {var} 还没设置：先在 judge 一栏保存 key，否则视频生成完了也没法打分"}
    if body.get("confirm") is True:
        args.append("--yes")
    else:
        code, est = estimate({**body, "run": run})
        if code != 200:
            return code, est
        if est["needs_yes"]:
            cost = f"，约 {est['cost']:g}" if est.get("cost") else ""
            return 400, {"error": f"要提交 {est['plan']['to_submit']} 个新视频{cost}，需要先勾选确认"}
    os.makedirs(LOG_DIR, exist_ok=True)
    log = open(os.path.join(LOG_DIR, run + ".log"), "a")
    log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} t2v-batch run {' '.join(args)}\n")
    log.flush()
    with LOCK:
        PROCS[run] = subprocess.Popen(CMD + ["run", *args], stdout=log, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, start_new_session=True)
    return 200, {"ok": True, "run": run}


def stop(body):
    run = str(body.get("run") or "")
    if not SAFE.match(run) or not os.path.isdir(os.path.join(RUNS, run)):
        return 404, {"error": "没有这个运行"}
    subprocess.run(CMD + ["stop", "--run", run], capture_output=True, text=True, timeout=30)
    return 200, {"ok": True}


def delete_run(body):
    run = str(body.get("run") or "")
    d = os.path.join(RUNS, run)
    if not SAFE.match(run) or not os.path.isdir(d):
        return 404, {"error": "没有这个运行"}
    if active(run):
        return 409, {"error": "这个运行还在进行，先停止再删除"}
    shutil.rmtree(d)
    log = os.path.join(LOG_DIR, run + ".log")
    if os.path.exists(log):
        os.remove(log)
    return 200, {"ok": True}


def report_md(run):
    p = os.path.join(RUNS, run, "report.md")
    if not SAFE.match(run) or not os.path.exists(p):
        return None
    return open(p, "rb").read()


def _load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _summary(run):
    d = os.path.join(RUNS, run)
    meta = _load(os.path.join(d, "run.json"))
    if not meta:
        return None
    gen = _load(os.path.join(d, "generate_status.json")) or {}
    ev = (_load(os.path.join(d, "evaluate_status.json")) or {}).get("dims", {})
    js = _load(os.path.join(d, "judge_status.json"))  # runs of the core sets are scored by the judge
    rep = _load(os.path.join(d, "report.json"))
    is_active = active(run)
    if is_active:
        evaluating = js.get("state") == "running" if js else any(v.get("state") == "running" for v in ev.values())
        phase = "evaluating" if evaluating else "generating"
    elif js and js.get("state") != "done":  # the judge stopped (balance, key, stop button) or left videos unscored
        phase = "partial" if js.get("state") == "partial" else "stopped"
    elif rep and (rep.get("missing_dimensions") or any(v.get("state") == "failed" for v in ev.values())):
        phase = "partial"  # some dimension failed or never ran: "continue" evaluates the missing ones
    elif rep:
        phase = "done"
    elif gen:
        phase = "stopped"
    else:
        phase = "new"
    return {"run": run, "model": meta.get("model"), "suite": meta.get("suite"), "samples": meta.get("samples"),
            "per_dim": meta.get("per_dim"), "ratio": meta.get("ratio"), "created": meta.get("created"),
            "prompts": meta.get("prompts") or ("vbench" if meta.get("suite") == "t2v" and not meta.get("full_info") else None),
            "standard": rep["standard"] if rep else meta.get("standard"), "phase": phase, "active": is_active,
            "generated": gen.get("done"), "total": gen.get("total"), "failed": gen.get("failed"),
            "eval_done": js.get("done") if js else sum(v.get("state") in ("done", "skipped") for v in ev.values()),
            "eval_total": js.get("total") if js else len(ev), "judge": js, "judge_name": _run_judge(run),
            "overall": rep.get("overall") if rep else None, "fatal": gen.get("fatal") or (js or {}).get("fatal")}


def runs():
    if not os.path.isdir(RUNS):
        return []
    rows = [_summary(r) for r in sorted(os.listdir(RUNS), reverse=True) if SAFE.match(r)]
    return [r for r in rows if r]


def run_detail(run, clean_log):
    if not SAFE.match(run) or not os.path.isdir(os.path.join(RUNS, run)):
        return 404, {"error": "没有这个运行"}
    d = os.path.join(RUNS, run)
    s = _summary(run)
    if s is None:
        return 404, {"error": "这个运行没有 run.json"}
    log = ""
    for p in (os.path.join(LOG_DIR, run + ".log"), os.path.join(d, "logs", "generate.log")):
        if os.path.exists(p):
            with open(p, "rb") as f:
                f.seek(max(0, os.path.getsize(p) - 60000))
                log = f.read().decode("utf-8", "replace")
            break
    return 200, {**s, "generate_status": _load(os.path.join(d, "generate_status.json")),
                 "evaluate_status": _load(os.path.join(d, "evaluate_status.json")),
                 "report": _load(os.path.join(d, "report.json")), "log": clean_log(log)[-150:]}


def compare(body):
    """B - A per dimension with paired 95% intervals: t2v-batch compare --json."""
    a, b = str(body.get("a", "")), str(body.get("b", ""))
    for r in (a, b):
        if not SAFE.match(r) or not os.path.exists(os.path.join(RUNS, r, "run.json")):
            return 400, {"error": f"没有这个运行：{r}"}
    if a == b:
        return 400, {"error": "请选两个不同的运行"}
    r = subprocess.run(CMD + ["compare", "--run", a, "--vs", b, "--json"], capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        return 400, {"error": (r.stderr or r.stdout).strip()[-800:]}
    return 200, json.loads(r.stdout)


def replayable_runs():
    """Finished T2V runs over the whole prompt list: the agent can use them as the model `run:<name>`."""
    out = []
    for r in runs():
        # VBench's own prompt list only: the agent samples from that list and grades against its tier table
        if r["suite"] == "t2v" and not r["per_dim"] and r.get("prompts") == "vbench" and (r["generated"] or 0) > 0:
            out.append("run:" + r["run"])
    return out
