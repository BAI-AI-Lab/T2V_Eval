"""Client for OpenAI-format video generation APIs:
POST {base_url}/videos -> {id, status}, GET {base_url}/videos/{id} until completed/failed, GET {base_url}/videos/{id}/content.

Gateways that call themselves OpenAI-compatible often differ in the details, so everything that varies is config
(see models.example/): request_format (multipart | json), paths, the response fields holding the job id, status,
error and result URL, the status words, the per-kind fields (t2v / i2v, e.g. seconds and size, passed through
as given), how the input image is sent (i2v.image_field, i2v.image_mode file | data_url), extra_fields, headers.

APIs with their own JSON layout (e.g. Kling: models.example/kling-4.0.json) give per kind a "path" and a "body"
template; the strings "{prompt}", "{image_base64}", "{image_data_url}" and "{idempotency_key}" in it are filled in,
and nothing else (not even "model") is sent. paths.lookup (with {key}) finds a job by that key, so a submit whose
answer was lost is not paid twice (Kling: options.external_task_id, GET /tasks?external_task_ids=). "fatal_codes" lists the error codes in the response's "code_field" that mean no
balance or no access, so the run stops instead of waiting (Kling sends "out of balance" as HTTP 429).
"requeue_failures" lists error texts of failed jobs that never started (Kling may accept a job over the account's
concurrency and fail it seconds later, unbilled); those are submitted again instead of counted as failed.
"""
import base64
import json
import mimetypes
import os
import threading
import urllib.parse

import requests

DEFAULTS = {
    "request_format": "multipart",
    "paths": {"create": "/videos", "retrieve": "/videos/{id}", "content": "/videos/{id}/content"},
    "id_field": "id",
    "status_field": "status",
    "error_field": "error",
    "result_url_field": None,      # e.g. "video_url" when the status body links to the file instead of /content
    "result_url_auth": False,      # send the API key when downloading result_url
    "lookup_id_field": None,       # with paths.lookup ("...?key={key}"): the job id in the answer (default id_field)
    "lookup_not_found": None,      # the field that is an empty list when no job has the key (Kling: "data"); any
                                   # other answer without a job id is an error to retry, never "not found"
    "lookup_settle_s": 0,          # before resending a key whose answer was lost: wait and look up 3 more times
    "status_completed": ["completed", "succeeded", "success", "succeed"],
    "status_failed": ["failed", "error", "cancelled", "canceled", "expired"],
    "auth_header": "Authorization",
    "auth_scheme": "Bearer",
    "headers": {},
    "submit_headers": {},          # sent only when creating a job (DashScope: X-DashScope-Async, which its GET /tasks rejects)
    "extra_fields": {},
    "t2v": {},
    "i2v": {},
    "fatal_codes": [],
    "requeue_failures": [],        # parts of a failed job's error that mean it never started, e.g. over the concurrency
    "code_field": "code",
    "timeout_s": 60,
}
KIND_KEYS = ("image_field", "image_mode", "image_wrap", "path", "body")


class TransientError(Exception):
    """Worth retrying: network trouble, 429, 5xx."""

    def __init__(self, msg, retry_after=None, rate_limited=False):
        super().__init__(msg)
        self.retry_after = retry_after
        self.rate_limited = rate_limited


class TerminalError(Exception):
    """Retrying won't help: rejected prompt, bad request, failed job. Recorded once, not resubmitted."""


class FatalError(Exception):
    """Bad key, no balance, no permission: every task would fail the same way, so the whole run stops."""


def dig(obj, path):
    """Value at a dotted path such as "data.task_result.videos.0.url", or None."""
    if not path:
        return None
    for part in path.split("."):
        if isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        elif isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            return None
    return obj


def describe_error(err):
    if isinstance(err, dict):
        return "; ".join(f"{k}={err[k]}" for k in ("code", "type", "message") if err.get(k)) or json.dumps(err)[:300]
    return str(err)[:300] if err else ""


class OpenAIVideo:
    def __init__(self, cfg, api_key):
        self.cfg = {**DEFAULTS, **cfg}
        self.cfg["paths"] = {**DEFAULTS["paths"], **cfg.get("paths", {})}
        self.base = self.cfg["base_url"].rstrip("/")
        self.key = api_key
        self._local = threading.local()

    # ---- HTTP plumbing
    def _session(self):
        if not hasattr(self._local, "s"):
            self._local.s = requests.Session()
        return self._local.s

    def _headers(self, auth=True):
        h = dict(self.cfg["headers"])
        if auth and self.key:
            scheme = self.cfg["auth_scheme"]
            h[self.cfg["auth_header"]] = f"{scheme} {self.key}" if scheme else self.key
        return h

    def _request(self, method, url, auth=True, **kw):
        kw.setdefault("timeout", self.cfg["timeout_s"])
        try:
            r = self._session().request(method, url, headers={**self._headers(auth), **kw.pop("headers", {})}, **kw)
        except (requests.ConnectionError, requests.Timeout) as e:
            raise TransientError(f"{type(e).__name__}: {e}") from e
        if r.status_code >= 400 and self._fatal_code(r):
            raise FatalError(f"HTTP {r.status_code}: {r.text[:500]}")
        if r.status_code == 429 or r.status_code >= 500 or r.status_code == 408:
            ra = r.headers.get("Retry-After")
            raise TransientError(f"HTTP {r.status_code}: {r.text[:300]}",
                                 float(ra) if ra and ra.replace(".", "", 1).isdigit() else None,
                                 rate_limited=r.status_code == 429)
        if r.status_code in (401, 402, 403):
            raise FatalError(f"HTTP {r.status_code}: {r.text[:500]}")
        if r.status_code >= 400:
            raise TerminalError(f"HTTP {r.status_code}: {r.text[:500]}")
        return r

    def _fatal_code(self, r):
        if not self.cfg["fatal_codes"]:
            return False
        try:
            code = dig(r.json(), self.cfg["code_field"])
        except ValueError:
            return False
        return code is not None and str(code) in {str(c) for c in self.cfg["fatal_codes"]}

    def _url(self, name, job_id=None):
        return self.base + self.cfg["paths"][name].format(id=job_id)

    @staticmethod
    def _json(r):
        try:
            return r.json()
        except ValueError:
            raise TransientError(f"non-JSON response: {r.text[:200]}")

    # ---- the three calls
    def submit(self, prompt, image=None, idempotency_key=None):
        kind = "i2v" if image else "t2v"
        kind_cfg = self.cfg[kind]
        fields = {"model": self.cfg["model"], "prompt": prompt, **self.cfg["extra_fields"],
                  **{k: v for k, v in kind_cfg.items() if k not in KIND_KEYS}}
        headers = {**self.cfg["submit_headers"], **({"Idempotency-Key": idempotency_key} if idempotency_key else {})}
        img_field = kind_cfg.get("image_field", "input_reference")
        mode = kind_cfg.get("image_mode", "file")
        create = self.base + kind_cfg["path"] if kind_cfg.get("path") else self._url("create")
        if kind_cfg.get("body") is not None:
            r = self._request("POST", create, json=templated(kind_cfg["body"], prompt, image, idempotency_key),
                              headers=headers)
        elif self.cfg["request_format"] == "json":
            body = dict(fields)
            if image:
                url = data_url(image)
                body[img_field] = {"image_url": url} if kind_cfg.get("image_wrap", True) else url
            r = self._request("POST", create, json=body, headers=headers)
        else:
            parts = {k: (None, v if isinstance(v, str) else json.dumps(v)) for k, v in fields.items()}
            if image and mode == "file":
                parts[img_field] = (os.path.basename(image), open(image, "rb").read(), mime(image))
            elif image:
                parts[img_field] = (None, data_url(image))
            r = self._request("POST", create, files=parts, headers=headers)
        body = self._json(r)
        job_id = dig(body, self.cfg["id_field"])
        if not job_id:
            raise TerminalError(f"no job id at '{self.cfg['id_field']}' in {json.dumps(body)[:300]}")
        return str(job_id)

    def lookup(self, key):
        """The id of the job submitted with this key, or None when the API says it has none (or there is no
        paths.lookup). A failed or unexpected answer raises TransientError: "can't tell" must never read as "not
        found", because "not found" leads to sending the job again."""
        path = self.cfg["paths"].get("lookup")
        if not path or not key:
            return None
        try:
            body = self._json(self._request("GET", self.base + path.format(key=urllib.parse.quote(key, safe=""))))
        except TerminalError as e:
            raise TransientError(f"lookup of {key} failed: {e}")
        job_id = dig(body, self.cfg["lookup_id_field"] or self.cfg["id_field"])
        if job_id:
            return str(job_id)
        empty = self.cfg["lookup_not_found"]
        code = dig(body, self.cfg["code_field"])
        if empty and (dig(body, empty) != [] or code not in (None, 0, "0")):
            raise TransientError(f"unexpected lookup answer for {key}: {json.dumps(body)[:200]}")
        return None

    def poll(self, job_id):
        """("pending" | "completed" | "failed", response body)"""
        try:
            body = self._json(self._request("GET", self._url("retrieve", job_id)))
        except TerminalError as e:
            raise TerminalError(f"job {job_id} can't be retrieved: {e}")
        status = str(dig(body, self.cfg["status_field"]) or "").lower()
        if status in self.cfg["status_completed"]:
            return "completed", body
        if status in self.cfg["status_failed"]:
            return "failed", body
        return "pending", body

    def result_url(self, body):
        """The video's URL in a finished job's body, when the API links to the file (kept in the manifest)."""
        url = dig(body, self.cfg["result_url_field"]) if self.cfg["result_url_field"] else None
        return url if isinstance(url, str) else None

    def requeue(self, body):
        """True when a failed job was refused before it started (not billed): the generator submits it again."""
        msg = str(dig(body, self.cfg["error_field"]) or "")
        return any(m in msg for m in self.cfg["requeue_failures"])

    def failure_reason(self, body):
        return describe_error(dig(body, self.cfg["error_field"])) or f"status {dig(body, self.cfg['status_field'])}"

    def download(self, job_id, body, dest):
        url = self.result_url(body)
        if url:
            r = self._request("GET", url, auth=self.cfg["result_url_auth"], stream=True, timeout=600)
        else:
            r = self._request("GET", self._url("content", job_id), stream=True, timeout=600,
                              params=self.cfg.get("content_params") or None)
        ctype = r.headers.get("Content-Type", "")
        if "json" in ctype or "html" in ctype:
            raise TransientError(f"expected a video, got {ctype}: {r.text[:200]}")
        n = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                n += len(chunk)
        want = r.headers.get("Content-Length")
        packed = r.headers.get("Content-Encoding", "identity").lower() not in ("", "identity")  # length is compressed
        if want and want.isdigit() and not packed and n != int(want):  # a cut-off mp4 can still look whole to OpenCV
            raise TransientError(f"download cut short: {n} of {want} bytes")


def templated(template, prompt, image=None, key=None):
    """The body template with "{prompt}", "{image_base64}", "{image_data_url}" and "{idempotency_key}" (whole
    strings) filled in."""
    values = {"{prompt}": prompt, "{idempotency_key}": key or ""}
    if image:
        raw = base64.b64encode(open(image, "rb").read()).decode()
        values.update({"{image_base64}": raw, "{image_data_url}": f"data:{mime(image)};base64,{raw}"})

    def fill(v):
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fill(x) for x in v]
        if isinstance(v, str) and v.startswith("{image_") and v not in values:
            raise TerminalError(f"the body template needs an input image for {v}")
        return values.get(v, v) if isinstance(v, str) else v
    return fill(template)


def mime(path):
    return mimetypes.guess_type(path)[0] or "image/jpeg"


def data_url(path):
    return f"data:{mime(path)};base64," + base64.b64encode(open(path, "rb").read()).decode()
