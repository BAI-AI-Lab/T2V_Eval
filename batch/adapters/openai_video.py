"""Client for OpenAI-format video generation APIs:
POST {base_url}/videos -> {id, status}, GET {base_url}/videos/{id} until completed/failed, GET {base_url}/videos/{id}/content.

Gateways that call themselves OpenAI-compatible often differ in the details, so everything that varies is config
(see models.example/): request_format (multipart | json), paths, the response fields holding the job id, status,
error and result URL, the status words, the per-kind fields (t2v / i2v, e.g. seconds and size, passed through
as given), how the input image is sent (i2v.image_field, i2v.image_mode file | data_url), extra_fields, headers.
"""
import base64
import json
import mimetypes
import os
import threading

import requests

DEFAULTS = {
    "request_format": "multipart",
    "paths": {"create": "/videos", "retrieve": "/videos/{id}", "content": "/videos/{id}/content"},
    "id_field": "id",
    "status_field": "status",
    "error_field": "error",
    "result_url_field": None,      # e.g. "video_url" when the status body links to the file instead of /content
    "result_url_auth": False,      # send the API key when downloading result_url
    "status_completed": ["completed", "succeeded", "success", "succeed"],
    "status_failed": ["failed", "error", "cancelled", "canceled", "expired"],
    "auth_header": "Authorization",
    "auth_scheme": "Bearer",
    "headers": {},
    "extra_fields": {},
    "t2v": {},
    "i2v": {},
    "timeout_s": 60,
}
I2V_KEYS = ("image_field", "image_mode", "image_wrap")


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
                  **{k: v for k, v in kind_cfg.items() if k not in I2V_KEYS}}
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        img_field = kind_cfg.get("image_field", "input_reference")
        mode = kind_cfg.get("image_mode", "file")
        if self.cfg["request_format"] == "json":
            body = dict(fields)
            if image:
                url = data_url(image)
                body[img_field] = {"image_url": url} if kind_cfg.get("image_wrap", True) else url
            r = self._request("POST", self._url("create"), json=body, headers=headers)
        else:
            parts = {k: (None, v if isinstance(v, str) else json.dumps(v)) for k, v in fields.items()}
            if image and mode == "file":
                parts[img_field] = (os.path.basename(image), open(image, "rb").read(), mime(image))
            elif image:
                parts[img_field] = (None, data_url(image))
            r = self._request("POST", self._url("create"), files=parts, headers=headers)
        body = self._json(r)
        job_id = dig(body, self.cfg["id_field"])
        if not job_id:
            raise TerminalError(f"no job id at '{self.cfg['id_field']}' in {json.dumps(body)[:300]}")
        return str(job_id)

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
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)


def mime(path):
    return mimetypes.guess_type(path)[0] or "image/jpeg"


def data_url(path):
    return f"data:{mime(path)};base64," + base64.b64encode(open(path, "rb").read()).decode()
