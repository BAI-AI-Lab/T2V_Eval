"""Model configs for batch evaluation, managed from the web UI: /etc/t2v_eval/models/<name>.json plus the API key
in /etc/t2v_eval/secrets.env (mode 600). Keys are written, never sent back to the page: it only learns whether
one is set. The connection check calls GET {base_url}/models, which costs nothing.
"""
import json
import os
import re
import urllib.error
import urllib.request

MODELS_DIR = os.environ.get("T2V_MODELS_DIR", "/etc/t2v_eval/models")
SECRETS = os.environ.get("T2V_SECRETS", "/etc/t2v_eval/secrets.env")
EXAMPLE = os.environ.get("T2V_MODEL_EXAMPLE", "/opt/t2v_batch/models.example/openai_compatible.json")
SAFE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")  # no "." / ".."
JUDGES_DIR = os.environ.get("T2V_JUDGES_DIR", "/etc/t2v_eval/judges")


def _judge_key_vars():
    """The key variables the judge configs use: a model must neither take one over nor delete it."""
    out = set()
    if os.path.isdir(JUDGES_DIR):
        for f in os.listdir(JUDGES_DIR):
            try:
                var = json.load(open(os.path.join(JUDGES_DIR, f), encoding="utf-8")).get("api_key_env") \
                    if f.endswith(".json") else None
            except (OSError, ValueError, AttributeError):
                var = None
            if var:
                out.add(var)
    return out
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
# the form's fields; anything else (paths, id_field, status_field, result_url_field, extra_fields, headers, ...)
# is edited as JSON under "advanced"
SIMPLE = ["base_url", "model", "request_format", "concurrency", "price_per_video", "avg_seconds_per_video"]


def _read_secrets():
    out = []
    if os.path.exists(SECRETS):
        for line in open(SECRETS, encoding="utf-8"):
            out.append(line.rstrip("\n"))
    return out


def _key_set(var):
    for line in _read_secrets():
        k, sep, v = line.partition("=")
        if sep and k.strip().removeprefix("export ").strip() == var and v.strip().strip("'\""):
            return True
    return False


def _write_secret(var, value):
    """Set var=value in secrets.env (value None removes it), keeping the file at mode 600."""
    lines = [l for l in _read_secrets()
             if l.partition("=")[0].strip().removeprefix("export ").strip() != var]
    if not lines:
        lines = ["# API keys for t2v-batch, KEY=VALUE per line. Not in the git repo."]
    if value is not None:
        lines.append(f"{var}={value}")
    os.makedirs(os.path.dirname(SECRETS), exist_ok=True)
    tmp = SECRETS + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, SECRETS)


def _load(name):
    path = os.path.join(MODELS_DIR, name + ".json")
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def template():
    try:
        cfg = json.load(open(EXAMPLE, encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {"adapter": "openai", "request_format": "multipart", "t2v": {"seconds": "4", "size": "1280x720"},
               "i2v": {"seconds": "4", "size": "1280x720", "image_mode": "file"}, "concurrency": 4}
    cfg.pop("_comment", None)
    for k in ("base_url", "model", "api_key_env"):
        cfg.pop(k, None)
    return view("", cfg)


def view(name, cfg):
    """What the page sees: the form fields, the rest as JSON, and whether the key is set (never the key)."""
    simple = {k: cfg.get(k) for k in SIMPLE}
    t2v, i2v = dict(cfg.get("t2v") or {}), dict(cfg.get("i2v") or {})
    advanced = {k: v for k, v in cfg.items() if k not in SIMPLE + ["t2v", "i2v", "api_key_env", "adapter", "name"]}
    var = cfg.get("api_key_env") or ""
    return {"name": name, **simple, "t2v_seconds": t2v.pop("seconds", None), "t2v_size": t2v.pop("size", None),
            "i2v_seconds": i2v.pop("seconds", None), "i2v_size": i2v.pop("size", None),
            "i2v_image_mode": i2v.pop("image_mode", "file"), "t2v_extra": t2v, "i2v_extra": i2v,
            "advanced": advanced, "adapter": cfg.get("adapter", "openai"), "api_key_env": var,
            "key_set": bool(var) and _key_set(var)}


def list_models():
    out = []
    if os.path.isdir(MODELS_DIR):
        for f in sorted(os.listdir(MODELS_DIR)):
            if f.endswith(".json") and SAFE.match(f[:-5]):
                try:
                    out.append(view(f[:-5], json.load(open(os.path.join(MODELS_DIR, f), encoding="utf-8"))))
                except ValueError:
                    out.append({"name": f[:-5], "error": "配置文件不是合法的 JSON"})
    return out


def get(name):
    if not SAFE.match(name or ""):
        return 404, {"error": "没有这个模型"}
    cfg = _load(name)
    return (200, view(name, cfg)) if cfg is not None else (404, {"error": "没有这个模型"})


def _number(v, kind, lo, hi, label, allow_none=False):
    if v in (None, ""):
        if allow_none:
            return None
        raise ValueError(f"{label}不能为空")
    try:
        x = kind(v)
    except (TypeError, ValueError):
        raise ValueError(f"{label}要是数字")
    if not lo <= x <= hi:
        raise ValueError(f"{label}要在 {lo} 到 {hi} 之间")
    return x


def save(body):
    name = str(body.get("name") or "").strip()
    if not SAFE.match(name):
        return 400, {"error": "名称只能用字母、数字和 . _ -"}
    original = str(body.get("original") or "")
    if original and original != name and _load(name) is not None:
        return 409, {"error": f"已经有叫 {name} 的模型"}
    if not original and _load(name) is not None:
        return 409, {"error": f"已经有叫 {name} 的模型，要修改请点它的「编辑」"}
    try:
        base = str(body.get("base_url") or "").strip()
        if not re.match(r"^https?://[^\s/]+", base):
            raise ValueError("base_url 要以 http:// 或 https:// 开头，例如 https://api.example.com/v1")
        model = str(body.get("model") or "").strip()
        if not model:
            raise ValueError("模型名不能为空")
        fmt = body.get("request_format") or "multipart"
        if fmt not in ("multipart", "json"):
            raise ValueError("请求格式只能是 multipart 或 json")
        mode = body.get("i2v_image_mode") or "file"
        if mode not in ("file", "data_url"):
            raise ValueError("图片发送方式只能是 file 或 data_url")
        advanced = body.get("advanced") or {}
        if isinstance(advanced, str):
            advanced = json.loads(advanced) if advanced.strip() else {}
        if not isinstance(advanced, dict):
            raise ValueError("高级设置要是一个 JSON 对象")
        bad = [k for k in advanced if "key" in k.lower() or k in SIMPLE + ["t2v", "i2v", "adapter", "name"]]
        if bad:
            raise ValueError(f"高级设置里不能有这些字段：{', '.join(bad)}（key 请填在上面的 API key 框里）")
        cfg = {"adapter": "openai", "base_url": base.rstrip("/"), "model": model, "request_format": fmt,
               "concurrency": _number(body.get("concurrency"), int, 1, 64, "并发数"),
               "price_per_video": _number(body.get("price_per_video"), float, 0, 1e6, "每个视频的价格", True),
               "avg_seconds_per_video": _number(body.get("avg_seconds_per_video") or 120, float, 1, 86400,
                                                "每个视频的生成时间")}
        for kind in ("t2v", "i2v"):
            part = dict(body.get(f"{kind}_extra") or {})
            for field in ("seconds", "size"):
                v = str(body.get(f"{kind}_{field}") or "").strip()
                if v:
                    part[field] = v
            if kind == "i2v":
                part["image_mode"] = mode
            cfg[kind] = part
        cfg.update(advanced)
    except json.JSONDecodeError as e:
        return 400, {"error": f"高级设置不是合法的 JSON：{e}"}
    except ValueError as e:
        return 400, {"error": str(e)}
    old = _load(original) if original else None
    var = (old or {}).get("api_key_env") or re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_") + "_API_KEY"
    if not ENV_NAME.match(var):
        var = "MODEL_" + var
    if not old and var in _judge_key_vars():  # e.g. a model named "deepseek" and the judge's DEEPSEEK_API_KEY
        var = var[:-len("_API_KEY")] + "_VIDEO_API_KEY" if var.endswith("_API_KEY") else var + "_VIDEO"
    cfg["api_key_env"] = var
    key = body.get("api_key")
    if isinstance(key, str) and key.strip():
        _write_secret(var, key.strip())
    os.makedirs(MODELS_DIR, exist_ok=True)
    tmp = os.path.join(MODELS_DIR, f".{name}.json.tmp")
    json.dump(cfg, open(tmp, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    os.replace(tmp, os.path.join(MODELS_DIR, name + ".json"))
    if original and original != name:
        os.remove(os.path.join(MODELS_DIR, original + ".json"))
    return 200, view(name, cfg)


def delete(body):
    name = str(body.get("name") or "")
    cfg = _load(name) if SAFE.match(name) else None
    if cfg is None:
        return 404, {"error": "没有这个模型"}
    os.remove(os.path.join(MODELS_DIR, name + ".json"))
    var = cfg.get("api_key_env")
    if var and not any(m.get("api_key_env") == var for m in list_models()) and var not in _judge_key_vars():
        _write_secret(var, None)  # no other model config or judge uses this key
    return 200, {"ok": True}


def check(body):
    """GET {base_url}/models with the key: free, and tells whether the server is reachable and the key accepted."""
    name = str(body.get("name") or "")
    cfg = _load(name) if SAFE.match(name) else None
    if cfg is None:
        return 404, {"error": "没有这个模型"}
    key = None
    var = cfg.get("api_key_env")
    for line in _read_secrets():
        k, sep, v = line.partition("=")
        if sep and k.strip().removeprefix("export ").strip() == var:
            key = v.strip().strip("'\"")
    headers = dict(cfg.get("headers") or {})
    if key:
        scheme = cfg.get("auth_scheme", "Bearer")
        headers[cfg.get("auth_header", "Authorization")] = f"{scheme} {key}" if scheme else key
    url = cfg["base_url"].rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return 200, {"ok": False, "level": "bad", "message": f"连不上 {cfg['base_url']}：{type(e).__name__}: {e}"}
    if not key:
        note = "还没有设置 API key。"
    else:
        note = ""
    if 200 <= code < 300:
        return 200, {"ok": True, "level": "ok", "message": f"连接正常，key 被接受（GET /models 返回 {code}）。{note}"}
    if code in (401, 403):
        return 200, {"ok": False, "level": "bad", "message": f"服务器能连上，但 key 被拒绝（HTTP {code}）。{note}"}
    return 200, {"ok": None, "level": "warn",
                 "message": f"服务器能连上（GET /models 返回 HTTP {code}），但这个平台可能没有 /models 接口，"
                            f"key 对不对要试跑才知道。{note}"}
