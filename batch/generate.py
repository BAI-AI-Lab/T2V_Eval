"""Generate the videos of a run through a video API. Interrupting and rerunning is always safe.

Rules that keep a rerun from paying twice:
- a valid `{prompt}-{i}.mp4` already in videos/ is never generated again;
- the job id goes into manifest.jsonl right after the job is submitted, and a rerun resumes polling recorded
  jobs instead of submitting new ones (also after a poll timeout);
- terminal failures (rejected prompt, failed job) are recorded once and not resubmitted unless retry_failed;
- only network errors, 429 and 5xx are retried, with backoff (Retry-After honoured, shared by all workers);
- 401/402/403 (key, balance, permission) stop the whole run instead of failing every task;
- downloads go to `.part`, are opened with OpenCV, and only then renamed into place.
A STOP file in the run directory makes the workers finish their current step and exit.
"""
import json
import os
import random
import threading
import time

import cv2

from adapters import FatalError, TerminalError, TransientError

RESUMABLE = ("submitted", "timeout", "error")  # job id recorded but no final outcome yet


def check_video(path):
    """(frames, width, height, fps) if OpenCV can read the file, else None."""
    if not os.path.exists(path) or os.path.getsize(path) < 1024:
        return None
    cap = cv2.VideoCapture(path)
    ok, _ = cap.read()
    info = (int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)), round(cap.get(cv2.CAP_PROP_FPS) or 0, 2))
    cap.release()
    return info if ok and info[0] > 0 else None


class Manifest:
    """Append-only event log; the last event of a file is its state."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.state = {}
        if os.path.exists(path):
            for line in open(path, encoding="utf-8"):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue  # a line cut short by a crash
                self.state[e["file"]] = e

    def write(self, file, event, **fields):
        e = {"t": round(time.time(), 1), "file": file, "event": event, **fields}
        with self.lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self.state[file] = e
        return e


class Generator:
    def __init__(self, run_dir, adapter, tasks, cfg, run_id, retry_failed=False, log=print):
        self.run_dir, self.adapter, self.tasks, self.cfg, self.run_id = run_dir, adapter, tasks, cfg, run_id
        self.videos = os.path.join(run_dir, "videos")
        os.makedirs(self.videos, exist_ok=True)
        self.manifest = Manifest(os.path.join(run_dir, "manifest.jsonl"))
        self.retry_failed = retry_failed
        self.log = log
        self.stop = threading.Event()
        self.fatal = None
        self.pause_until = 0.0
        self.pause_lock = threading.Lock()
        self._rl_waits = 0
        # what this session did; plan() gives the totals from the manifest
        self.counts = {"new_completed": 0, "new_failed": 0, "skipped": 0, "interrupted": 0}
        self.count_lock = threading.Lock()
        self.started = time.time()
        self.poll_interval = cfg.get("poll_interval_s", 10)
        self.job_timeout = cfg.get("job_timeout_s", 1800)
        self.max_retries = cfg.get("max_retries", 8)

    # ---- bookkeeping
    def _count(self, key):
        with self.count_lock:
            self.counts[key] += 1

    def _stopping(self):
        if os.path.exists(os.path.join(self.run_dir, "STOP")):
            self.stop.set()
        return self.stop.is_set()

    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end and not self._stopping():
            time.sleep(min(1.0, end - time.time()))

    def _wait_pause(self):
        while time.time() < self.pause_until and not self._stopping():
            time.sleep(0.5)

    def _backoff(self, attempt, retry_after):
        delay = retry_after if retry_after else min(300, 5 * 2 ** attempt) * (0.5 + random.random() / 2)
        with self.pause_lock:  # a 429 slows every worker down, not just the one that hit it
            self.pause_until = max(self.pause_until, time.time() + delay)
        return delay

    def reconcile(self):
        """Once per run: trust files over the log. A valid video counts as done; a "completed" whose file is gone
        is generated again."""
        for t in self.tasks:
            st = self.manifest.state.get(t["file"])
            ok = check_video(os.path.join(self.videos, t["file"]))
            if ok and (not st or st["event"] != "completed"):
                self.manifest.write(t["file"], "completed", note="already present")
            elif not ok and st and st["event"] == "completed":
                self.manifest.state.pop(t["file"])

    def plan(self):
        """How many tasks are done, failed before, in flight (job id recorded), and left to submit."""
        p = {"total": len(self.tasks), "done": 0, "failed": 0, "in_flight": 0, "to_submit": 0}
        for t in self.tasks:
            st = self.manifest.state.get(t["file"])
            if st and st["event"] == "completed":
                p["done"] += 1
            elif st and st["event"] == "failed" and not self.retry_failed:
                p["failed"] += 1
            elif st and st["event"] in RESUMABLE and st.get("job_id"):
                p["in_flight"] += 1
            else:
                p["to_submit"] += 1
        return p

    # ---- one video
    def run_task(self, t):
        dest = os.path.join(self.videos, t["file"])
        if check_video(dest):
            if self.manifest.state.get(t["file"], {}).get("event") != "completed":
                self.manifest.write(t["file"], "completed", note="already present")
            return self._count("skipped")
        st = self.manifest.state.get(t["file"])
        if st and st["event"] == "failed" and not self.retry_failed:
            return self._count("skipped")
        job_id = st.get("job_id") if st and st["event"] in RESUMABLE else None
        attempt, t0 = 0, time.time()
        while not self._stopping():
            try:
                self._wait_pause()
                if job_id is None:
                    job_id = self.adapter.submit(t["prompt"], t.get("image"),
                                                 idempotency_key=f"{self.run_id}/{t['file']}")
                    self.manifest.write(t["file"], "submitted", job_id=job_id, sample=t["sample"])
                    submitted_at = time.time()
                else:
                    submitted_at = st.get("t", time.time()) if st else time.time()
                status, body = self.adapter.poll(job_id)
                while status == "pending":
                    if time.time() - submitted_at > self.job_timeout and time.time() - t0 > self.job_timeout:
                        self.manifest.write(t["file"], "timeout", job_id=job_id)  # rerun polls it again
                        return self._count("interrupted")
                    self._sleep(self.poll_interval)
                    if self._stopping():
                        return self._count("interrupted")
                    self._wait_pause()
                    status, body = self.adapter.poll(job_id)
                if status == "failed":
                    self.manifest.write(t["file"], "failed", job_id=job_id, reason=self.adapter.failure_reason(body))
                    return self._count("new_failed")
                part = dest + ".part"
                self.adapter.download(job_id, body, part)
                info = check_video(part)
                if not info:
                    raise TransientError("downloaded file is not a readable video")
                os.replace(part, dest)
                self.manifest.write(t["file"], "completed", job_id=job_id, frames=info[0], width=info[1],
                                    height=info[2], fps=info[3], bytes=os.path.getsize(dest),
                                    seconds=round(time.time() - t0, 1))
                return self._count("new_completed")
            except TransientError as e:
                if getattr(e, "rate_limited", False):  # 429 means wait, not broken: back off without using a retry
                    self._rl_waits += 1
                    waits = self._rl_waits
                    delay = self._backoff(min(waits, 6), e.retry_after)
                    if waits % 20 == 1:
                        self.log(f"rate limited ({waits} waits so far), backing off {delay:.0f}s")
                    continue
                attempt += 1
                if attempt > self.max_retries:
                    self.manifest.write(t["file"], "error", job_id=job_id, reason=str(e)[:300])
                    return self._count("interrupted")
                delay = self._backoff(attempt, e.retry_after)
                self.log(f"retry {attempt}/{self.max_retries} in {delay:.0f}s: {t['file']}: {str(e)[:120]}")
            except TerminalError as e:
                self.manifest.write(t["file"], "failed", job_id=job_id, reason=str(e)[:500])
                return self._count("new_failed")
            except FatalError as e:
                self.fatal = str(e)
                self.stop.set()
                if job_id:
                    self.manifest.write(t["file"], "error", job_id=job_id, reason=str(e)[:300])
                return self._count("interrupted")
        return self._count("interrupted")

    # ---- the whole run
    def status(self):
        p = self.plan()
        elapsed = time.time() - self.started
        done_now = self.counts["new_completed"]
        rate = done_now / elapsed if elapsed > 0 and done_now else None
        left = p["in_flight"] + p["to_submit"]
        price = self.cfg.get("price_per_video")
        return {**p, **self.counts, "elapsed_s": round(elapsed), "videos_per_hour": round(rate * 3600, 1) if rate else None,
                "eta_s": round(left / rate) if rate else None, "stopping": self.stop.is_set(), "fatal": self.fatal,
                "spent_estimate": round(done_now * price, 2) if price is not None else None, "updated": time.time()}

    def _write_status(self, final=False):
        s = self.status()
        s["running"] = not final
        tmp = os.path.join(self.run_dir, "generate_status.json.tmp")
        json.dump(s, open(tmp, "w"), indent=1)
        os.replace(tmp, os.path.join(self.run_dir, "generate_status.json"))
        return s

    def run(self):
        self.reconcile()
        queue = list(self.tasks)
        lock = threading.Lock()

        def worker():
            while not self._stopping():
                with lock:
                    if not queue:
                        return
                    t = queue.pop(0)
                try:
                    self.run_task(t)
                except Exception as e:  # a bug in one task must not take the run down
                    self.manifest.write(t["file"], "error", reason=f"{type(e).__name__}: {e}"[:300])
                    self.log(f"unexpected error on {t['file']}: {type(e).__name__}: {e}")

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(self.cfg.get("concurrency", 2))]
        for th in threads:
            th.start()
        last = 0
        while any(th.is_alive() for th in threads):
            time.sleep(1)
            if time.time() - last > 5:
                s = self._write_status()
                last = time.time()
                self.log(f"done {s['done']}/{s['total']}  failed {s['failed']}  "
                         f"in flight {s['in_flight']}  left {s['to_submit']}")
        return self._write_status(final=True)
