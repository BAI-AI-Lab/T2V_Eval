"""End-to-end test of batch generation against the mock API (no GPU, no VBench install needed).

  python batch/tests/test_generate_mock.py

Checks the rules that protect money: a killed run resumes recorded jobs instead of resubmitting, a finished
run submits nothing, a rejected prompt is recorded once, a wrong key stops the run, rate limits are waited out,
and both request formats (multipart upload, JSON + data URL + result URL) work for T2V and I2V. And the rules that
keep paid videos: failed, garbled or cut-off downloads and deleted files are downloaded again later, never
generated again (unless --resubmit-lost), downloads that keep failing stop the run, and an unexpected error keeps
the job id.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import cv2
import numpy as np

BATCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
TMP = tempfile.mkdtemp(prefix="t2v_batch_test_")
KEY = "test-key"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_mock(*extra):
    port = free_port()
    p = subprocess.Popen([PY, os.path.join(BATCH, "mock_video_api.py"), "--port", str(port), "--key", KEY,
                          "--latency", "1.5", "--max-active", "2", "--fail-prompt", "rejected", *extra],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/mock/stats", timeout=1)
            return p, port
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("mock did not start")


def stats(port):
    return json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/mock/stats"))


def write_suite():
    t2v = [{"prompt_en": p, "dimension": ["subject_consistency"]} for p in ("a red ball", "a blue cube", "rejected prompt")]
    i2v = [{"prompt_en": "a cat on a sofa", "dimension": ["i2v_subject"], "image_name": "cat.jpg"}]
    json.dump(t2v, open(f"{TMP}/t2v.json", "w"))
    json.dump(i2v, open(f"{TMP}/i2v.json", "w"))
    os.makedirs(f"{TMP}/images/16-9", exist_ok=True)
    img = np.zeros((288, 512, 3), np.uint8)
    cv2.rectangle(img, (150, 80), (360, 220), (40, 160, 230), -1)
    cv2.imwrite(f"{TMP}/images/16-9/cat.jpg", img)


def write_model(name, port, key_env="TEST_VIDEO_KEY", **over):
    cfg = {"adapter": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key_env": key_env, "model": "mock-video",
           "t2v": {"seconds": "4", "size": "640x360"}, "i2v": {"seconds": "4", "size": "640x360"},
           "concurrency": 4, "poll_interval_s": 0.3, "job_timeout_s": 60, "max_retries": 3, "price_per_video": 0}
    cfg.update(over)
    os.makedirs(f"{TMP}/models", exist_ok=True)
    json.dump(cfg, open(f"{TMP}/models/{name}.json", "w"))


def batch(*args, env_extra=None, background=False):
    env = {**os.environ, "T2V_RUNS_DIR": f"{TMP}/runs", "T2V_MODELS_DIR": f"{TMP}/models",
           "T2V_SECRETS": f"{TMP}/none.env", "T2V_I2V_IMAGES": f"{TMP}/images", "TEST_VIDEO_KEY": KEY,
           **(env_extra or {})}
    cmd = [PY, os.path.join(BATCH, "t2v_batch.py"), *args]
    if background:
        return subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def final_states(run):
    last = {}
    for line in open(f"{TMP}/runs/{run}/manifest.jsonl", encoding="utf-8", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:  # a line cut off by a crash, skipped like generate.Manifest does
            continue
        last[e["file"]] = e
    return last


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        raise SystemExit(1)


def fault(port, mode, n=None):
    urllib.request.urlopen(f"http://127.0.0.1:{port}/mock/fault?content={mode}" + (f"&n={n}" if n else ""))


def prompt_file(name, n):
    """A T2V list of n prompts used by one check only, so the mock's create count per prompt belongs to it."""
    prompts = [f"{name} prompt {i}" for i in range(n)]
    json.dump([{"prompt_en": p, "dimension": ["subject_consistency"]} for p in prompts], open(f"{TMP}/{name}.json", "w"))
    return prompts


def creates_for(port, prompts):
    per = stats(port)["per_prompt"]
    return sum(per.get(p, 0) for p in prompts)


def videos_in(run):
    return sorted(f for f in os.listdir(f"{TMP}/runs/{run}/videos") if f.endswith(".mp4"))


def check_downloads(port):
    """A video the API finished is paid for: whatever happens to the download, it is never submitted again unless
    --resubmit-lost says so, and the next run downloads it."""
    write_model("dl", port, download_retries=1, download_retry_s=0.1, max_download_failures=2, concurrency=2)

    def gen(run, *extra):
        return batch("generate", "--model", "dl", "--suite", "t2v", "--samples", "2", "--full-info",
                     f"{TMP}/{run}.json", "--run", run, *extra)

    # every download fails (an expired or protected link): stop after 2 in a row, nothing marked failed
    prompts = prompt_file("dl404", 2)
    fault(port, "404")
    r = gen("dl404")
    last = final_states("dl404")
    check(r.returncode == 3 and "downloads in a row failed" in r.stdout,
          f"downloads that keep failing stop the run with exit code 3 (got {r.returncode})")
    check(not any(e["event"] == "failed" for e in last.values()), "a failed download never marks the job failed")
    lost = [f for f, e in last.items() if e["event"] == "download_error"]
    check(lost and all(last[f].get("job_id") for f in lost),
          f"the {len(lost)} generated but undownloaded videos keep their job ids")
    est = batch("estimate", "--model", "dl", "--suite", "t2v", "--samples", "2", "--full-info", f"{TMP}/dl404.json",
                "--run", "dl404")
    check("only need downloading" in est.stdout, "estimate says they only need downloading")
    fault(port, "ok")
    r = gen("dl404", "--retry-failed")
    check(r.returncode == 0 and len(videos_in("dl404")) == 4, "the rerun downloads them and generates the rest")
    check(creates_for(port, prompts) == 4, f"each video was paid for once, --retry-failed included "
                                           f"({creates_for(port, prompts)} creates for 4 videos)")

    # bytes that are not a video: kept outside videos/, downloaded again later without paying
    prompts = prompt_file("dlbad", 1)
    fault(port, "garbage")
    r = gen("dlbad")
    kept = os.listdir(f"{TMP}/runs/dlbad/unreadable") if os.path.isdir(f"{TMP}/runs/dlbad/unreadable") else []
    check(r.returncode == 3 and kept, f"unreadable downloads are kept in unreadable/ ({len(kept)} files)")
    check(all(f.endswith(".mp4") for f in os.listdir(f"{TMP}/runs/dlbad/videos")), "nothing but videos in videos/")
    fault(port, "ok")
    gen("dlbad")
    check(len(videos_in("dlbad")) == 2 and creates_for(port, prompts) == 2,
          "after the fault the videos are downloaded, each paid for once")

    # a transfer cut off halfway is retried within the same run
    prompts = prompt_file("dldrop", 1)
    fault(port, "drop", 1)
    r = gen("dldrop")
    check(r.returncode == 0 and len(videos_in("dldrop")) == 2 and creates_for(port, prompts) == 2,
          "a download cut off halfway is retried and completes")

    # a finished video whose file was deleted is downloaded again from its job id, not generated again
    os.remove(f"{TMP}/runs/dldrop/videos/{videos_in('dldrop')[0]}")
    gen("dldrop")
    check(len(videos_in("dldrop")) == 2 and creates_for(port, prompts) == 2,
          "a deleted video is downloaded again from its job id (no new create)")

    # --resubmit-lost is the only way to pay again for a generated video that can't be downloaded
    prompts = prompt_file("dllost", 1)
    fault(port, "404")
    gen("dllost")
    before = creates_for(port, prompts)
    fault(port, "ok")
    gen("dllost")
    check(creates_for(port, prompts) == before, "without --resubmit-lost a rerun only downloads")
    prompts2 = prompt_file("dllost2", 1)
    fault(port, "404")
    gen("dllost2")
    fault(port, "ok")
    gen("dllost2", "--resubmit-lost")
    check(creates_for(port, prompts2) == 4 and len(videos_in("dllost2")) == 2,
          "--resubmit-lost generates the lost videos again")


def check_job_id_kept():
    """An error nobody expected (a response the code can't parse) must not lose the job id: the rerun polls the
    same job instead of paying for a new one."""
    import shutil
    sys.path.insert(0, BATCH)
    from generate import Generator
    src = os.path.join(f"{TMP}/runs/kill/videos", videos_in("kill")[0])

    class Adapter:
        creates, broken = 0, True

        def submit(self, prompt, image=None, idempotency_key=None):
            Adapter.creates += 1
            return f"job-{Adapter.creates}"

        def poll(self, job_id):
            if Adapter.broken:
                raise KeyError("status")
            return "completed", {}

        def failure_reason(self, body):
            return ""

        def download(self, job_id, body, dest):
            shutil.copy(src, dest)

    d = f"{TMP}/runs/bug"
    tasks = [{"prompt": "p", "sample": 0, "file": "p-0.mp4", "image": None}]
    cfg = {"concurrency": 1, "poll_interval_s": 0.1}
    Generator(d, Adapter(), tasks, cfg, "bug", log=lambda m: None).run()
    st = final_states("bug")["p-0.mp4"]
    check(st["event"] == "error" and st.get("job_id") == "job-1", "an unexpected error keeps the job id")
    Adapter.broken = False
    Generator(d, Adapter(), tasks, cfg, "bug", log=lambda m: None).run()
    check(Adapter.creates == 1 and final_states("bug")["p-0.mp4"]["event"] == "completed",
          "the rerun finishes that job without submitting it again")


def check_requeue():
    """A job the API refused to start (failed as over the concurrency limit, not billed) is submitted again;
    any other failure stays failed."""
    sys.path.insert(0, BATCH)
    import shutil
    from generate import Generator
    src = os.path.join(f"{TMP}/runs/kill/videos", videos_in("kill")[0])

    class Adapter:
        creates, keys = 0, []

        def submit(self, prompt, image=None, idempotency_key=None):
            Adapter.creates += 1
            Adapter.keys.append((prompt, idempotency_key))
            return f"{prompt}-job-{Adapter.creates}"

        def poll(self, job_id):
            if job_id == "busy-job-1":
                return "failed", {"message": "parallel task over resource pack limit"}
            if job_id.startswith("bad-"):
                return "failed", {"message": "content policy"}
            return "completed", {}

        def requeue(self, body):
            return "parallel task" in body["message"]

        def failure_reason(self, body):
            return body["message"]

        def download(self, job_id, body, dest):
            shutil.copy(src, dest)

    d = f"{TMP}/runs/requeue"
    tasks = [{"prompt": "busy", "sample": 0, "file": "busy-0.mp4", "image": None},
             {"prompt": "bad", "sample": 0, "file": "bad-0.mp4", "image": None}]
    gen = Generator(d, Adapter(), tasks, {"concurrency": 1, "poll_interval_s": 0.1}, "requeue", log=lambda m: None)
    gen._backoff = lambda attempt, retry_after: 0.1
    gen.run()
    st = final_states("requeue")
    events = [json.loads(line)["event"] for line in open(f"{d}/manifest.jsonl") if '"busy-0.mp4"' in line]
    check(st["busy-0.mp4"]["event"] == "completed" and "requeued" in events and Adapter.creates == 3,
          "a job refused over the concurrency limit is submitted again and completes")
    check(st["bad-0.mp4"]["event"] == "failed", "other failures stay failed")
    busy = [k for p, k in Adapter.keys if p == "busy"]
    check(len(busy) == 2 and len(set(busy)) == 2 and all(busy), "the resubmitted job goes with a new key")


def check_lost_answer():
    """A submit whose answer is lost (a timeout after the API took the job, or a kill) is not paid twice: the retry
    finds the job by its key, or sends the same key again to an API that honours it."""
    sys.path.insert(0, BATCH)
    import shutil
    from adapters import TransientError
    from generate import Generator
    src = os.path.join(f"{TMP}/runs/kill/videos", videos_in("kill")[0])

    class NoLookup:  # honours the key, can't look jobs up (like the mock and OpenAI-format APIs)
        def __init__(self, lose=1):
            self.jobs, self.sent, self.lose = {}, [], lose

        def submit(self, prompt, image=None, idempotency_key=None):
            self.sent.append(idempotency_key)
            if idempotency_key not in self.jobs:
                self.jobs[idempotency_key] = f"job-{len(self.jobs) + 1}"
            if self.lose:  # the API started the job, the answer never arrives
                self.lose -= 1
                raise TransientError("read timed out")
            return self.jobs[idempotency_key]

        def poll(self, job_id):
            return "completed", {}

        def failure_reason(self, body):
            return ""

        def download(self, job_id, body, dest):
            shutil.copy(src, dest)

    class Lookup(NoLookup):  # can look jobs up by key (like Kling's external_task_id)
        def lookup(self, key):
            return self.jobs.get(key)

    tasks = [{"prompt": "p", "sample": 0, "file": "p-0.mp4", "image": None}]
    cfg = {"concurrency": 1, "poll_interval_s": 0.1}
    for name, a in (("lost-lookup", Lookup()), ("lost-key", NoLookup())):
        gen = Generator(f"{TMP}/runs/{name}", a, tasks, cfg, name, log=lambda m: None)
        gen._backoff = lambda attempt, retry_after: 0.1
        gen.run()
        done = final_states(name)["p-0.mp4"]["event"] == "completed"
        if name == "lost-lookup":
            check(done and len(a.jobs) == 1 and len(a.sent) == 1, "a lost answer: the retry finds the job by its key")
        else:
            check(done and len(a.jobs) == 1 and len(a.sent) == 2 and a.sent[0] == a.sent[1],
                  "without lookup, the retry sends the same key")
    # killed between sending and recording the answer: the manifest ends with "submitting"
    d = f"{TMP}/runs/lost-kill"
    os.makedirs(d, exist_ok=True)
    a = Lookup(lose=0)
    a.jobs["t2vb-killed"] = "job-old"
    with open(f"{d}/manifest.jsonl", "w") as f:
        f.write(json.dumps({"t": 1, "file": "p-0.mp4", "event": "submitting", "key": "t2vb-killed"}) + "\n")
    Generator(d, a, tasks, cfg, "lost-kill", log=lambda m: None).run()
    st = final_states("lost-kill")["p-0.mp4"]
    check(st["event"] == "completed" and st["job_id"] == "job-old" and not a.sent,
          "after a kill mid-submit, the rerun finds the job by its key instead of submitting again")


def check_review_fixes():
    """Fixes from the review of #47-#49: a paid job never turns into a failed one, a cut-off manifest line loses
    nothing, nothing is submitted after a stop, a present video keeps its job id, requeues are capped, and a refused
    submit is looked up by its key before it counts as failed."""
    sys.path.insert(0, BATCH)
    import shutil
    import threading
    import generate
    from adapters import TerminalError
    from generate import Generator
    src = os.path.join(f"{TMP}/runs/kill/videos", videos_in("kill")[0])
    tasks = [{"prompt": "p", "sample": 0, "file": "p-0.mp4", "image": None}]
    cfg = {"concurrency": 1, "poll_interval_s": 0.05}
    quiet = lambda m: None  # noqa: E731

    class A:
        def __init__(self, poll="completed", submit_error=None, lookups=()):
            self.poll_state, self.submit_error, self.lookups, self.submits = poll, submit_error, list(lookups), []

        def submit(self, prompt, image=None, idempotency_key=None):
            self.submits.append(idempotency_key)
            if self.submit_error:
                raise TerminalError(self.submit_error)
            return f"job-{len(self.submits)}"

        def lookup(self, key):
            return self.lookups.pop(0) if self.lookups else None

        def poll(self, job_id):
            return (self.poll_state, {"message": "parallel task over resource pack limit"})

        def requeue(self, body):
            return True

        def failure_reason(self, body):
            return "expired"

        def download(self, job_id, body, dest):
            shutil.copy(src, dest)

    def run_dir(name, *events):
        d = f"{TMP}/runs/{name}"
        os.makedirs(d, exist_ok=True)
        with open(f"{d}/manifest.jsonl", "w") as f:
            f.write("".join(json.dumps({"t": 1, "file": "p-0.mp4", **e}) + "\n" for e in events))
        return d

    # 1. a generated video whose job now polls as failed stays download_error, also under --retry-failed
    d = run_dir("rf-gen", {"event": "generated", "job_id": "J"})
    a = A(poll="failed")
    for retry in (False, True):
        g = Generator(d, a, tasks, cfg, "x", retry_failed=retry, log=quiet)
        g._backoff = lambda attempt, retry_after: 0.01
        g.run()
    st = final_states("rf-gen")["p-0.mp4"]
    check(st["event"] == "download_error" and st["job_id"] == "J" and not a.submits,
          "a paid job that later polls as failed is kept as download_error, --retry-failed does not pay again")

    # 2. a line cut off by a crash does not swallow the next event
    d = run_dir("rf-cut", {"event": "submitted", "job_id": "J"})
    open(f"{d}/manifest.jsonl", "a").write('{"t": 2, "file": "p-0.mp4", "event": "gen')
    Generator(d, A(), tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-cut")["p-0.mp4"]
    check(st["event"] == "completed" and st.get("job_id") == "J", "after a cut-off manifest line the new events are kept")

    # 3. stopped while waiting out a backoff: no submit
    d = run_dir("rf-stop")
    a = A()
    g = Generator(d, a, tasks, cfg, "x", log=quiet)
    g.pause_until = time.time() + 1.0
    threading.Timer(0.2, g.stop.set).start()
    g.run()
    check(not a.submits, "a stop during a backoff submits nothing more")

    # 4. a present video keeps its job id, so deleting it later means a download, not a new job
    d = run_dir("rf-keep", {"event": "generated", "job_id": "J", "url": "u"})
    os.makedirs(f"{d}/videos", exist_ok=True)
    shutil.copy(src, f"{d}/videos/p-0.mp4")
    Generator(d, A(), tasks, cfg, "x", log=quiet).reconcile()
    os.remove(f"{d}/videos/p-0.mp4")
    a = A()
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    check(final_states("rf-keep")["p-0.mp4"]["event"] == "completed" and not a.submits,
          "a video marked present keeps its job id: deleted later, it is downloaded again, not paid again")

    # 5. a job refused over the concurrency limit again and again is given up after MAX_REQUEUES
    old_max, generate.MAX_REQUEUES = generate.MAX_REQUEUES, 3
    try:
        d = run_dir("rf-cap")
        a = A(poll="failed")
        g = Generator(d, a, tasks, cfg, "x", log=quiet)
        g._backoff = lambda attempt, retry_after: 0.01
        g.run()
        check(len(a.submits) == 3 and final_states("rf-cap")["p-0.mp4"]["event"] == "error", "requeues are capped")
    finally:
        generate.MAX_REQUEUES = old_max

    # 6. a resubmit with the same key that is refused: look the job up again; not found -> error with the key
    d = run_dir("rf-dup", {"event": "submitting", "key": "K"})
    a = A(submit_error="duplicate external_task_id", lookups=[None, "J"])
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-dup")["p-0.mp4"]
    check(st["event"] == "completed" and st["job_id"] == "J" and a.submits == ["K"],
          "a refused resubmit finds the job by its key")
    d = run_dir("rf-dup2", {"event": "submitting", "key": "K"})
    a = A(submit_error="duplicate external_task_id")
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-dup2")["p-0.mp4"]
    check(st["event"] == "error" and st.get("key") == "K", "a refused resubmit that can't be found stays error with its key")

    # 6b. a rejection after a 429 is a plain rejection (the 429 means the API took nothing): failed, not error
    from adapters import TransientError

    class After429(A):
        def submit(self, prompt, image=None, idempotency_key=None):
            self.submits.append(idempotency_key)
            if len(self.submits) == 1:
                raise TransientError("HTTP 429", rate_limited=True)
            raise TerminalError("content policy")
    d = run_dir("rf-429")
    g = Generator(d, After429(), tasks, cfg, "x", log=quiet)
    g._backoff = lambda attempt, retry_after: 0.01
    g.run()
    check(final_states("rf-429")["p-0.mp4"]["event"] == "failed", "a rejection after a 429 is failed, not error")
    # 6c. refused again and again with the same key (across runs): failed after MAX_REFUSALS
    d = run_dir("rf-refuse", {"event": "submitting", "key": "K"})
    events = []
    for _ in range(generate.MAX_REFUSALS):
        Generator(d, A(submit_error="duplicate external_task_id"), tasks, cfg, "x", log=quiet).run()
        events.append(final_states("rf-refuse")["p-0.mp4"]["event"])
    check(events == ["error"] * (generate.MAX_REFUSALS - 1) + ["failed"],
          f"a key refused {generate.MAX_REFUSALS} times is failed ({events})")
    # 2b. a line cut in the middle of a UTF-8 character
    d = run_dir("rf-utf8", {"event": "submitted", "job_id": "J"})
    open(f"{d}/manifest.jsonl", "ab").write('{"t": 2, "file": "p-0.mp4", "reason": "失败'.encode()[:-1])
    Generator(d, A(), tasks, cfg, "x", log=quiet).run()
    check(final_states("rf-utf8")["p-0.mp4"]["event"] == "completed", "a manifest cut inside a UTF-8 character loads")

    # 8. a completed video whose file disappears during the run is downloaded again, not paid for again
    d = run_dir("rf-gone", {"event": "completed", "job_id": "J", "url": "u"})
    a = A()
    Generator(d, a, tasks, cfg, "x", log=quiet).run_task(tasks[0])  # no reconcile: the file went away mid-run
    check(final_states("rf-gone")["p-0.mp4"]["event"] == "completed" and not a.submits,
          "a video deleted during the run is downloaded again from its job id")
    # 9. asking about a live job fails with a 4xx: error with the job id (polled again), not failed
    class PollBroken(A):
        def poll(self, job_id):
            raise TerminalError("HTTP 404: <html>gateway</html>")
    d = run_dir("rf-poll", {"event": "submitted", "job_id": "J"})
    a = PollBroken()
    Generator(d, a, tasks, cfg, "x", retry_failed=True, log=quiet).run()
    st = final_states("rf-poll")["p-0.mp4"]
    check(st["event"] == "error" and st["job_id"] == "J" and not a.submits,
          "a poll error on a live job keeps it resumable, --retry-failed does not pay again")
    # 10. a generated job that times out polling stays download_error
    class Pending(A):
        def poll(self, job_id):
            return "pending", {}
    d = run_dir("rf-tmo", {"event": "download_error", "job_id": "J"})
    Generator(d, Pending(), tasks, {**cfg, "job_timeout_s": 0.2}, "x", log=quiet).run()
    check(final_states("rf-tmo")["p-0.mp4"]["event"] == "download_error", "a generated job that times out stays download_error")
    # 11. --resubmit-lost whose submit never got through: the next run without it keeps the paid job
    from adapters import FatalError

    class Broke(A):
        def submit(self, prompt, image=None, idempotency_key=None):
            self.submits.append(idempotency_key)
            raise FatalError("HTTP 429: balance not enough")
    d = run_dir("rf-lost", {"event": "download_error", "job_id": "J"})
    Generator(d, Broke(), tasks, cfg, "x", resubmit_lost=True, log=quiet).run()
    check(final_states("rf-lost")["p-0.mp4"].get("prev_job_id") == "J", "a --resubmit-lost attempt remembers the old job")
    a = A()
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-lost")["p-0.mp4"]
    check(st["event"] == "completed" and st.get("job_id") == "J" and not a.submits,
          "the next run without --resubmit-lost downloads the old job instead of paying")
    # 12. a lost answer: the key is looked up again (lookup_settle_s) before the job is sent again
    a = A(lookups=[None, None, "J"])
    a.cfg = {"lookup_settle_s": 0.05}
    d = run_dir("rf-settle", {"event": "submitting", "key": "K"})
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-settle")["p-0.mp4"]
    check(st["event"] == "completed" and st["job_id"] == "J" and not a.submits, "a just-created job is found after a short wait")

    # 13. stopped while waiting to look a key up again: nothing is sent
    a = A(lookups=[None, None, None, None])
    a.cfg = {"lookup_settle_s": 0.5}
    d = run_dir("rf-settle-stop", {"event": "submitting", "key": "K"})
    g = Generator(d, a, tasks, cfg, "x", log=quiet)
    threading.Timer(0.2, g.stop.set).start()
    g.run()
    check(not a.submits, "a stop during the wait before a resend sends nothing")
    # 14. a --resubmit-lost attempt that runs out of retries, or is rejected, keeps the paid job for a plain run
    from adapters import TransientError as TE

    class Flaky(A):
        def submit(self, prompt, image=None, idempotency_key=None):
            self.submits.append(idempotency_key)
            raise TE("read timed out")
    d = run_dir("rf-lost2", {"event": "download_error", "job_id": "J"})
    g = Generator(d, Flaky(), tasks, {**cfg, "max_retries": 1}, "x", resubmit_lost=True, log=quiet)
    g._backoff = lambda attempt, retry_after: 0.01
    g.run()
    check(final_states("rf-lost2")["p-0.mp4"].get("prev_job_id") == "J", "an exhausted --resubmit-lost attempt keeps the old job")
    a = A()
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-lost2")["p-0.mp4"]
    check(st["event"] == "completed" and st.get("job_id") == "J" and not a.submits,
          "and the next plain run downloads it instead of paying")
    d = run_dir("rf-lost3", {"event": "download_error", "job_id": "J"})
    Generator(d, A(submit_error="content policy"), tasks, cfg, "x", resubmit_lost=True, log=quiet).run()
    st = final_states("rf-lost3")["p-0.mp4"]
    check(st["event"] == "completed" and st["job_id"] == "J", "a rejected --resubmit-lost attempt goes back to the paid job")
    # 14b. the paths the second review found: given up after requeues, stopped mid-attempt, requeued in a plain run
    old_max, generate.MAX_REQUEUES = generate.MAX_REQUEUES, 2
    try:
        d = run_dir("rf-lost4", {"event": "download_error", "job_id": "J"})
        g = Generator(d, A(poll="failed"), tasks, cfg, "x", resubmit_lost=True, log=quiet)
        g._backoff = lambda attempt, retry_after: 0.01
        g.run()
        st = final_states("rf-lost4")["p-0.mp4"]
        check(st["event"] == "error" and st.get("prev_job_id") == "J", "an attempt given up after requeues keeps the old job")
        a = A()
        Generator(d, a, tasks, cfg, "x", log=quiet).run()
        st = final_states("rf-lost4")["p-0.mp4"]
        check(st["event"] == "completed" and st.get("job_id") == "J" and not a.submits,
              "and a plain run goes back to it instead of paying")
    finally:
        generate.MAX_REQUEUES = old_max
    class OnlyJ2Refused(A):
        def poll(self, job_id):
            return ("failed", {"message": "parallel task over resource pack limit"}) if job_id == "J2" \
                else ("completed", {})
    d = run_dir("rf-lost5", {"event": "submitted", "job_id": "J2", "prev_job_id": "J"})
    a = OnlyJ2Refused()  # the replacement is refused over the concurrency limit while a plain run follows it
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-lost5")["p-0.mp4"]
    check(not a.submits and st.get("job_id") == "J" and st["event"] == "completed",
          "a plain run following a replacement never submits one of its own (it downloads the paid one)")
    d = run_dir("rf-lost6", {"event": "requeued", "job_id": "J2", "prev_job_id": "J"})
    a = A(poll="completed")
    Generator(d, a, tasks, cfg, "x", resubmit_lost=True, log=quiet).run()
    sent = [json.loads(line) for line in open(f"{d}/manifest.jsonl") if '"submitting"' in line]
    check(len(a.submits) == 1 and sent and sent[-1].get("prev_job_id") == "J",
          "a second --resubmit-lost run still carries the old job")

    # 14d. a valid video that appears during the run (run_task without reconcile) is just marked completed
    d = run_dir("rf-appear", {"event": "submitted", "job_id": "J"})
    os.makedirs(f"{d}/videos", exist_ok=True)
    shutil.copy(src, f"{d}/videos/p-0.mp4")
    a = A()
    Generator(d, a, tasks, cfg, "x", log=quiet).run_task(tasks[0])
    st = final_states("rf-appear")["p-0.mp4"]
    check(st["event"] == "completed" and st.get("job_id") == "J" and not a.submits, "a video that appears mid-run is kept")

    # 14c. the old job is found in the history even when the last event doesn't carry it
    d = run_dir("rf-lost7", {"event": "download_error", "job_id": "J"}, {"event": "submitting", "key": "K", "prev_job_id": "J"},
                {"event": "submitted", "job_id": "J2", "key": "K"})
    a = OnlyJ2Refused()
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-lost7")["p-0.mp4"]
    check(not a.submits and st["event"] == "completed" and st["job_id"] == "J",
          "the paid job of an unfinished attempt is found in the history, and downloaded in the same run")

    # 15. a job the API keeps answering 4xx about becomes failed after 3 runs (then --retry-failed can decide)
    d = run_dir("rf-poll3", {"event": "submitted", "job_id": "J"})
    events = []
    for _ in range(3):
        Generator(d, PollBroken(), tasks, cfg, "x", log=quiet).run()
        events.append(final_states("rf-poll3")["p-0.mp4"]["event"])
    check(events == ["error", "error", "failed"], f"a job that can't be asked about fails after 3 runs ({events})")

    # 7. a first submit answered without a job id: found by its key, not failed
    d = run_dir("rf-noid")
    a = A(submit_error="no job id at 'data.id'", lookups=["J"])
    Generator(d, a, tasks, cfg, "x", log=quiet).run()
    st = final_states("rf-noid")["p-0.mp4"]
    check(st["event"] == "completed" and st["job_id"] == "J", "a submit answered without a job id is found by its key")


def check_rounds(common, port):
    """--rounds 1 generates only every prompt's first video; a later generate without it adds the rest. A resumed
    run keeps its own videos-per-prompt when --samples is not given."""
    write_model("serial", port, concurrency=1)  # round by round: every prompt's first video before any second one
    batch("generate", "--model", "serial", "--suite", "t2v", "--samples", "2", "--full-info", f"{TMP}/t2v.json",
          "--run", "order")
    sent = [json.loads(line)["file"] for line in open(f"{TMP}/runs/order/manifest.jsonl") if '"submitting"' in line]
    check(len(sent) == 6 and all(f.endswith("-0.mp4") for f in sent[:3]) and all(f.endswith("-1.mp4") for f in sent[3:]),
          f"videos are submitted round by round ({sent})")
    check(batch("generate", "--model", "mock", "--suite", "t2v", "--run", "kill", "--rounds", "0").returncode == 2,
          "--rounds 0 is refused")
    r = batch("generate", "--model", "mock", "--suite", "t2v", "--run", "kill")  # created with --samples 2
    check(r.returncode == 0 and "other options" not in r.stderr, "resuming without --samples keeps the run's count")
    before = stats(port)["creates"]
    r = batch("generate", *common, "--run", "rounds", "--rounds", "1")
    st = final_states("rounds")
    check(r.returncode == 0 and st and all(f.endswith("-0.mp4") for f in st), "--rounds 1 makes only the first videos")
    first = stats(port)["creates"] - before
    batch("generate", *common, "--run", "rounds")
    st = final_states("rounds")
    check(any(f.endswith("-1.mp4") for f in st) and stats(port)["creates"] - before == 2 * first,
          "the next generate adds the second round, nothing twice")


def check_confirm_cost(port):
    """A new run that would cost more than CONFIRM_COST needs --yes even with few videos, and leaves nothing behind."""
    write_model("priced", port, price_per_video=50)  # 6 videos x 50 = 300
    args = ["--model", "priced", "--suite", "t2v", "--samples", "2", "--full-info", f"{TMP}/t2v.json", "--run", "priced"]
    r = batch("generate", *args)
    check(r.returncode == 2 and "--yes" in r.stderr and not os.path.exists(f"{TMP}/runs/priced"),
          "more than 200 to pay without --yes is refused, nothing written")
    check(batch("generate", *args, "--yes").returncode == 0, "with --yes it runs")


def check_one_generate_per_run(common):
    """A second generate on a run that is already generating exits (code 5) instead of submitting the same videos."""
    import fcntl
    lines = sum(1 for _ in open(f"{TMP}/runs/kill/manifest.jsonl"))
    lock = open(f"{TMP}/runs/kill/.generate.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r = batch("generate", *common, "--run", "kill")
        check(r.returncode == 5 and "already running" in r.stderr, "a second generate on the same run is refused")
        check(sum(1 for _ in open(f"{TMP}/runs/kill/manifest.jsonl")) == lines, "and writes nothing")
    finally:
        lock.close()
    check(batch("generate", *common, "--run", "kill").returncode == 0, "it runs once the first one is gone")


def main():
    write_suite()
    mock, port = start_mock()
    try:
        write_model("mock", port)
        common = ["--model", "mock", "--suite", "t2v", "--samples", "2", "--full-info", f"{TMP}/t2v.json"]

        # killed mid-run, then resumed
        p = batch("generate", *common, "--run", "kill", background=True)
        manifest = f"{TMP}/runs/kill/manifest.jsonl"
        for _ in range(100):
            if os.path.exists(manifest) and '"submitted"' in open(manifest).read():
                break
            time.sleep(0.1)
        p.send_signal(signal.SIGKILL)
        p.wait()
        r = batch("generate", *common, "--run", "kill")
        last = final_states("kill")
        check(sum(e["event"] == "completed" for e in last.values()) == 4, "resumed run completes the 4 valid videos")
        check(sum(e["event"] == "failed" for e in last.values()) == 2, "the rejected prompt's 2 videos are failed")
        check(max(stats(port)["repeated"].values() or [1]) <= 2 and stats(port)["creates"] == 6,
              "no video was submitted twice across the kill (6 creates for 6 tasks)")
        check(not any(f.endswith(".part") for f in os.listdir(f"{TMP}/runs/kill/videos")), "no .part files left")

        before = stats(port)["creates"]
        batch("generate", *common, "--run", "kill")
        check(stats(port)["creates"] == before, "rerunning a finished run submits nothing (failed ones included)")

        # a STOP file (what `t2v-batch stop` and the web UI do) ends generation with exit code 4, so `run` won't
        # go on to evaluate a half-generated run; the jobs in flight stay recorded
        write_model("slow", port, poll_interval_s=0.3, concurrency=2)
        p = batch("generate", "--model", "slow", "--suite", "t2v", "--samples", "3", "--full-info", f"{TMP}/t2v.json",
                  "--run", "stop", background=True)
        manifest = f"{TMP}/runs/stop/manifest.jsonl"
        for _ in range(100):
            if os.path.exists(manifest) and '"submitted"' in open(manifest).read():
                break
            time.sleep(0.1)
        open(f"{TMP}/runs/stop/STOP", "w").close()
        rc = p.wait(timeout=60)
        last = final_states("stop")
        check(rc == 4, f"a STOP file ends generation with exit code 4 (got {rc})")
        finished = sum(e["event"] in ("completed", "failed") for e in last.values())
        check(finished < 9 and any(e["event"] == "submitted" and e.get("job_id") for e in last.values()),
              f"the stopped run is unfinished ({finished}/9) and its in-flight jobs are recorded")

        # wrong key: stop the run, mark nothing failed
        write_model("badkey", port, key_env="BAD_KEY")
        r = batch("generate", "--model", "badkey", "--suite", "t2v", "--samples", "1", "--full-info",
                  f"{TMP}/t2v.json", "--run", "badkey", env_extra={"BAD_KEY": "wrong"})
        check(r.returncode == 3 and "401" in r.stdout, "a wrong key stops the run with exit code 3")
        m = f"{TMP}/runs/badkey/manifest.jsonl"
        check(not os.path.exists(m) or '"failed"' not in open(m).read(), "a wrong key marks no task failed")

        # I2V, multipart upload
        r = batch("generate", "--model", "mock", "--suite", "i2v", "--samples", "2", "--full-info", f"{TMP}/i2v.json",
                  "--run", "i2v")
        check(len([f for f in os.listdir(f"{TMP}/runs/i2v/videos") if f.endswith(".mp4")]) == 2,
              "I2V with a multipart image upload produces 2 videos")

        check_downloads(port)
        check_job_id_kept()
        check_requeue()
        check_lost_answer()
        check_review_fixes()
        check_one_generate_per_run(common)
        check_rounds(common, port)
        check_confirm_cost(port)
    finally:
        mock.terminate()

    # JSON body + data URL image + download from a result URL
    mock, port = start_mock("--result-url")
    try:
        write_model("json", port, request_format="json", result_url_field="video_url",
                    i2v={"seconds": "4", "size": "640x360", "image_mode": "data_url"})
        for suite in ("t2v", "i2v"):
            r = batch("generate", "--model", "json", "--suite", suite, "--samples", "1",
                      "--full-info", f"{TMP}/{suite}.json", "--run", f"json-{suite}")
            n = len([f for f in os.listdir(f"{TMP}/runs/json-{suite}/videos") if f.endswith(".mp4")])
            check(n == (2 if suite == "t2v" else 1), f"{suite.upper()} with JSON + data URL + result URL works")
    finally:
        mock.terminate()

    # the confirmation guard: refuse a big run without --yes (real VBench list needed for the count, so fake one)
    big = [{"prompt_en": f"prompt {i}", "dimension": ["scene"]} for i in range(250)]
    json.dump(big, open(f"{TMP}/big.json", "w"))
    write_model("mock", 9)  # nothing listens there; the guard must refuse before any request
    r = batch("generate", "--model", "mock", "--suite", "t2v", "--samples", "1", "--full-info", f"{TMP}/big.json",
              "--run", "big")
    check(r.returncode == 2 and "--yes" in r.stderr, "more than 200 new videos without --yes is refused")
    print("all checks passed")


if __name__ == "__main__":
    main()
