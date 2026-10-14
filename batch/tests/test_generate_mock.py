"""End-to-end test of batch generation against the mock API (no GPU, no VBench install needed).

  python batch/tests/test_generate_mock.py

Checks the rules that protect money: a killed run resumes recorded jobs instead of resubmitting, a finished
run submits nothing, a rejected prompt is recorded once, a wrong key stops the run, rate limits are waited out,
and both request formats (multipart upload, JSON + data URL + result URL) work for T2V and I2V.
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
    for line in open(f"{TMP}/runs/{run}/manifest.jsonl"):
        e = json.loads(line)
        last[e["file"]] = e
    return last


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        raise SystemExit(1)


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
