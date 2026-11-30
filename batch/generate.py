"""Generate the videos of a run through a video API. Interrupting and rerunning is always safe.

Rules that keep a rerun from paying twice:
- a valid `{prompt}-{i}.mp4` already in videos/ is never generated again;
- the job id goes into manifest.jsonl right after the job is submitted, and a rerun resumes polling recorded
  jobs instead of submitting new ones (also after a poll timeout or an unexpected error);
- once a task has a job id, nothing submits it again unless asked to (retry_failed for jobs the API failed,
  resubmit_lost for videos that were generated but can no longer be downloaded);
- terminal failures (rejected prompt, failed job) are recorded once and not resubmitted unless retry_failed;
- only network errors, 429 and 5xx are retried, with backoff (Retry-After honoured, shared by all workers);
- 401/402/403 (key, balance, permission) stop the whole run instead of failing every task.

Rules that keep a paid video:
- when the API reports a job finished, its job id and result URL go into the manifest ("generated") before the
  download starts;
- a failed download is never a failed job: the task stays "download_error" with its job id, and the next run asks
  the API again (a fresh URL) and downloads it; after max_download_failures failed downloads in a row the run
  stops, so no more videos are paid for until downloading works;
- downloads go to `.part`, are opened with OpenCV, and only then renamed into place; bytes that OpenCV can't read
  are kept in unreadable/ (outside videos/, which VBench lists) instead of being thrown away;
- a "completed" video whose file has gone missing is downloaded again from its job id, not regenerated.
A STOP file in the run directory makes the workers finish their current step and exit.
- before a job is submitted, a "submitting" event with a fresh random key goes into the manifest, and the key goes
  with the request (Idempotency-Key header, or e.g. Kling's options.external_task_id through the body template);
  when the answer is lost (timeout, kill, crash), the retry and the rerun first look the job up by that key
  (adapters with lookup()), and otherwise send the same key again, so an API that honours it returns the job it
  already has instead of starting (and billing) a second one. A new attempt (retry_failed, requeue) gets a new key.
Remaining gap: an API with neither a lookup by key nor idempotency can still get a lost submit twice.
"""
import json
import os
import random
import threading
import time
import uuid

import cv2

from adapters import FatalError, TerminalError, TransientError

GENERATED = ("generated", "download_error")  # the API finished the job; only the download is missing
RESUMABLE = ("submitted", "timeout", "error") + GENERATED  # job id recorded but no video yet
UNANSWERED = ("submitting", "error")  # with a key but no job id: sent, and the API may have the job


MAX_REQUEUES = 50  # a job refused as over the concurrency limit this many times in a row: give up until the rerun
MAX_REFUSALS = 3  # a resubmit with the same key refused this many times (across runs): a rejection, so failed


def new_key():
    return "t2vb-" + uuid.uuid4().hex[:24]


def job_of(st):
    """The job id and result URL of a state, to carry into a later event (so a deleted video is fetched, not re-paid)."""
    return {k: st[k] for k in ("job_id", "url") if st and st.get(k)}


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
        self.prev = {}  # file -> the paid job of an unfinished --resubmit-lost attempt, from anywhere in the history
        if os.path.exists(path) and os.path.getsize(path):  # a line a crash cut off must not swallow the next event
            with open(path, "rb+") as f:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    f.write(b"\n")
        if os.path.exists(path):
            for line in open(path, encoding="utf-8", errors="replace"):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue  # a line cut short by a crash
                self.state[e["file"]] = e
                self._track(e)

    def write(self, file, event, **fields):
        e = {"t": round(time.time(), 1), "file": file, "event": event, **fields}
        with self.lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self.state[file] = e
            self._track(e)
        return e

    def _track(self, e):
        if e.get("prev_job_id"):
            self.prev[e["file"]] = e["prev_job_id"]
        elif e.get("event") in ("generated", "completed", "download_error"):  # a video exists again: attempt over
            self.prev.pop(e.get("file"), None)


class Generator:
    def __init__(self, run_dir, adapter, tasks, cfg, run_id, retry_failed=False, log=print, resubmit_lost=False):
        self.run_dir, self.adapter, self.tasks, self.cfg, self.run_id = run_dir, adapter, tasks, cfg, run_id
        self.videos = os.path.join(run_dir, "videos")
        self.unreadable = os.path.join(run_dir, "unreadable")
        os.makedirs(self.videos, exist_ok=True)
        self.manifest = Manifest(os.path.join(run_dir, "manifest.jsonl"))
        self.retry_failed = retry_failed
        self.resubmit_lost = resubmit_lost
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
        self.download_retries = cfg.get("download_retries", 3)
        self.download_retry_s = cfg.get("download_retry_s", 5)
        self.max_download_failures = cfg.get("max_download_failures", 3)
        self.dl_streak = 0  # failed downloads in a row, over all workers
        self.dl_lock = threading.Lock()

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
        is downloaded again from its job id (generated again only when there is no job id)."""
        for t in self.tasks:
            st = self.manifest.state.get(t["file"])
            ok = check_video(os.path.join(self.videos, t["file"]))
            if ok and (not st or st["event"] != "completed"):
                self.manifest.write(t["file"], "completed", note="already present", **job_of(st))
            elif not ok and st and st["event"] == "completed":
                if st.get("job_id"):
                    self.manifest.write(t["file"], "generated", job_id=st["job_id"], url=st.get("url"),
                                        note="video file missing: download it again")
                else:
                    self.manifest.state.pop(t["file"])

    def _lost(self, st):
        """Generated but not downloaded, and the caller asked to pay for it again."""
        return bool(self.resubmit_lost and st and st["event"] in GENERATED)

    def plan(self):
        """How many tasks are done, failed before, in flight (job id recorded), and left to submit. to_download
        (part of in_flight) counts videos the API finished that still have to be downloaded: no new cost."""
        p = {"total": len(self.tasks), "done": 0, "failed": 0, "in_flight": 0, "to_submit": 0, "to_download": 0}
        for t in self.tasks:
            st = self.manifest.state.get(t["file"])
            if st and st["event"] == "completed":
                p["done"] += 1
            elif st and st["event"] == "failed" and not self.retry_failed:
                p["failed"] += 1
            elif self._lost(st):
                p["to_submit"] += 1
            elif st and st["event"] in RESUMABLE and st.get("job_id"):
                p["in_flight"] += 1
                p["to_download"] += st["event"] in GENERATED
            else:
                p["to_submit"] += 1
        return p

    # ---- one video
    def run_task(self, t):
        dest = os.path.join(self.videos, t["file"])
        if check_video(dest):
            st = self.manifest.state.get(t["file"])
            if (st or {}).get("event") != "completed":
                self.manifest.write(t["file"], "completed", note="already present", **job_of(st))
            return self._count("skipped")
        st = self.manifest.state.get(t["file"])
        if st and st["event"] == "failed" and not self.retry_failed:
            return self._count("skipped")
        # the paid job a --resubmit-lost attempt replaces, until the replacement has a video
        prev_job = (st or {}).get("prev_job_id") or self.manifest.prev.get(t["file"])

        def w(event, **fields):
            if prev_job and event not in ("generated", "completed", "download_error"):
                fields.setdefault("prev_job_id", prev_job)
            return self.manifest.write(t["file"], event, **fields)

        if prev_job and not self.resubmit_lost and not (st.get("job_id") and st["event"] in RESUMABLE) \
                and not (st.get("key") and st["event"] in UNANSWERED):
            # a --resubmit-lost attempt that never got a live job (requeued, refused, given up): a plain run goes
            # back to the video already paid for (a live new job is followed; a lost answer is looked up first)
            st = self.manifest.write(t["file"], "download_error", job_id=prev_job,
                                     note="a --resubmit-lost attempt was left unfinished: back to the paid job")
            prev_job = None
        if st and st["event"] == "completed" and st.get("job_id"):  # the file went missing during this run
            st = w("generated", job_id=st["job_id"], url=st.get("url"),
                                     note="video file missing: download it again")
        job_id = st.get("job_id") if st and st["event"] in RESUMABLE and not self._lost(st) else None
        was_generated = bool(job_id and st["event"] in GENERATED)
        key = st.get("key") if st and st["event"] in UNANSWERED and not st.get("job_id") else None
        maybe_sent = bool(key)  # the API may hold a job for this key (False after a 429: that request was refused)
        refusals = st.get("refusals", 0) if key else 0
        poll_errors = st.get("poll_errors", 0) if st and st["event"] == "error" and st.get("job_id") else 0
        attempt, requeues, t0 = 0, 0, time.time()
        while not self._stopping():
            try:
                self._wait_pause()
                if self._stopping():  # stopped while waiting out a backoff: don't submit (and pay for) another job
                    break
                if job_id is None:
                    if key:  # sent before but the answer was lost: the API may already have this job
                        job_id = self._lookup(key)
                        if not job_id and maybe_sent:  # just created jobs may not be listed yet: ask again first
                            job_id = self._settle(key)
                            if not job_id and self._stopping():  # stopped while waiting: send nothing
                                break
                        if job_id:
                            w("submitted", job_id=job_id, key=key, sample=t["sample"],
                                                note="found by its key")
                        elif prev_job and not self.resubmit_lost:  # never resent: keep the video already paid for
                            job_id, was_generated, key = prev_job, True, None
                            w("download_error", job_id=job_id, note="the --resubmit-lost attempt never reached the API")
                            prev_job = None
                            continue
                    else:
                        key = new_key()
                        lost = st.get("job_id") if st and st["event"] in GENERATED else None  # --resubmit-lost
                        prev_job = prev_job or lost
                        w("submitting", key=key)
                    if job_id is None:
                        try:
                            job_id = self.adapter.submit(t["prompt"], t.get("image"), idempotency_key=key)
                        except TerminalError as e:
                            # refused, or accepted without a usable answer: the job may exist all the same
                            job_id = self._lookup(key)
                            if not job_id:
                                refusals += 1
                                if maybe_sent and refusals < MAX_REFUSALS:  # likely a duplicate key: the job may exist
                                    w("error", key=key, refusals=refusals,
                                                        reason=f"resubmit with the same key refused: {e}"[:300])
                                    self.log(f"{t['file']}: resubmit with the same key refused, will look it up "
                                             f"again next run: {str(e)[:120]}")
                                    return self._count("interrupted")
                                raise  # a plain rejection (or refused again and again): failed, with its key
                        w("submitted", job_id=job_id, key=key, sample=t["sample"])
                        with self.pause_lock:
                            self._rl_waits = 0  # accepted again: the next 429 starts with a short wait
                    submitted_at = time.time()
                else:
                    submitted_at = st.get("t", time.time()) if st else time.time()
                status, body = self.adapter.poll(job_id)
                poll_errors = 0  # the API answered about this job
                while status == "pending":
                    if time.time() - submitted_at > self.job_timeout and time.time() - t0 > self.job_timeout:
                        # rerun polls it again; a job that made the video before stays one that only needs downloading
                        w("download_error" if was_generated else "timeout", job_id=job_id,
                                            reason="no answer from the API within job_timeout_s")
                        return self._count("interrupted")
                    self._sleep(self.poll_interval)
                    if self._stopping():
                        return self._count("interrupted")
                    self._wait_pause()
                    status, body = self.adapter.poll(job_id)
                if status == "failed":
                    reason = self.adapter.failure_reason(body)
                    if was_generated:  # this job made the video before; the API no longer hands it out
                        w("download_error", job_id=job_id,
                                            reason=f"the job now reports failed: {reason}"[:300])
                        return self._count("interrupted")
                    if self._requeue(body):  # never started (e.g. over the account's concurrency): nothing made or paid
                        if prev_job and not self.resubmit_lost:  # a plain run doesn't start a replacement of its own
                            st = w("download_error", job_id=prev_job, reason=f"the --resubmit-lost job was refused: {reason}"[:300])
                            job_id, was_generated, key, prev_job = st["job_id"], True, None, None  # fetch the paid video now
                            continue
                        requeues += 1
                        w("requeued", job_id=job_id, reason=reason)
                        job_id, st, key = None, None, None  # the next attempt gets a new key
                        maybe_sent, refusals = False, 0
                        if requeues >= MAX_REQUEUES:
                            w("error", reason=f"refused {requeues} times in a row: {reason}"[:300])
                            return self._count("interrupted")
                        self._sleep(self._backoff(min(self._rate_wait(), 6), None))
                        continue
                    if prev_job:  # the replacement failed at the API: the video already paid for is still there
                        st = w("download_error", job_id=prev_job, reason=f"the --resubmit-lost job failed: {reason}"[:300])
                        job_id, was_generated, key, prev_job = st["job_id"], True, None, None  # fetch the paid video now
                        continue
                    w("failed", job_id=job_id, reason=reason)
                    return self._count("new_failed")
                # paid for from here on: record it before anything else can go wrong
                w("generated", job_id=job_id, url=self._result_url(body))
                return self._fetch(t, job_id, body, dest, t0)
            except TransientError as e:
                if job_id is None and key and not getattr(e, "rate_limited", False):
                    maybe_sent = True  # a timeout or 5xx on submit: the API may have taken the job anyway
                if getattr(e, "rate_limited", False):  # 429 means wait, not broken: back off without using a retry
                    waits = self._rate_wait()
                    delay = self._backoff(min(waits, 6), e.retry_after)
                    if waits % 20 == 1:
                        self.log(f"rate limited ({waits} waits so far), backing off {delay:.0f}s")
                    continue
                attempt += 1
                if attempt > self.max_retries:
                    w("download_error" if was_generated else "error", job_id=job_id,
                                        reason=str(e)[:300],
                                        **({"key": key, "refusals": refusals} if key and not job_id else {}))
                    return self._count("interrupted")
                delay = self._backoff(attempt, e.retry_after)
                self.log(f"retry {attempt}/{self.max_retries} in {delay:.0f}s: {t['file']}: {str(e)[:120]}")
            except TerminalError as e:
                if was_generated:  # the API made this video but no longer hands it out: never a failed job
                    w("download_error", job_id=job_id, reason=str(e)[:500])
                    return self._count("interrupted")
                if job_id:  # the job exists (and may be billed); asking about it failed: poll it again next run
                    poll_errors += 1
                    if poll_errors >= MAX_REFUSALS and prev_job:  # give up on the replacement, keep the paid job
                        st = w("download_error", job_id=prev_job, reason=f"asking about the --resubmit-lost job failed: {e}"[:500])
                        job_id, was_generated, key, prev_job = st["job_id"], True, None, None  # fetch the paid video now
                        continue
                    if poll_errors >= MAX_REFUSALS:  # the API keeps refusing to talk about this job: give up on it
                        w("failed", job_id=job_id, poll_errors=poll_errors,
                                            reason=f"asking about the job failed {poll_errors} runs in a row: {e}"[:500])
                        return self._count("new_failed")
                    w("error", job_id=job_id, poll_errors=poll_errors, reason=str(e)[:500])
                    return self._count("interrupted")
                if prev_job:  # a --resubmit-lost attempt was rejected: the video already paid for is still there
                    st = w("download_error", job_id=prev_job, reason=f"the --resubmit-lost attempt was rejected: {e}"[:500])
                    job_id, was_generated, key, prev_job = st["job_id"], True, None, None  # fetch the paid video now
                    continue
                w("failed", job_id=job_id, reason=str(e)[:500],
                                    **({"key": key} if key and not job_id else {}))
                return self._count("new_failed")
            except FatalError as e:
                self.fatal = str(e)
                self.stop.set()
                if job_id:
                    w("download_error" if was_generated else "error", job_id=job_id,
                                        reason=str(e)[:300])
                return self._count("interrupted")
        return self._count("interrupted")

    def _rate_wait(self):
        """Count one more wait for the API (429 or a refused job); the backoff grows with it until a submit succeeds."""
        with self.pause_lock:
            self._rl_waits += 1
            return self._rl_waits

    def _settle(self, key):
        """Look a key up again a few times, lookup_settle_s apart, before its job is sent again."""
        wait = getattr(self.adapter, "cfg", {}).get("lookup_settle_s") or 0
        for _ in range(3 if wait else 0):
            self._sleep(wait)
            if self._stopping():
                return None
            job_id = self._lookup(key)
            if job_id:
                return job_id
        return None

    def _lookup(self, key):
        """The job id the API has for this key, or None (also for adapters that can't look jobs up by key)."""
        f = getattr(self.adapter, "lookup", None)
        return f(key) if f else None

    def _requeue(self, body):
        """The adapter says this failed job never started (it isn't billed), so submit it again instead of failing."""
        f = getattr(self.adapter, "requeue", None)  # custom adapters may not have it
        try:
            return bool(f and f(body))
        except Exception:
            return False

    def _result_url(self, body):
        get = getattr(self.adapter, "result_url", None)  # custom adapters may not have it
        try:
            return get(body) if get else None
        except Exception:
            return None

    def _fetch(self, t, job_id, body, dest, t0):
        """Download a video the API has finished. Its job id is already recorded ("generated"), so whatever goes wrong
        here it is never paid for again: the task becomes "download_error" and the next run downloads it."""
        part = dest + ".part"
        reason = "stopped"
        for attempt in range(self.download_retries + 1):
            if self._stopping():
                break
            try:
                if attempt:  # ask again for a fresh result URL, in case the old one expired
                    status, fresh = self.adapter.poll(job_id)
                    if status == "completed":
                        body = fresh
                self.adapter.download(job_id, body, part)
                info = check_video(part)
                if info:
                    os.replace(part, dest)
                    self.manifest.write(t["file"], "completed", job_id=job_id, url=self._result_url(body),
                                        frames=info[0], width=info[1], height=info[2], fps=info[3],
                                        bytes=os.path.getsize(dest), seconds=round(time.time() - t0, 1))
                    with self.dl_lock:
                        self.dl_streak = 0
                    return self._count("new_completed")
                reason = "downloaded file is not a readable video"
                if os.path.exists(part):
                    os.makedirs(self.unreadable, exist_ok=True)
                    keep = os.path.join(self.unreadable, t["file"])
                    os.replace(part, keep)
                    reason += f" (its {os.path.getsize(keep)} bytes are kept in {keep})"
            except FatalError as e:  # 401/403 on the download: stop the run, the job id stays recorded
                reason = f"download refused: {e}"
                self.fatal = f"{reason[:300]} (the generated videos' job ids are kept: rerun generate to download them)"
                self.stop.set()
                break
            except Exception as e:  # network trouble, an expired link (404), a transfer cut off halfway
                reason = f"{type(e).__name__}: {e}"
            if attempt < self.download_retries:
                delay = self.download_retry_s * 2 ** attempt
                self.log(f"download retry {attempt + 1}/{self.download_retries} in {delay:.0f}s: {t['file']}: "
                         f"{reason[:120]}")
                self._sleep(delay)
        if os.path.exists(part):
            os.remove(part)
        self.manifest.write(t["file"], "download_error", job_id=job_id, url=self._result_url(body), reason=reason[:300])
        if reason != "stopped":
            with self.dl_lock:
                self.dl_streak += 1
                streak = self.dl_streak
            self.log(f"download failed: {t['file']}: {reason[:200]} (job id kept, the next run downloads it)")
            if streak >= self.max_download_failures and not self.fatal:
                self.fatal = (f"{streak} downloads in a row failed (last: {reason[:200]}). Stopped so that no more videos "
                              f"are paid for until downloading works; the generated videos keep their job ids and the "
                              f"next generate downloads them without paying again")
                self.stop.set()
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
                except Exception as e:  # a bug in one task must not take the run down, nor lose its job id
                    st = self.manifest.state.get(t["file"]) or {}
                    jid = st.get("job_id") if st.get("event") in RESUMABLE else None
                    key = st.get("key") if not jid and st.get("event") in UNANSWERED else None
                    keep = {**({"key": key} if key else {}),
                            **({"prev_job_id": st["prev_job_id"]} if st.get("prev_job_id") else {})}
                    self.manifest.write(t["file"], "download_error" if st.get("event") in GENERATED else "error",
                                        job_id=jid, reason=f"{type(e).__name__}: {e}"[:300], **keep)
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
