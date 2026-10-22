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
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
RATIOS = ["1-1", "8-5", "7-4", "16-9", "3-2"]
PROMPT_SETS = ["vbench", "composite_v1", "composite_v1_atomic"]  # t2v-batch --prompts; composite_v1 is batch/datasets/composite_v1.json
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


def options(body):
    """Validated command-line options for a run, or raise ValueError with a message for the page."""
    model = str(body.get("model") or "")
    if not SAFE.match(model) or not os.path.exists(os.path.join(MODELS_DIR, model + ".json")):
        raise ValueError(f"没有这个模型配置：{model}（放在 {MODELS_DIR}/）")
    suite = body.get("suite")
    if suite not in ("t2v", "i2v"):
        raise ValueError("类型只能是 t2v 或 i2v")
    try:
        samples = int(body.get("samples") or 5)
        per_dim = int(body["per_dim"]) if body.get("per_dim") not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        raise ValueError("每条视频数、每个维度条数要是整数")
    if not 1 <= samples <= 5:
        raise ValueError("每条提示词的视频数要在 1 到 5 之间")
    if per_dim is not None and not 1 <= per_dim <= 500:
        raise ValueError("每个维度的条数要在 1 到 500 之间")
    run = str(body.get("run") or "").strip() or f"{model}-{suite}-{time.strftime('%Y%m%d-%H%M%S')}"
    if not SAFE.match(run):
        raise ValueError("运行名只能用字母、数字和 . _ -")
    args = ["--model", model, "--suite", suite, "--samples", str(samples), "--run", run]
    prompts = body.get("prompts") or "vbench"
    if prompts not in PROMPT_SETS:
        raise ValueError(f"题库只能是 {' / '.join(PROMPT_SETS)}")
    if prompts != "vbench":
        if suite != "t2v":
            raise ValueError("自定义题库只用于文生视频")
        args += ["--prompts", prompts]
    if per_dim:
        args += ["--per-dim", str(per_dim)]
    if suite == "i2v":
        ratio = body.get("ratio") or "16-9"
        if ratio not in RATIOS:
            raise ValueError(f"图片比例只能是 {' '.join(RATIOS)}")
        args += ["--ratio", ratio]
    return run, args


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
    if body.get("confirm") is True:
        args.append("--yes")
    else:
        code, est = estimate({**body, "run": run})
        if code != 200:
            return code, est
        if est["needs_yes"]:
            return 400, {"error": f"要提交 {est['plan']['to_submit']} 个新视频，需要先勾选确认"}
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
    rep = _load(os.path.join(d, "report.json"))
    is_active = active(run)
    if is_active:
        phase = "evaluating" if any(v.get("state") == "running" for v in ev.values()) else "generating"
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
            "eval_done": sum(v.get("state") in ("done", "skipped") for v in ev.values()), "eval_total": len(ev),
            "overall": rep.get("overall") if rep else None, "fatal": gen.get("fatal")}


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
