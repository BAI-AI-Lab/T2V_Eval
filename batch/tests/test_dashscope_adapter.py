"""Offline checks of the DashScope-style config (happywan-prime): the async header goes on submit only, nested
output.* fields, upper-case statuses, the first_frame media body."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from adapters.openai_video import OpenAIVideo  # noqa: E402

CFG = json.load(open(os.path.join(os.path.dirname(HERE), "models.example", "happywan-prime.json")))


class Resp:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


class Session:
    def __init__(self):
        self.calls, self.next = [], None

    def request(self, method, url, headers=None, **kw):
        self.calls.append((method, url, headers or {}, kw.get("json")))
        return self.next


def main():
    c = OpenAIVideo(CFG, "k")
    s = c._local.s = Session()
    s.next = Resp({"output": {"task_id": "t-1", "task_status": "PENDING"}, "request_id": "r"})
    assert c.submit("a cat") == "t-1"
    method, url, headers, body = s.calls[-1]
    assert method == "POST" and url.endswith("/api/v1/services/aigc/video-generation/video-synthesis"), url
    assert headers.get("X-DashScope-Async") == "enable" and headers["Authorization"] == "Bearer k"
    assert body["input"] == {"prompt": "a cat"} and body["parameters"]["resolution"] == "720P"
    assert body["parameters"]["duration"] == 10

    img = os.path.join(tempfile.mkdtemp(), "x.png")
    open(img, "wb").write(b"\x89PNG not really")
    c.submit("a dog", image=img)
    media = s.calls[-1][3]["input"]["media"]
    assert len(media) == 1 and media[0]["type"] == "first_frame" and media[0]["url"].startswith("data:image/png;base64,")

    s.next = Resp({"output": {"task_id": "t-1", "task_status": "RUNNING"}})
    assert c.poll("t-1")[0] == "pending"
    method, url, headers, _ = s.calls[-1]
    assert method == "GET" and url.endswith("/api/v1/tasks/t-1"), url
    assert "X-DashScope-Async" not in headers, headers  # DashScope answers 403 when it is sent on GET /tasks
    s.next = Resp({"output": {"task_id": "t-1", "task_status": "SUCCEEDED", "video_url": "https://v/x.mp4"}})
    state, body = c.poll("t-1")
    assert state == "completed" and c.result_url(body) == "https://v/x.mp4"
    for st in ("FAILED", "UNKNOWN", "CANCELED"):
        s.next = Resp({"output": {"task_id": "t-1", "task_status": st, "code": "InvalidParameter", "message": "bad"}})
        state, body = c.poll("t-1")
        assert state == "failed" and "bad" in c.failure_reason(body), (st, state)
    print("ok")


if __name__ == "__main__":
    main()
