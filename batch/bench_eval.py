"""Score every video of a run on every dimension: one VBench process per dimension, one dimension per free GPU.

T2V uses /opt/VBench/evaluate.py (16 dimensions); temporal_flickering first runs VBench's static_filter.py and is
scored on the static videos it keeps. I2V uses evaluate_i2v.py (9 dimensions) with the run's image ratio.
Finished dimensions are skipped, so rerunning continues where it stopped, but only while the set of videos
is the same one they were scored on (eval/<dim>/videos.sha1); after more videos were generated they are redone.
"""
import glob
import hashlib
import shutil
import json
import os
import socket
import subprocess
import sys
import time

import suites

VBENCH = suites.VBENCH
ACTIVATE = os.environ.get("T2V_ACTIVATE", "source /opt/miniforge3/bin/activate /opt/venvs/vbench")
IDLE_MIB = 1500  # a GPU using less memory than this counts as free


def gpu_memory():
    out = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return {int(i): int(m) for i, m in (line.split(",") for line in out.strip().splitlines())}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def job_env(gpu):
    # evaluate.py calls torch.distributed.init_process_group, which listens on MASTER_PORT (29500 by default):
    # every process needs its own port, or parallel dimensions (and other people's VBench runs) collide
    return {**os.environ, "CUDA_VISIBLE_DEVICES": str(gpu), "MASTER_ADDR": "127.0.0.1", "MASTER_PORT": str(free_port())}


def fingerprint(videos):
    names = sorted(f for f in os.listdir(videos) if f.endswith(".mp4"))
    return hashlib.sha1("\n".join(names).encode()).hexdigest() + f" {len(names)}"


def up_to_date(out_dir, fp):
    f = os.path.join(out_dir, "videos.sha1")
    return result_file(out_dir) is not None and os.path.exists(f) and open(f).read().strip() == fp


def result_file(out_dir):
    hits = sorted(glob.glob(os.path.join(out_dir, "*_eval_results.json")))
    return hits[-1] if hits else None


def vbench_cmd(script, *args):
    """bash -c with the vbench env activated; the arguments go through "$@", never through a shell string."""
    return ["bash", "-c", f'set +u; {ACTIVATE} >/dev/null; cd {VBENCH} && exec python "$@"', "_", script, *args]


def jobs_for(run_dir, meta, dims):
    videos = os.path.join(run_dir, "videos")
    ev = os.path.join(run_dir, "eval")
    jobs = []
    # a custom prompt list must reach VBench too, or evaluate.py looks the videos up in its own list and finds none
    custom = ["--full_json_dir", meta["full_info"]] if meta.get("full_info") else []
    for d in dims:
        out = os.path.join(ev, d)
        if meta["suite"] == "i2v":
            steps = [vbench_cmd("evaluate_i2v.py", "--videos_path", videos, "--dimension", d, "--ratio", meta["ratio"],
                                "--output_path", out + "/", "--load_ckpt_from_local", "True")]
        elif d == "temporal_flickering":
            static = os.path.join(ev, "static")
            if not up_to_date(out, fingerprint(videos)):  # static_filter adds to filtered_videos/, so start empty
                shutil.rmtree(static, ignore_errors=True)
            scope = "temporal_flickering"
            if meta["samples"] != suites.SAMPLES_STANDARD or custom:
                # VBench keeps a prompt only if all 5 of its videos are static, and reads the prompts from its own list;
                # with fewer samples or another list, filter the temporal_flickering videos we have one by one instead
                # (the report marks this as non-standard)
                os.makedirs(static, exist_ok=True)
                names = suites.expected_per_dim("t2v", meta["samples"], meta["per_dim"], meta.get("full_info"))[d]
                scope = os.path.join(static, "scope.json")
                json.dump([n for n in names if os.path.exists(os.path.join(videos, n))], open(scope, "w"))
            steps = [vbench_cmd("static_filter.py", "--videos_path", videos, "--result_path", static,
                                "--filter_scope", scope),
                     vbench_cmd("evaluate.py", "--videos_path", os.path.join(static, "filtered_videos"), "--dimension", d,
                                "--output_path", out + "/", "--load_ckpt_from_local", "True", *custom)]
        else:
            steps = [vbench_cmd("evaluate.py", "--videos_path", videos, "--dimension", d,
                                "--output_path", out + "/", "--load_ckpt_from_local", "True", *custom)]
        jobs.append({"dim": d, "out": out, "steps": steps, "log": os.path.join(run_dir, "logs", f"eval_{d}.log")})
    return jobs


def evaluate(run_dir, gpus=None, dims=None, log=print):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    dims = [d for d in (dims.split(",") if dims else suites.dims_of(meta["suite"], meta.get("full_info")))]
    videos = os.path.join(run_dir, "videos")
    for f in os.listdir(videos):  # VBench takes the file suffix from the first file it lists
        if not f.endswith(".mp4"):
            os.remove(os.path.join(videos, f))
    if not any(f.endswith(".mp4") for f in os.listdir(videos)):
        log("no videos to evaluate")
        return 1
    os.makedirs(os.path.join(run_dir, "logs"), exist_ok=True)
    allowed = [int(g) for g in gpus.split(",")] if gpus else sorted(gpu_memory())
    status_path = os.path.join(run_dir, "evaluate_status.json")
    previous = json.load(open(status_path)).get("dims", {}) if os.path.exists(status_path) else {}
    state = {**previous, **{d: {"state": "pending"} for d in dims}}
    pending = []
    fp = fingerprint(videos)
    present = set(os.listdir(videos))
    expected = suites.expected_per_dim(meta["suite"], meta["samples"], meta["per_dim"], meta.get("full_info"))
    for job in jobs_for(run_dir, meta, dims):
        if not any(n in present for n in expected.get(job["dim"], [])):
            # VBench divides by the number of videos and crashes on a dimension that has none
            state[job["dim"]] = {"state": "skipped", "note": "no videos for this dimension"}
            log(f"{job['dim']}: skipped, no videos for this dimension")
            continue
        if up_to_date(job["out"], fp):  # keep the earlier entry, with its timing
            old = previous.get(job["dim"], {})
            state[job["dim"]] = old if old.get("state") == "done" else {"state": "done", "note": "already evaluated"}
        else:
            if os.path.isdir(job["out"]):  # scored on another set of videos, or failed: start that dimension over
                shutil.rmtree(job["out"])
            pending.append(job)

    def save():
        tmp = status_path + ".tmp"
        json.dump({"dims": state, "updated": time.time(), "running": bool(pending or running)}, open(tmp, "w"), indent=1)
        os.replace(tmp, status_path)

    running = {}  # gpu -> (job, process, started, step index, log file)
    stop_file = os.path.join(run_dir, "STOP")
    if os.path.exists(stop_file):  # left over from an earlier `stop`; a new evaluate starts fresh
        os.remove(stop_file)
    waiting_since = None
    save()
    while pending or running:
        for g, (job, proc, t0, step, lf) in list(running.items()):
            rc = proc.poll()
            if rc is None:
                continue
            if rc == 0 and step + 1 < len(job["steps"]):
                if job["dim"] == "temporal_flickering" and not glob.glob(
                        os.path.join(run_dir, "eval", "static", "filtered_videos", "*.mp4")):
                    state[job["dim"]] = {"state": "skipped", "note": "static_filter kept no videos", "gpu": g}
                    log(f"{job['dim']}: skipped, the static filter kept no videos")
                    lf.close()
                    del running[g]
                    continue
                running[g] = (job, subprocess.Popen(job["steps"][step + 1], stdout=lf, stderr=subprocess.STDOUT,
                                                    env=job_env(g)),
                              t0, step + 1, lf)
                continue
            lf.close()
            ok = rc == 0 and result_file(job["out"])
            if ok:
                open(os.path.join(job["out"], "videos.sha1"), "w").write(fp + "\n")
            state[job["dim"]] = {"state": "done" if ok else "failed", "gpu": g, "seconds": round(time.time() - t0),
                                 **({} if ok else {"note": f"exit {rc}, see {job['log']}"})}
            log(f"{job['dim']}: {'done' if ok else 'FAILED'} on GPU {g} in {time.time() - t0:.0f}s")
            del running[g]
            save()
        if os.path.exists(stop_file):
            pending.clear()
        if pending:
            mem = gpu_memory()
            free = [g for g in allowed if g not in running and mem.get(g, 1 << 30) <= IDLE_MIB]
            if not free and not running:
                if waiting_since is None or time.time() - waiting_since > 300:
                    log(f"waiting for a free GPU among {allowed} (in use: {mem})")
                    waiting_since = time.time()
            else:
                waiting_since = None
            for g in allowed:
                if g in running or mem.get(g, 1 << 30) > IDLE_MIB or not pending:
                    continue
                job = pending.pop(0)
                os.makedirs(job["out"], exist_ok=True)
                lf = open(job["log"], "w")
                running[g] = (job, subprocess.Popen(job["steps"][0], stdout=lf, stderr=subprocess.STDOUT, env=job_env(g)),
                              time.time(), 0, lf)
                state[job["dim"]] = {"state": "running", "gpu": g, "started": time.time()}
                log(f"{job['dim']}: started on GPU {g}")
                save()
        time.sleep(2)
    save()
    failed = [d for d, s in state.items() if s["state"] == "failed"]
    if failed:
        log(f"failed dimensions: {', '.join(failed)}")
    return 1 if failed else 0
