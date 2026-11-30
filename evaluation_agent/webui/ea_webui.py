"""Web UI for Open-EA on this server: start/stop the two local LLM services, ask a question, follow the log,
and browse past runs with per-video scores and previews; plus batch evaluation through t2v-batch (batch_api.py).

It listens on 127.0.0.1 only and has no login, because it runs GPU jobs as root. Open it through an SSH tunnel:
  ssh -L 7860:127.0.0.1:7860 root@<server> -p <ssh port>      then browse http://localhost:7860
Started and stopped by /opt/Evaluation-Agent/ea_webui.sh. Stdlib only, plus cv2/PIL for the video previews.
"""
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import batch_api
import model_config

ROOT = "/opt/Evaluation-Agent"
AGENT = f"{ROOT}/eval_agent"
RESULTS = os.environ.get("EA_RESULTS_DIR", f"{AGENT}/eval_vbench_results")
OPEN_EA = f"{ROOT}/open_ea.sh"
LOG_DIR = "/var/log/open-ea"
JOB_DIR = f"{LOG_DIR}/webui_jobs"
LLM_LOG = f"{LOG_DIR}/webui_llm.log"
PREVIEW_DIR = "/var/cache/ea-webui"
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("EA_WEBUI_PORT", "7860"))
IDLE_STOP_MIN = int(os.environ.get("EA_WEBUI_IDLE_STOP_MIN", "30"))  # 0 = never stop the LLM services on its own
LLM_PORTS = {"planner": 12333, "prompt": 12334}
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_MODEL = re.compile(r"^[A-Za-z0-9._:-]+$")  # result folders are named after the model, e.g. run:<batch run>

DIM_ZH = {
    "subject_consistency": "主体一致性", "background_consistency": "背景一致性", "motion_smoothness": "运动平滑度",
    "dynamic_degree": "动态程度", "aesthetic_quality": "美学质量", "imaging_quality": "成像质量",
    "object_class": "物体类别", "multiple_objects": "多物体", "human_action": "人物动作", "color": "颜色",
    "spatial_relationship": "空间关系", "scene": "场景", "temporal_style": "时间风格",
    "appearance_style": "外观风格", "overall_consistency": "整体一致性",
}
# VBench paper (v1, Table 1): ModelScope over every prompt x 5 samples. Shown only for modelscope-official.
PAPER_MODELSCOPE = {
    "subject_consistency": 0.8987, "background_consistency": 0.9529, "motion_smoothness": 0.9579,
    "dynamic_degree": 0.6639, "aesthetic_quality": 0.5206, "imaging_quality": 0.5857, "object_class": 0.8225,
    "multiple_objects": 0.3898, "human_action": 0.9240, "color": 0.8172, "spatial_relationship": 0.3368,
    "scene": 0.3926, "appearance_style": 0.2339, "temporal_style": 0.2537, "overall_consistency": 0.2567,
}


def load_models():
    src = open(f"{AGENT}/tools.py", encoding="utf-8").read()
    return re.findall(r'model_name == "([^"]+)"', src)


def load_tiers():
    tiers = {}
    with open(f"{AGENT}/vbench_dimension_scores.tsv", encoding="utf-8") as f:
        labels = f.readline().rstrip("\n").split("\t")[1:]
        for line in f:
            cells = line.rstrip("\n").split("\t")
            if len(cells) < 2:
                continue
            dim = cells[0].strip().lower().replace(" ", "_")
            tiers[dim] = [(lab, float(c.strip().strip("[)").split(",")[0])) for lab, c in zip(labels, cells[1:])]
    return tiers


MODELS = load_models()
TIERS = load_tiers()


def tier_of(dim, score):
    if score is None or dim not in TIERS:
        return None
    return next((lab for lab, low in TIERS[dim] if score >= low), TIERS[dim][-1][0])


def num(x):
    if isinstance(x, bool):
        return float(x)
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def port_up(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def gpus():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.used,memory.total,utilization.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    rows = []
    for line in out.strip().splitlines():
        i, used, total, util = [c.strip() for c in line.split(",")]
        rows.append({"index": int(i), "used_mib": int(used), "total_mib": int(total), "util": int(util)})
    return rows


def external_runs(own_pid):
    """Open-EA runs started from a terminal (not by this UI)."""
    out = subprocess.run(["pgrep", "-f", r"python (eval_agent_for_vbench_open|t2v_agent)\.py"],
                         capture_output=True, text=True).stdout
    pids = [int(p) for p in out.split()]
    if own_pid:
        own = set(subprocess.run(["pgrep", "-s", str(own_pid)], capture_output=True, text=True).stdout.split())
        pids = [p for p in pids if str(p) not in own]
    return pids


def last_line(path):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 4000))
            lines = [l for l in f.read().decode("utf-8", "replace").replace("\r", "\n").splitlines() if l.strip()]
        return lines[-1][-1000:] if lines else ""
    except OSError:
        return ""


NOISE = re.compile(r"\w+Warning:|^\s*warnings\.warn\(|ADDR2LINE")
PROGRESS = re.compile(r"(\d+%\|)|(it/s\])|(s/it\])")


def clean_log(text):
    """Strip warnings and collapse progress bars so the log reads as a list of steps."""
    out, skip_next = [], False
    for line in text.replace("\r", "\n").splitlines():
        if skip_next and line.startswith((" ", "\t")):
            skip_next = False
            continue
        skip_next = False
        if NOISE.search(line):
            skip_next = True
            continue
        if not line.strip():
            continue
        if PROGRESS.search(line) and out and PROGRESS.search(out[-1]):
            out[-1] = line
        else:
            out.append(line)
    return out


def hint_for(text):
    if "Quota exceeded" in text or "short read" in text:
        return "Google Drive 的下载配额用完了，这条提示词的官方视频暂时取不到。一般 24 小时内恢复；已缓存过的提示词不受影响。"
    if "no official" in text:
        return "这条提示词没有官方视频。"
    if "servers are not up" in text:
        return "语言模型服务没有在运行，先在上面点「启动」。"
    if "CUDA out of memory" in text or "OutOfMemoryError" in text:
        return "显存不够。换一张空闲的 GPU 再试。"
    return None


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.llm_proc = None          # open_ea.sh start, while it runs
        self.ui_started_llm = False   # only services started here are stopped automatically when idle
        self.last_activity = time.time()
        self.start_clicked = 0.0
        self.start_pending = False
        self.notice = ""
        self.job = None


S = State()


def touch():
    S.last_activity = time.time()


def start_progress():
    """open_ea.sh only prints when a server is ready, so show the last line of the vLLM log still coming up."""
    for role, name in (("planner", "EA-3B"), ("prompt", "Qwen2.5-3B")):
        if port_up(LLM_PORTS[role]):
            continue
        path = f"{LOG_DIR}/vllm_{role}.log"
        if not os.path.exists(path) or os.path.getmtime(path) < S.start_clicked - 5:
            return f"{name}：准备中"
        line = re.sub(r"^\(\w+ pid=\d+\)\s*", "", last_line(path))
        line = re.sub(r"^(INFO|WARNING)\s+\d\d-\d\d [\d:]+ \[[^\]]+\]\s*", "", line)
        return f"{name}：{line[:160]}"
    return "两个服务都已就绪"


def llm_status():
    up = {name: port_up(p) for name, p in LLM_PORTS.items()}
    starting = S.llm_proc is not None and S.llm_proc.poll() is None
    st = {"planner": up["planner"], "prompt": up["prompt"], "starting": starting,
          "start_log": start_progress() if starting else "", "ui_started": S.ui_started_llm,
          "idle_stop_min": IDLE_STOP_MIN, "idle_stop_in_s": None}
    if S.llm_proc is not None and not starting and S.llm_proc.returncode not in (0, None) and not any(up.values()):
        st["start_error"] = last_line(LLM_LOG)
    if IDLE_STOP_MIN and S.ui_started_llm and not starting and any(up.values()) and not job_running():
        st["idle_stop_in_s"] = max(0, int(IDLE_STOP_MIN * 60 - (time.time() - S.last_activity)))
    return st


def job_running():
    return S.job is not None and S.job["proc"].poll() is None


def job_view(job):
    if job is None:
        return None
    rc = job["proc"].poll()
    return {"id": job["id"], "question": job["question"], "model": job["model"], "eval_gpu": job["eval_gpu"],
            "started": job["started"], "ended": job.get("ended"), "running": rc is None, "rc": rc,
            "run": job.get("run")}


def start_llm(gpu):
    with S.lock:
        if S.llm_proc is not None and S.llm_proc.poll() is None:
            return 409, {"error": "正在启动中"}
        if all(port_up(p) for p in LLM_PORTS.values()):
            return 200, {"ok": True, "message": "已经在运行"}
        log = open(LLM_LOG, "w")
        S.llm_proc = subprocess.Popen([OPEN_EA, "start"], env={**os.environ, "LLM_GPU": str(gpu)}, cwd=ROOT,
                                      stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                      start_new_session=True)
        S.ui_started_llm = True
        S.notice = ""
        S.start_clicked = time.time()
        touch()
        S.start_pending = True
        proc = S.llm_proc

        def started():  # the idle clock starts once both services are ready, not when start was clicked
            proc.wait()
            touch()
            S.start_pending = False

        threading.Thread(target=started, daemon=True).start()
    return 200, {"ok": True}


def stop_llm(reason=""):
    with S.lock:
        if S.llm_proc is not None and S.llm_proc.poll() is None:
            try:
                os.killpg(S.llm_proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        r = subprocess.run([OPEN_EA, "stop"], capture_output=True, text=True, timeout=60)
        S.ui_started_llm = False
        S.notice = reason
    return 200, {"ok": True, "message": (r.stdout or r.stderr).strip()}


RUNNERS = ("harness", "upstream")  # open_ea.sh EA_RUNNER: t2v_agent.py (default) or the original runner


def ask(question, model, eval_gpu, runner="harness"):
    question = " ".join(str(question or "").split())
    if not question or len(question) > 500:
        return 400, {"error": "问题不能为空，最多 500 个字符"}
    if model not in MODELS and model not in batch_api.replayable_runs():
        return 400, {"error": f"未注册的被评模型：{model}"}
    runner = runner or "harness"
    if runner not in RUNNERS:
        return 400, {"error": f"agent 版本只能是 {' / '.join(RUNNERS)}"}
    with S.lock:
        if job_running():
            return 409, {"error": "已经有一个评测在跑，等它结束再提交"}
        if external_runs(None):
            return 409, {"error": "终端里已经有一个评测在跑，等它结束再提交"}
        if not all(port_up(p) for p in LLM_PORTS.values()):
            return 400, {"error": "语言模型服务没有在运行，先点「启动」"}
        os.makedirs(JOB_DIR, exist_ok=True)
        job_id = time.strftime("%Y%m%d-%H%M%S")
        log_path = f"{JOB_DIR}/{job_id}.log"
        proc = subprocess.Popen([OPEN_EA, "ask", question, model],
                                env={**os.environ, "EVAL_GPU": str(eval_gpu), "EA_RUNNER": runner},
                                cwd=ROOT, stdout=open(log_path, "w"), stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
        S.job = {"id": job_id, "question": question, "model": model, "eval_gpu": eval_gpu, "proc": proc,
                 "log": log_path, "started": time.time()}
        touch()
        threading.Thread(target=watch_job, args=(S.job,), daemon=True).start()
    return 200, {"ok": True, "id": job_id}


RESULT_LINE = re.compile(r"(?:Results saved to|Partial results saved to) (\S+eval_results\.json)")


def link_run(job):
    try:
        text = open(job["log"], encoding="utf-8", errors="replace").read()
    except OSError:
        return
    m = RESULT_LINE.search(text)
    if m:
        run_dir = os.path.dirname(m.group(1))
        job["run"] = {"model": os.path.basename(os.path.dirname(run_dir)), "dir": os.path.basename(run_dir)}


def watch_job(job):
    job["proc"].wait()
    job["ended"] = time.time()
    link_run(job)
    touch()


def job_log(job_id):
    job = S.job if S.job and S.job["id"] == job_id else None
    path = f"{JOB_DIR}/{job_id}.log"
    if not SAFE.match(job_id) or not os.path.exists(path):
        return 404, {"error": "没有这个任务"}
    text = open(path, encoding="utf-8", errors="replace").read()
    lines = clean_log(text)
    tb = text.rfind("Traceback (most recent call last)")
    error = None
    if tb >= 0:  # the line that raised and the exception itself; the full traceback stays in the log pane
        frames = clean_log(text[tb:])
        last_file = max((i for i, l in enumerate(frames) if l.lstrip().startswith("File ")), default=-1)
        error = "\n".join(frames[last_file:][:8])
    if job is not None and job.get("run") is None:
        link_run(job)
    return 200, {"lines": lines[-300:], "error": error, "hint": hint_for(text), "job": job_view(job)}


_run_cache = {}


def read_run(model, run_dir):
    path = os.path.join(RESULTS, model, run_dir, "eval_results.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _run_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _run_cache[path] = (mtime, data)
    return data


def run_time(run_dir):
    m = re.match(r"(\d{8})-(\d{6})", run_dir)
    if not m:
        return None
    d, t = m.groups()
    return f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}:{t[4:]}"


def runs():
    rows = []
    if not os.path.isdir(RESULTS):
        return rows
    for model in sorted(os.listdir(RESULTS)):
        mdir = os.path.join(RESULTS, model)
        if not os.path.isdir(mdir) or not SAFE_MODEL.match(model):
            continue
        for run_dir in os.listdir(mdir):
            if not SAFE.match(run_dir) or not os.path.isdir(os.path.join(mdir, run_dir)):
                continue
            data = read_run(model, run_dir)
            row = {"model": model, "dir": run_dir, "time": run_time(run_dir), "complete": False,
                   "question": None, "tools": [], "summary": None, "elapsed": None}
            if isinstance(data, list) and data:
                row["question"] = (data[0] or {}).get("user_query")
                row["tools"] = [s.get("tool") for s in data[1:] if isinstance(s, dict) and s.get("eval_results")]
                last = data[-1] if isinstance(data[-1], dict) else {}
                row["summary"] = last.get("summary")
                row["elapsed"] = last.get("elapsed_seconds")
                row["complete"] = bool(last.get("summary"))
                row["runner"] = "harness" if (data[0] or {}).get("harness") else "upstream"
            rows.append(row)
    rows.sort(key=lambda r: r["dir"], reverse=True)
    return rows


def run_detail(model, run_dir):
    if not (SAFE_MODEL.match(model) and SAFE.match(run_dir)):
        return 404, {"error": "没有这个结果"}
    data = read_run(model, run_dir)
    if not isinstance(data, list) or not data:
        return 404, {"error": "这个结果没有 eval_results.json（可能没跑完）"}
    rounds, final = [], {}
    for step in data[1:]:
        if not isinstance(step, dict):
            continue
        res = step.get("eval_results")
        if not res:
            final = {"thought": step.get("thought"), "summary": step.get("summary"),
                     "stopped": step.get("stopped") or final.get("stopped"), "error": step.get("error") or final.get("error"),
                     "elapsed": step.get("elapsed_seconds"),
                     "evidence": step.get("evidence") or final.get("evidence")}
            continue
        tool = step.get("tool")
        score = res.get("score") if isinstance(res, dict) else None
        overall = num(score[0]) if isinstance(score, list) and score else None
        videos = []
        for v in (score[1] if isinstance(score, list) and len(score) > 1 and isinstance(score[1], list) else []):
            name = os.path.basename(str(v.get("video_path", "")))
            value = v.get("video_results")
            videos.append({"prompt": v.get("prompt"), "score": num(value),
                           "raw": None if num(value) is not None else str(value)[:200],
                           "file": name if SAFE.match(name) else None})
        paper = PAPER_MODELSCOPE.get(tool) if model == "modelscope-official" else None
        rounds.append({"round": step.get("round"), "tool": tool, "tool_zh": DIM_ZH.get(tool, tool),
                       "thought": step.get("thought"), "overall": overall, "tier": tier_of(tool, overall),
                       "paper": paper, "paper_tier": tier_of(tool, paper), "videos": videos,
                       "harness": step.get("harness")})
    return 200, {"model": model, "dir": run_dir, "time": run_time(run_dir),
                 "question": (data[0] or {}).get("user_query"), "rounds": rounds, "final": final,
                 "harness": (data[0] or {}).get("harness"),
                 "complete": bool(final.get("summary"))}


def video_path(model, run_dir, name):
    if not (SAFE_MODEL.match(model) and SAFE.match(run_dir) and SAFE.match(name) and name.endswith(".mp4")):
        return None
    path = os.path.realpath(os.path.join(RESULTS, model, run_dir, "videos", name))
    if not path.startswith(os.path.realpath(RESULTS) + os.sep) or not os.path.isfile(path):
        return None
    return path


_preview_lock = threading.Lock()


def preview(path):
    """Animated WebP of the video (browsers can't play the FMP4 codec most of these mp4s use)."""
    st = os.stat(path)
    key = hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    for ext, ctype in ((".webp", "image/webp"), (".gif", "image/gif")):
        if os.path.exists(f"{PREVIEW_DIR}/{key}{ext}"):
            return f"{PREVIEW_DIR}/{key}{ext}", ctype
    import cv2
    from PIL import Image
    with _preview_lock:
        cap = cv2.VideoCapture(path)
        fps = cap.get(cv2.CAP_PROP_FPS) or 8
        frames = []
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frames.append(frame)
        cap.release()
        if not frames:
            raise IOError("no frames")
        step = max(1, len(frames) // 48)
        frames = frames[::step]
        images = []
        for f in frames:
            h, w = f.shape[:2]
            scale = min(1.0, 320 / max(h, w))
            if scale < 1:
                f = cv2.resize(f, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            images.append(Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB)))
        duration = int(1000 * step / fps)
        try:
            out = f"{PREVIEW_DIR}/{key}.webp"
            images[0].save(out + ".tmp", format="WEBP", save_all=True, append_images=images[1:],
                           duration=duration, loop=0, quality=80)
            os.replace(out + ".tmp", out)
            return out, "image/webp"
        except Exception:
            out = f"{PREVIEW_DIR}/{key}.gif"
            images[0].save(out + ".tmp", format="GIF", save_all=True, append_images=images[1:],
                           duration=duration, loop=0)
            os.replace(out + ".tmp", out)
            return out, "image/gif"


def idle_watch():
    while True:
        time.sleep(30)
        try:
            if not (IDLE_STOP_MIN and S.ui_started_llm) or job_running() or external_runs(None):
                continue
            if S.start_pending:
                continue
            if time.time() - S.last_activity > IDLE_STOP_MIN * 60 and any(port_up(p) for p in LLM_PORTS.values()):
                stop_llm(f"空闲 {IDLE_STOP_MIN} 分钟，已自动停止语言模型服务（{time.strftime('%H:%M')}）")
        except Exception as e:
            print("idle_watch:", e, file=sys.stderr, flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "ea-webui"

    def log_message(self, fmt, *args):
        if not self.path.startswith(("/api/status", "/api/job/log", "/preview/")):
            sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def _host_ok(self):
        # refuse DNS-rebinding style requests: the page is only meant to be opened as localhost
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ("localhost", "127.0.0.1", "::1")

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # the page and API must never be cached (the UI gets updated in place); previews and videos can be
        self.send_header("Cache-Control", "max-age=3600" if ctype.startswith(("image/", "video/")) else "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype, extra=None):
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype, extra)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden host"})
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.split("/") if p]
        q = parse_qs(url.query)
        try:
            if url.path in ("/", "/index.html"):
                return self._file(os.path.join(HERE, "index.html"), "text/html; charset=utf-8")
            if url.path == "/api/ping":
                return self._send(200, {"ok": True})
            if url.path == "/api/status":
                own = S.job["proc"].pid if job_running() else None
                return self._send(200, {"llm": llm_status(), "gpus": gpus(), "job": job_view(S.job),
                                        "external_runs": len(external_runs(own)), "notice": S.notice,
                                        "models": MODELS + batch_api.replayable_runs(), "port": PORT,
                                        "batch": batch_api.available()})
            if url.path == "/api/job/log":
                return self._send(*job_log(q.get("id", [""])[0]))
            if url.path == "/api/runs":
                return self._send(200, runs())
            if url.path == "/api/batch/models":
                return self._send(200, batch_api.models())
            if url.path == "/api/batch/runs":
                return self._send(200, batch_api.runs())
            if url.path == "/api/batch/judges":
                return self._send(200, batch_api.judges())
            if len(parts) == 4 and parts[:3] == ["api", "batch", "run"]:
                return self._send(*batch_api.run_detail(parts[3], clean_log))
            if len(parts) == 5 and parts[:3] == ["api", "batch", "run"] and parts[4] == "report.md":
                data = batch_api.report_md(parts[3])
                if data is None:
                    return self._send(404, {"error": "这个运行还没有报告"})
                return self._send(200, data, "text/markdown; charset=utf-8",
                                  {"Content-Disposition": f'attachment; filename="{parts[3]}-report.md"'})
            if url.path == "/api/models":
                return self._send(200, model_config.list_models())
            if url.path == "/api/models/template":
                return self._send(200, model_config.template())
            if len(parts) == 3 and parts[:2] == ["api", "models"]:
                return self._send(*model_config.get(parts[2]))
            if len(parts) == 4 and parts[:2] == ["api", "run"]:
                return self._send(*run_detail(parts[2], parts[3]))
            if len(parts) == 4 and parts[0] in ("preview", "video"):
                path = video_path(parts[1], parts[2], parts[3])
                if path is None:
                    return self._send(404, {"error": "not found"})
                if parts[0] == "video":
                    return self._file(path, "video/mp4", {"Content-Disposition": f'attachment; filename="{parts[3]}"'})
                return self._file(*preview(path))
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden host"})
        if self.headers.get("X-EA-UI") != "1":  # a cross-site form can't set this header
            return self._send(403, {"error": "missing X-EA-UI header"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            gpu = str(body.get("gpu", ""))
            if self.path in ("/api/llm/start", "/api/ask") and not re.fullmatch(r"[0-9]", gpu):
                return self._send(400, {"error": "GPU 编号不对"})
            if self.path == "/api/llm/start":
                return self._send(*start_llm(gpu))
            if self.path == "/api/llm/stop":
                return self._send(*stop_llm())
            if self.path == "/api/ask":
                return self._send(*ask(body.get("question"), body.get("model"), gpu, body.get("runner")))
            if self.path == "/api/batch/estimate":
                return self._send(*batch_api.estimate(body))
            if self.path == "/api/batch/start":
                return self._send(*batch_api.start(body))
            if self.path == "/api/batch/stop":
                return self._send(*batch_api.stop(body))
            if self.path == "/api/batch/delete":
                return self._send(*batch_api.delete_run(body))
            if self.path == "/api/batch/compare":
                return self._send(*batch_api.compare(body))
            if self.path == "/api/batch/judge_key":
                return self._send(*batch_api.set_judge_key(body))
            if self.path == "/api/models/save":
                return self._send(*model_config.save(body))
            if self.path == "/api/models/delete":
                return self._send(*model_config.delete(body))
            if self.path == "/api/models/check":
                return self._send(*model_config.check(body))
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})


def main():
    os.makedirs(JOB_DIR, exist_ok=True)
    threading.Thread(target=idle_watch, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"ea-webui listening on http://127.0.0.1:{PORT}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
