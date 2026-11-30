"""Offline checks of the body templates, per-kind paths and fatal error codes, with the Kling 4.0 config."""
import base64
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from adapters import FatalError, TerminalError, TransientError  # noqa: E402
from adapters.openai_video import OpenAIVideo  # noqa: E402

CFG = json.load(open(os.path.join(os.path.dirname(HERE), "models.example", "kling-4.0.json")))


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.headers = status, body, {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


class Session:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def request(self, method, url, headers=None, **kw):
        self.calls.append((method, url, kw.get("json")))
        return self.resp


def client(resp):
    c = OpenAIVideo(CFG, "k")
    c._local.s = Session(resp)
    return c


def main():
    ok = Resp(200, {"code": 0, "data": {"id": "893605946402811985", "status": "submitted"}})
    c = client(ok)
    assert c.submit("a cat", idempotency_key="t2vb-abc") == "893605946402811985"
    method, url, body = c._local.s.calls[-1]
    assert url == "https://api-beijing.klingai.com/text-to-video/kling-4.0", url
    assert body == {"prompt": "a cat", "settings": {"resolution": "720p", "duration": 10, "aspect_ratio": "16:9"},
                    "options": {"external_task_id": "t2vb-abc"}}, body

    img = os.path.join(tempfile.mkdtemp(), "x.jpg")
    open(img, "wb").write(b"\xff\xd8 not really a jpeg")
    c.submit("a dog", image=img, idempotency_key="t2vb-def")
    _, url, body = c._local.s.calls[-1]
    assert body["options"] == {"external_task_id": "t2vb-def"}
    assert url.endswith("/image-to-video/kling-4.0"), url
    assert body["contents"] == [{"type": "prompt", "text": "a dog"},
                                {"type": "first_frame", "url": base64.b64encode(open(img, "rb").read()).decode()}]
    assert "model" not in body and "aspect_ratio" not in body["settings"]

    done = {"code": 0, "data": [{"id": "1", "status": "succeeded", "outputs": [{"type": "video", "url": "https://v/x.mp4"}],
                                 "usage": {"output_duration": "10"}}]}
    c = client(Resp(200, done))
    state, b = c.poll("1")
    assert state == "completed" and c.result_url(b) == "https://v/x.mp4"
    assert c._local.s.calls[-1][1] == "https://api-beijing.klingai.com/tasks?task_ids=1"
    failed = {"code": 0, "data": [{"id": "1", "status": "failed", "message": "触发内容安全策略"}]}
    state, b = client(Resp(200, failed)).poll("1")
    assert state == "failed" and "内容安全" in c.failure_reason(b)
    assert client(Resp(200, {"code": 0, "data": [{"id": "1", "status": "processing"}]})).poll("1")[0] == "pending"

    # a job is found by the key it was submitted with (a submit whose answer was lost is not paid twice)
    c = client(Resp(200, {"code": 0, "data": [{"id": "77", "status": "processing", "external_id": "t2vb-abc"}]}))
    assert c.lookup("t2vb-abc") == "77"
    assert c._local.s.calls[-1][1] == "https://api-beijing.klingai.com/tasks?external_task_ids=t2vb-abc"
    # observed 2026-11-30: an unknown external_task_ids (and an unknown task_ids) gets HTTP 200, code 0, data []
    assert client(Resp(200, {"code": 0, "message": "SUCCEED", "data": []})).lookup("t2vb-abc") is None
    for bad in (Resp(400, {"code": 1201, "message": "x"}), Resp(200, {"code": 5000, "data": None}),
                Resp(200, {"code": 0}), Resp(200, {"code": 5000, "data": []})):  # can't tell: an error to retry, never "not found" (that resends the job)
        try:
            client(bad).lookup("t2vb-abc")
            raise AssertionError(f"{bad.text} read as not found")
        except TransientError:
            pass
    assert client(ok).lookup(None) is None

    # a download cut short is not a video, even when OpenCV could open what arrived
    class Cut:
        status_code, headers = 200, {"Content-Type": "video/mp4", "Content-Length": "100"}

        def iter_content(self, n):
            yield b"x" * 30
    c = client(ok)
    c._request = lambda *a, **k: Cut()
    try:
        c.download("1", done, os.path.join(tempfile.mkdtemp(), "v.mp4"))
        raise AssertionError("a cut download passed")
    except TransientError:
        pass
    Cut.headers = {**Cut.headers, "Content-Encoding": "gzip"}  # the length counts compressed bytes: not comparable
    c.download("1", done, os.path.join(tempfile.mkdtemp(), "v.mp4"))

    # out of balance and pack used up come as 429 but must stop the run; concurrency and rate limits are waits
    for code, err in ((1101, FatalError), (1102, FatalError), (1103, FatalError), (1203, FatalError), (1303, TransientError),
                      (1302, TransientError)):
        status = {1103: 403, 1203: 404}.get(code, 429)
        try:
            client(Resp(status, {"code": code, "message": "x"})).submit("a cat")
            raise AssertionError(f"{code} did not raise")
        except err as e:
            assert type(e) is err, (code, type(e))
            if err is TransientError:
                assert e.rate_limited
    try:
        client(Resp(400, {"code": 1301, "message": "risk"})).submit("a cat")
        raise AssertionError("1301 did not raise")
    except TerminalError:
        pass
    try:  # an image placeholder with no image is a config mistake, not a request to send the literal text
        OpenAIVideo({**CFG, "t2v": CFG["i2v"]}, "k").submit("a cat")
        raise AssertionError("missing image did not raise")
    except TerminalError:
        pass
    print("kling adapter checks passed")


if __name__ == "__main__":
    main()
