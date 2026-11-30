"""A local stand-in for an OpenAI-format video API, for testing the batch pipeline without spending money.

  python mock_video_api.py --port 18080 [--key K] [--latency 3] [--max-active 8] [--fail-prompt TEXT ...]
                           [--fail-rate 0.1] [--result-url] [--replay-cache DIR]

POST /v1/videos (multipart or JSON) -> {id, status: queued}; GET /v1/videos/{id}; GET /v1/videos/{id}/content;
GET /v1/models (for the web UI's connection check).
Jobs complete after --latency seconds. More than --max-active unfinished jobs gets HTTP 429 with Retry-After.
Prompts containing a --fail-prompt string (or a --fail-rate share, chosen by hash) end as status "failed".
T2V videos come from --replay-cache (official VBench sampled videos, matched by prompt) when available, otherwise
a synthetic clip; I2V videos are a slow zoom into the input image. GET /mock/stats counts creates per prompt.
GET /mock/fault?content=404|garbage|drop|ok[&n=N] breaks the next N video downloads (all of them without N).
A create with an Idempotency-Key the mock has seen returns that job again and is not counted as a new create.
"""
import argparse
import base64
import collections
import email.parser
import email.policy
import glob
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import unicodedata
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

ARGS = None
JOBS = {}
KEYS = {}  # Idempotency-Key -> job id: a repeated create returns the job it already started, like APIs that honour it
LOCK = threading.Lock()
CREATES = collections.Counter()
REPLAY = {}
FAULT = {"mode": "ok", "left": 0}  # set by GET /mock/fault?content=404|garbage|drop|ok[&n=N]


def key(prompt):
    return unicodedata.normalize("NFC", prompt).casefold()


def index_replay(root):
    for path in glob.glob(os.path.join(root, "**", "*.mp4"), recursive=True):
        m = re.match(r"(.*)-(\d+)\.mp4$", os.path.basename(path))
        if m:
            REPLAY.setdefault(key(unicodedata.normalize("NFC", m.group(1))), []).append(path)


def parse_size(size):
    m = re.match(r"^(\d+)x(\d+)$", str(size or ""))
    w, h = (int(m.group(1)), int(m.group(2))) if m else (1280, 720)
    scale = min(1.0, 512 / max(w, h))  # keep test videos small
    return max(64, int(w * scale) // 2 * 2), max(64, int(h * scale) // 2 * 2)


def encode(frames, fps=8):
    h, w = frames[0].shape[:2]
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        path = tmp.name
    out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in frames:
        out.write(f)
    out.release()
    data = open(path, "rb").read()
    os.remove(path)
    return data


STILL = re.compile(r"\b(still|frozen|static|motionless|unmoving)\b", re.I)


def synthetic(prompt, w, h, n=16):
    seed = int(hashlib.md5(prompt.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    base = rng.integers(40, 200, size=3)
    yy, xx = np.mgrid[0:h, 0:w]
    still = bool(STILL.search(prompt))  # VBench's temporal_flickering prompts describe still scenes
    frames = []
    for i in range(n):
        i = 0 if still else i
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = (base + 30 * np.sin(xx[..., None] / w * 3 + i / 4)).clip(0, 255).astype(np.uint8)
        cx, cy = int(w * (0.2 + 0.6 * i / n)), int(h / 2 + h / 6 * np.sin(i / 3))
        cv2.circle(img, (cx, cy), max(8, h // 6), tuple(int(c) for c in (255 - base)), -1)
        cv2.putText(img, prompt[:28], (8, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        frames.append(img)
    return encode(frames)


def zoom(image_bytes, w, h, n=16):
    img = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("input image can't be decoded")
    ih, iw = img.shape[:2]
    frames = []
    for i in range(n):
        s = 1 + 0.12 * i / (n - 1)  # slow zoom in, slight drift right
        cw, ch = iw / s, ih / s
        x0 = (iw - cw) / 2 + 0.02 * iw * i / n
        crop = img[int((ih - ch) / 2):int((ih + ch) / 2), int(x0):int(min(iw, x0 + cw))]
        frames.append(cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA))
    return encode(frames)


def render(job):
    w, h = parse_size(job["size"])
    if job.get("image"):
        return zoom(job["image"], w, h)
    hits = REPLAY.get(key(job["prompt"]))
    if hits:
        return open(sorted(hits)[CREATES[job["prompt"]] % len(hits)], "rb").read()
    return synthetic(job["prompt"], w, h)


def decode_image(value):
    if isinstance(value, dict):
        value = value.get("image_url")
    if isinstance(value, bytes):
        return value
    if isinstance(value, str) and value.startswith("data:"):
        return base64.b64decode(value.split(",", 1)[1])
    return None


def public(job):
    elapsed = time.time() - job["created"]
    if job["prompt_fails"] and elapsed >= ARGS.latency:
        status = "failed"
    elif elapsed >= ARGS.latency:
        status = "completed"
    elif elapsed >= min(1.0, ARGS.latency / 3):
        status = "in_progress"
    else:
        status = "queued"
    body = {"id": job["id"], "object": "video", "status": status, "model": job["model"],
            "progress": 100 if status in ("completed", "failed") else int(100 * elapsed / max(ARGS.latency, 0.01)),
            "seconds": job["seconds"], "size": job["size"], "prompt": job["prompt"],
            "created_at": int(job["created"]), "completed_at": int(job["created"] + ARGS.latency) if status == "completed" else None,
            "error": {"code": "moderation_blocked", "message": "mock: this prompt is rejected"} if status == "failed" else None}
    if ARGS.result_url and status == "completed":
        body["video_url"] = f"http://127.0.0.1:{ARGS.port}/files/{job['id']}.mp4"
    return body


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", headers=None):
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _auth(self):
        if ARGS.key and self.headers.get("Authorization") != f"Bearer {ARGS.key}":
            self._send(401, {"error": {"message": "invalid api key", "type": "invalid_request_error"}})
            return False
        return True

    def _fields(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("application/json"):
            return json.loads(raw or b"{}")
        if ctype.startswith("multipart/form-data"):
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + raw)
            out = {}
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                payload = part.get_payload(decode=True)
                if part.get_filename():
                    out[name] = payload
                else:
                    text = payload.decode()
                    try:
                        out[name] = json.loads(text) if text[:1] in "{[" else text
                    except ValueError:
                        out[name] = text
            return out
        raise ValueError(f"unsupported Content-Type {ctype}")

    def do_POST(self):
        if not self._auth():
            return
        if self.path.rstrip("/") != "/v1/videos":
            return self._send(404, {"error": {"message": "not found"}})
        try:
            f = self._fields()
        except ValueError as e:
            return self._send(400, {"error": {"message": str(e)}})
        if not f.get("prompt"):
            return self._send(400, {"error": {"message": "prompt is required"}})
        with LOCK:
            active = sum(1 for j in JOBS.values() if time.time() - j["created"] < ARGS.latency)
            if active >= ARGS.max_active:
                return self._send(429, {"error": {"message": "too many concurrent jobs"}}, headers={"Retry-After": "2"})
            key = self.headers.get("Idempotency-Key")
            if key and key in KEYS:  # the same request again (its answer was lost): the job it already started
                return self._send(200, public(JOBS[KEYS[key]]))
            prompt = f["prompt"]
            h = int(hashlib.md5(prompt.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
            job = {"id": "video_" + uuid.uuid4().hex[:24], "prompt": prompt, "model": f.get("model", "mock-video"),
                   "seconds": str(f.get("seconds", "4")), "size": f.get("size", "1280x720"), "created": time.time(),
                   "image": decode_image(f.get("input_reference")),
                   "prompt_fails": any(s in prompt for s in ARGS.fail_prompt) or h < ARGS.fail_rate}
            CREATES[prompt] += 1
            JOBS[job["id"]] = job
            if key:
                KEYS[key] = job["id"]
        self._send(200, public(job))

    def do_GET(self):
        if self.path == "/mock/stats":
            dup = {p: c for p, c in CREATES.items() if c > 1}
            return self._send(200, {"creates": sum(CREATES.values()), "prompts": len(CREATES), "repeated": dup,
                                    "per_prompt": dict(CREATES)})
        m = re.match(r"^/mock/fault\?content=(ok|404|garbage|drop)(?:&n=(\d+))?$", self.path)
        if m:  # break the next n video downloads (all of them without n), for testing that paid videos are kept
            with LOCK:
                FAULT.update(mode=m.group(1), left=int(m.group(2)) if m.group(2) else -1)
            return self._send(200, dict(FAULT))
        m = re.match(r"^/files/(video_\w+)\.mp4$", self.path)
        if m:
            return self._content(m.group(1))
        if not self._auth():
            return
        if self.path.rstrip("/") == "/v1/models":
            return self._send(200, {"object": "list", "data": [{"id": "mock-video", "object": "model"}]})
        m = re.match(r"^/v1/videos/(video_\w+)(/content)?(\?.*)?$", self.path)
        if not m or m.group(1) not in JOBS:
            return self._send(404, {"error": {"message": "no such video"}})
        if m.group(2):
            return self._content(m.group(1))
        self._send(200, public(JOBS[m.group(1)]))

    def _content(self, job_id):
        job = JOBS.get(job_id)
        if not job or public(job)["status"] != "completed":
            return self._send(404, {"error": {"message": "video is not ready"}})
        with LOCK:
            if "video" not in job:
                job["video"] = render(job)
            mode = FAULT["mode"] if FAULT["left"] != 0 else "ok"
            if mode != "ok" and FAULT["left"] > 0:
                FAULT["left"] -= 1
        if mode == "404":  # an expired or hotlink-protected link
            return self._send(404, {"error": {"message": "mock fault: link expired"}})
        if mode == "garbage":  # bytes that are not a video
            return self._send(200, os.urandom(4096), "video/mp4")
        if mode == "drop":  # the transfer is cut off halfway
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(job["video"])))
            self.end_headers()
            self.wfile.write(job["video"][:len(job["video"]) // 3])
            self.wfile.flush()
            self.close_connection = True
            return
        self._send(200, job["video"], "video/mp4")


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--key", default=None)
    ap.add_argument("--latency", type=float, default=3.0)
    ap.add_argument("--max-active", type=int, default=8)
    ap.add_argument("--fail-prompt", action="append", default=[])
    ap.add_argument("--fail-rate", type=float, default=0.0)
    ap.add_argument("--result-url", action="store_true")
    ap.add_argument("--replay-cache", default=None)
    ARGS = ap.parse_args()
    if ARGS.replay_cache:
        index_replay(ARGS.replay_cache)
    print(f"mock video API on http://127.0.0.1:{ARGS.port}/v1 ({len(REPLAY)} replayable prompts)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", ARGS.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
