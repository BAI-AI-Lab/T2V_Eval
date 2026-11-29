"""Video generation API clients. Each exposes submit(prompt, image=None, idempotency_key=None) -> job id,
poll(job_id) -> ("pending" | "completed" | "failed", body), failure_reason(body), download(job_id, body, dest),
and optionally result_url(body) -> the finished video's URL or None (recorded in the manifest)."""
import importlib

from .openai_video import FatalError, OpenAIVideo, TerminalError, TransientError  # noqa: F401


def make(cfg, api_key):
    kind = cfg.get("adapter", "openai")
    if kind == "openai":
        return OpenAIVideo(cfg, api_key)
    if kind.startswith("python:"):  # "python:package.module.ClassName" for APIs that need custom code
        module, cls = kind[len("python:"):].rsplit(".", 1)
        return getattr(importlib.import_module(module), cls)(cfg, api_key)
    raise ValueError(f"unknown adapter {kind!r}")
