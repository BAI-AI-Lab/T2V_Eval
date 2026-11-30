"""Score a run of a core prompt set (datasets/core_*_v*.json) with a judge model and one measuring tool.

Every prompt has a checklist; every item belongs to one dimension and is one of
- judge:  a yes/no statement the judge model checks against the frames ("yes" means the video passes);
- event:  something that must happen; the judge names the first frame where it is visible (-1: never);
- order:  the events happen in the stated order (computed from the event frames, no extra call);
- count:  the judge reports how many of something it sees (the most visible at the same time); the number is
          compared with the expected one here, because a yes/no "exactly two cats" was answered yes for a one-cat
          video whose prompt asked for two;
- camera: the camera movement, measured by judge_tools.py (VBench-I2V's CoTracker classifier plus a RANSAC fit of the
          global motion), because the judge model reads tilts and zooms as pans (2026-11-25 probe: 3/7 camera labels
          right at low effort).

How the judge is called, and why (measured on DeepSeek V4.1 Flash, see LOGBOOK 2026-11-25):
- One call per dimension, each showing only that dimension's items, so the answer to one dimension does not colour
  the others. All calls of a video share the same prefix (system text, input image, frames), so after the first call
  the frames come from the provider's prompt cache (about 1/50 of the input price). Only the picture, temporal and
  motion calls are told the prompt (PROMPT_DIMS).
- Yes/no items with the frames that support the answer, not 1-5 ratings: the same video got overall temporal ratings
  of 2, 3, 4 and 5 in repeated calls, while presence / colour / left-right questions were stable.
- Event order is asked as "first frame where X happens" per event: the model did not notice shuffled or reversed
  frames when asked directly.
- 16 frames, longest side 768 px (about 240 input tokens per frame), reasoning effort low by default.

Results: <run>/judge/<video>.json per video (every call's raw reply and usage), <run>/judge/camera.json,
<run>/judge/usage.jsonl (one line per call, with cost), <run>/judge_status.json.

Resuming: every call's raw reply is appended to <run>/judge/calls/<video>.jsonl as soon as it returns (fsync), so a
run that stops halfway (kill, crash, network, no balance) continues with only the calls it is missing; a reply is
reused only if it was usable (JSON naming every item asked) and was asked with the same judge settings, checklist and
video file (content hash). Result files are written atomically, a damaged one is judged again (from the saved
replies) instead of stopping the run, and a video whose file changed is judged again.
"""
import base64
import concurrent.futures as cf
import datetime
import hashlib
import io
import json
import os
import re
import threading
import time

import suites

JUDGES_DIR = os.environ.get("T2V_JUDGES_DIR", "/etc/t2v_eval/judges")
SECRETS = os.environ.get("T2V_SECRETS", "/etc/t2v_eval/secrets.env")
DEFAULT_JUDGE = os.environ.get("T2V_JUDGE", "deepseek-flash")
HERE = os.path.dirname(os.path.abspath(__file__))

SYSTEM = ("You are a strict inspector of AI-generated videos. You are shown frames sampled evenly in time from one "
          "video (frame 0 is the first) and sometimes the input image it was generated from. Judge only what is "
          "visible in the frames. Answer 'yes' only when a statement is clearly "
          "true in the frames; when it is false, cannot be seen, or you are unsure, answer 'no'. A statement that starts "
          "with 'When ...' is conditional: if that situation never occurs in the video, answer 'yes'. Reply with JSON "
          "only.")
ACK = "I have examined the input and every frame."


class Fatal(Exception):
    """Stop the whole run: bad key, no balance, or a judge that keeps answering garbage."""


# ---------------------------------------------------------------- files that survive a kill
def write_json(path, obj):
    """Atomic: a kill leaves either the old file or the new one, never half of one."""
    tmp = f"{path}.tmp{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path):
    """The parsed file, or None when it is missing or damaged."""
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def file_hash(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def end_line(path):
    """Finish a last line that a crash cut off, so the next appended line is not glued onto it (and lost)."""
    if os.path.exists(path) and os.path.getsize(path):
        with open(path, "rb+") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")


def redact(text):
    """Error text with anything that looks like an API key masked (it may reach status files the web UI shows)."""
    return re.sub(r"(sk-|api-key-|Bearer\s+)[A-Za-z0-9_\-]{6,}", r"\1***", str(text))


class CallLog:
    """The raw replies of one video's judge calls, appended as they come back. Only usable replies asked under the
    same key (judge settings + checklist + video content) are reused; a cut-off last line is ignored."""

    def __init__(self, path, key):
        self.path, self.key, self.ok = path, key, {}
        end_line(path)
        if os.path.exists(path):
            for line in open(path, encoding="utf-8", errors="replace"):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and e.get("key") == key and e.get("usable"):
                    self.ok[(e.get("dim"), e.get("vote"))] = e

    def get(self, dim, vote):
        return self.ok.get((dim, vote))

    def add(self, dim, vote, text, rec, usable):
        e = {"key": self.key, "dim": dim, "vote": vote, "usable": usable, "reply": text,
             **{k: rec.get(k) for k in ("t", "sec", "usage", "finish", "cost")}}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        if usable:
            self.ok[(dim, vote)] = e


# ---------------------------------------------------------------- config
def load_judge(name_or_path=None):
    name_or_path = name_or_path or DEFAULT_JUDGE
    path = name_or_path if name_or_path.endswith(".json") else os.path.join(JUDGES_DIR, name_or_path + ".json")
    if not os.path.exists(path):
        raise SystemExit(f"no judge config {path} (example in {HERE}/judges.example/)")
    cfg = json.load(open(path, encoding="utf-8"))
    cfg.setdefault("name", os.path.basename(path)[:-5])
    for k, v in {"frames": 16, "side": 768, "reasoning_effort": "low", "concurrency": 4, "votes": 1,
                 "timeout_s": 300, "max_retries": 4, "max_tokens": 8000}.items():
        cfg.setdefault(k, v)
    return cfg


def judge_key(cfg):
    var = cfg.get("api_key_env")
    if not var:
        return None
    if os.environ.get(var):
        return os.environ[var]
    if os.path.exists(SECRETS):
        for line in open(SECRETS, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and k.strip().removeprefix("export ").strip() == var:
                return v.strip().strip("'\"")
    raise SystemExit(f"judge API key {var} is not set (environment or {SECRETS})")


def settings(cfg):
    """What decides a judge result; a video is redone when this changes (also when the instructions or the question
    format in this file change: "format" is a hash of them)."""
    return {**{k: cfg.get(k) for k in ("model", "base_url", "reasoning_effort", "frames", "side", "votes",
                                       "max_tokens")}, "format": FORMAT}


def call_cost(usage, start, cfg):
    """Cost of one call from its usage. Prices per million tokens; DeepSeek bills peak rates on weekdays in
    peak_hours_utc and off-peak rates otherwise."""
    p = cfg.get("price_per_mtok")
    if not p or not usage:
        return None
    off = cfg.get("offpeak_price_per_mtok")
    if off:
        d = datetime.datetime.fromtimestamp(start, datetime.timezone.utc)
        peak = d.weekday() < 5 and any(a <= d.hour < b for a, b in cfg.get("peak_hours_utc", []))
        p = p if peak else off
    hit = usage.get("prompt_cache_hit_tokens") or 0
    miss = (usage.get("prompt_tokens") or 0) - hit
    return (miss * p["input"] + hit * p.get("cache_hit", p["input"]) + (usage.get("completion_tokens") or 0)
            * p["output"]) / 1e6


# ---------------------------------------------------------------- frames
def frame_indices(total, n):
    """n evenly spaced frame indices that include the first and the last frame (the I2V first-frame item and the
    "at the end" items are about exactly those)."""
    if n <= 1 or total <= 1:
        return [0] * max(1, min(n, 1))
    return [round(i * (total - 1) / (n - 1)) for i in range(n)]


def sample_frames(path, n, side):
    """n evenly spaced frames from the first to the last, longest side at most `side` px, as JPEG data URLs."""
    import decord
    from PIL import Image
    vr = decord.VideoReader(path)
    total = len(vr)
    idx = frame_indices(total, n)
    fps = vr.get_avg_fps() or 0
    return [jpeg(Image.fromarray(vr[i].asnumpy()), side) for i in idx], (total / fps if fps else None)


def load_image(path, side):
    from PIL import Image
    return jpeg(Image.open(path), side)


def jpeg(im, side):
    from PIL import Image
    im = im.convert("RGB")
    s = side / max(im.size)
    if s < 1:
        im = im.resize((round(im.width * s), round(im.height * s)), Image.BICUBIC)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def prefix_messages(entry, frames, seconds, image=None):
    content = []
    if image:
        content += [{"type": "text", "text": "[input image: the picture the video was generated from; it is NOT a frame "
                                             "of the video]"}, {"type": "image_url", "image_url": {"url": image}},
                    {"type": "text", "text": f"The video frames follow, frame 0 to frame {len(frames) - 1}."}]
    for k, f in enumerate(frames):
        content += [{"type": "text", "text": f"[frame {k}]"}, {"type": "image_url", "image_url": {"url": f}}]
    span = f" spanning {seconds:.1f} seconds" if seconds else ""
    kind = "image-to-video, starting from the input image above" if image else "text-to-video"
    content.append({"type": "text", "text": f"These are {len(frames)} frames{span} of one {kind} generation."})
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content},
            {"role": "assistant", "content": ACK}]


# Dimensions whose generic items refer to the prompt ("moves as described", "the requested style"). The other calls
# do not see the prompt: their items say everything, and a judge that knows the prompt reads ambiguous content its
# way (a white blob counted as a second cat when the prompt asked for two cats, as a bird when it asked for a bird).
PROMPT_DIMS = {"visual", "temporal", "motion"}


def question(items, events, image=False, counts=(), prompt=None):
    lines = [f"The prompt was: {prompt}"] if prompt else []
    if items:
        lines.append("Check each statement against the video frames" + (
            "; compare with the input image only where a statement mentions it" if image else "") +
            ". Answer yes only if it is clearly true.")
        lines += [f"- {i['id']}: {i['q']}" for i in items]
    if events:
        lines.append("For each event, give the index of the first video frame where it is clearly happening, or -1 if "
                     "it never happens in the video frames" + (" (the input image does not count)" if image else "") + ".")
        lines += [f"- {e['id']}: {e['q']}" for e in events]
    if counts:
        lines.append("For each count, give how many you see in the video frames: the largest number visible at the same "
                     "time, counting only what is clearly there (do not assume the number the prompt asks for).")
        lines += [f"- {c['id']}: {c['q']}" for c in counts]
    fmt = []
    if items:
        fmt.append('"answers": [{"id": "<id>", "answer": "yes" or "no", "frames": [<frame indices>], '
                   '"why": "<at most 20 words>"}]')
    if events:
        fmt.append('"events": [{"id": "<id>", "first_frame": <index or -1>, "why": "<at most 20 words>"}]')
    if counts:
        fmt.append('"counts": [{"id": "<id>", "count": <number>, "why": "<at most 20 words>"}]')
    lines.append("Reply with one JSON object: {" + ", ".join(fmt) + "}")
    return "\n".join(lines)


_SAMPLE_ITEMS = [{"id": "x", "q": "Q"}]
FORMAT = hashlib.sha1("\n".join([  # see settings(): instructions, question and frame text, and how frames are picked
    SYSTEM, ACK, question(_SAMPLE_ITEMS, _SAMPLE_ITEMS, True, _SAMPLE_ITEMS, "P"), question(_SAMPLE_ITEMS, [], False),
    json.dumps(prefix_messages({}, ["F", "G"], 1.0, "I")), json.dumps(prefix_messages({}, ["F"], None)),
    json.dumps(frame_indices(241, 16))]).encode()).hexdigest()[:10]


def parse_json(text):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object in the reply")
    return json.loads(t[a:b + 1])


# ---------------------------------------------------------------- calls
class Client:
    def __init__(self, cfg, log=print):
        import openai
        self.cfg, self.log = cfg, log
        self.api = openai.OpenAI(api_key=judge_key(cfg), base_url=cfg.get("base_url"), timeout=cfg["timeout_s"],
                                 max_retries=0)
        self.openai = openai

    def ask(self, messages, ledger, tag):
        """One chat call with retries; returns (reply text, usage record). Raises Fatal on key or balance errors."""
        kw = {"model": self.cfg["model"], "messages": messages, "temperature": 0, "max_tokens": self.cfg["max_tokens"]}
        if self.cfg.get("reasoning_effort"):
            kw["extra_body"] = {"reasoning_effort": self.cfg["reasoning_effort"]}
        for attempt in range(self.cfg["max_retries"] + 1):
            start = time.time()
            try:
                r = self.api.chat.completions.create(**kw)
            except (self.openai.AuthenticationError, self.openai.PermissionDeniedError) as e:
                raise Fatal(f"judge key rejected: {redact(e)[:200]}")
            except Exception as e:  # rate limits, timeouts, 5xx: retry with backoff
                text = repr(e).lower()
                if getattr(e, "status_code", None) == 402 or "insufficient" in text and "balance" in text:
                    raise Fatal(f"judge account out of balance: {redact(e)[:200]}")
                if attempt == self.cfg["max_retries"]:
                    raise
                delay = min(60, 5 * 2 ** attempt)
                self.log(f"judge retry {attempt + 1} in {delay}s ({tag}): {str(e)[:120]}")
                time.sleep(delay)
                continue
            usage = r.usage.model_dump() if r.usage else None
            rec = {"t": round(start, 1), "tag": tag, "sec": round(time.time() - start, 1), "usage": usage,
                   "finish": r.choices[0].finish_reason, "cost": call_cost(usage, start, self.cfg)}
            ledger(rec)
            return r.choices[0].message.content or "", rec


def found(reply, key, item_id):
    """The entry for item_id in reply[key] ("answers" / "events" / "counts"), or None."""
    lst = reply.get(key) if isinstance(reply, dict) else None
    return next((a for a in lst if isinstance(a, dict) and a.get("id") == item_id), None) \
        if isinstance(lst, list) else None


def as_int(v):
    """A whole number from a JSON number or a digit string; None for booleans, fractions (2.5) and anything else."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"\s*-?\d+\s*", v):
        return int(v)
    return None


def is_int(v):
    return as_int(v) is not None


def yes_no(v):
    """True / False for a yes-or-no answer ("yes", "no", JSON true / false, "true" / "false"), None otherwise."""
    if isinstance(v, bool):
        return v
    m = re.match(r"\s*(yes|no|true|false)\b", v, re.I) if isinstance(v, str) else None  # also "Yes." / "No, ..."
    return m.group(1).lower() in ("yes", "true") if m else None


def frame_of(a, n_frames=None):
    """The event's first frame from a reply entry: -1 (never) or an index of a shown frame; None when invalid."""
    f = as_int((a or {}).get("first_frame"))  # null is no answer (asked again), not "never": that is -1
    if f is None or f < -1 or (n_frames is not None and f >= n_frames):
        return None
    return f


def scorable(reply, judged, events, counts, n_frames=None):
    """True when every item of the call can be scored from the reply: a yes/no answer for each statement, a frame
    of the video (or -1) for each event, a whole number for each count. Only such replies are saved for reuse; a
    reply that names every item but leaves a value out is asked again (and again on a rerun) instead of being kept."""
    return (all(yes_no((found(reply, "answers", i["id"]) or {}).get("answer")) is not None for i in judged)
            and all(frame_of(found(reply, "events", i["id"]), n_frames) is not None for i in events)
            and all(as_int((found(reply, "counts", i["id"]) or {}).get("count")) is not None for i in counts))


def judge_video(client, entry, video, image, cfg, ledger, saved=None):
    """All judge calls for one video. Returns {"items": {id: {...}}, "calls": [...]}. `saved` (a CallLog) supplies
    the usable replies of an earlier, interrupted attempt and records every new reply as soon as it arrives."""
    frames, seconds = sample_frames(video, cfg["frames"], cfg["side"])
    img = load_image(image, cfg["side"]) if image else None
    prefix = prefix_messages(entry, frames, seconds, img)
    by_dim = {}
    for it in entry["items"]:
        if it["kind"] in ("judge", "event", "count"):
            by_dim.setdefault(it["dim"], []).append(it)
    out, calls = {}, []
    for dim, items in by_dim.items():
        judged = [i for i in items if i["kind"] == "judge"]
        events = [i for i in items if i["kind"] == "event"]
        counts = [i for i in items if i["kind"] == "count"]
        votes = []
        for v in range(cfg["votes"]):
            old = saved.get(dim, v) if saved else None
            if old:  # answered before the run was interrupted: no new call
                calls.append({**{k: old.get(k) for k in ("t", "sec", "usage", "finish", "cost")}, "dim": dim,
                              "vote": v, "reply": old["reply"], "reused": True})
                votes.append(parse_json(old["reply"]))
                continue
            q = question(judged, events, image=bool(img), counts=counts,
                         prompt=entry.get("judge_prompt_en") or entry["prompt_en"] if dim in PROMPT_DIMS else None)
            best = None  # a usable reply, else the first one that parsed (a worse second try doesn't replace it)
            for attempt in range(2):  # one more try when the reply is not usable JSON or misses items
                text, rec = client.ask(prefix + [{"role": "user", "content": q}], ledger, f"{entry['id']} {dim}")
                rec.update(dim=dim, vote=v, reply=text)
                calls.append(rec)
                usable, parsed = False, None
                try:
                    parsed = parse_json(text)
                    usable = scorable(parsed, judged, events, counts, len(frames))
                except ValueError as e:
                    rec["parse_error"] = str(e)
                if saved:
                    saved.add(dim, v, text, rec, usable)
                if usable or best is None:
                    best = parsed
                if usable:
                    break
            votes.append(best or {})
        for i in judged:
            ans = [found(p, "answers", i["id"]) for p in votes]
            yes = [y for y in (yes_no(a.get("answer")) for a in ans if a) if y is not None]
            if not yes:
                out[i["id"]] = {"pass": None, "error": "no answer"}
                continue
            first = next(a for a in ans if a)
            out[i["id"]] = {"pass": sum(yes) * 2 > len(yes), "votes": yes, "frames": first.get("frames"),
                            "why": first.get("why")}
        for i in events:
            ans = [found(p, "events", i["id"]) for p in votes]
            ff = [f for f in (frame_of(a, len(frames)) for a in ans if a) if f is not None]
            if not ff:
                out[i["id"]] = {"pass": None, "error": "no answer"}
                continue
            seen = [f for f in ff if f >= 0]
            frame = sorted(seen)[len(seen) // 2] if len(seen) * 2 > len(ff) else -1
            out[i["id"]] = {"pass": frame >= 0, "first_frame": frame, "votes": ff,
                            "why": next((a.get("why") for a in ans if a), None)}
        for i in counts:
            ans = [found(p, "counts", i["id"]) for p in votes]
            ns = [n for n in (as_int(a.get("count")) for a in ans if a) if n is not None]
            if not ns:
                out[i["id"]] = {"pass": None, "error": "no answer"}
                continue
            n = sorted(ns)[len(ns) // 2]
            out[i["id"]] = {"pass": n == i["expected"], "count": n, "expected": i["expected"], "votes": ns,
                            "why": next((a.get("why") for a in ans if a), None)}
    return {"items": out, "calls": calls, "frames": len(frames), "seconds": seconds}


def order_items(entry, results):
    """Fill in the 'order' item from the event frames: every event happened, in non-decreasing frame order."""
    for it in entry["items"]:
        if it["kind"] != "order":
            continue
        ev = [results.get(i["id"], {}) for i in entry["items"] if i["kind"] == "event"]
        if any(e.get("pass") is None for e in ev):
            results[it["id"]] = {"pass": None, "error": "an event has no answer"}
            continue
        frames = [e.get("first_frame", -1) for e in ev]
        ok = all(f >= 0 for f in frames) and all(a <= b for a, b in zip(frames, frames[1:]))
        results[it["id"]] = {"pass": ok, "frames": frames}


def camera_pass(target, measured):
    """measured: {"cotracker": [labels], "global": {"label": ...}} from judge_tools (an older plain list is the
    CoTracker labels). Static passes when the global fit finds no camera motion (CoTracker 'static' / 'None' when
    the fit is missing); a movement passes when either method reports it, unless the global fit is sure the camera
    is still (CoTracker reports movements on static shots with moving water, and pan_left on nearly every video in
    the PR #47 demo table). "Sure" leaves room for slow moves, which the fit can read as static."""
    if isinstance(measured, list):
        measured = {"cotracker": measured}
    co = measured.get("cotracker") or []
    gl = (measured.get("global") or {}).get("label")
    if target == "static":
        return gl == "static" if gl else bool(co) and set(co) <= {"static", "None"}
    if gl == "static" and sure_still(measured["global"]):
        return False
    return target in co or target == gl


SURE_STILL = 0.03  # half of judge_tools.MOVE / ZOOM


def sure_still(g):
    """The global fit measured (almost) no motion, on at least half of the frame pairs; missing data is not sure."""
    vals = [g.get(k) for k in ("pan", "tilt", "zoom")]
    pairs, total = g.get("pairs"), g.get("pairs_total")
    if any(not isinstance(v, (int, float)) for v in vals) or not pairs or not total:
        return False
    return max(abs(v) for v in vals) < SURE_STILL and pairs * 2 >= total


def camera_items(entry, results, measured):
    for it in entry["items"]:
        if it["kind"] == "camera":
            if not measured:
                results[it["id"]] = {"pass": None, "skipped": "camera tool did not run"}
            else:
                results[it["id"]] = {"pass": camera_pass(it["camera"], measured), "measured": measured}


# ---------------------------------------------------------------- run
def entries_of(meta):
    return {e["id"]: e for e in json.load(open(meta["full_info"], encoding="utf-8"))}


def items_hash(entry):
    """The checklist and both prompts (the generation prompt and the one the judge is shown)."""
    return hashlib.sha1(json.dumps([entry["prompt_en"], entry.get("judge_prompt_en"), entry["items"]],
                                   sort_keys=True).encode()).hexdigest()[:12]


def evaluate(run_dir, judge=None, gpus=None, log=print, camera=True):
    """Judge every generated video of the run. Returns 0 when every video is scored, 1 when some are not,
    3 when the run stopped on a key / balance error, 4 when stopped by request (STOP file), 5 when another judge is
    already scoring this run."""
    import fcntl
    import judge_tools
    lock_file = open(os.path.join(run_dir, ".judge.lock"), "w")  # held until this function returns
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("judge: another judge is already scoring this run (both would pay for the same calls)")
        return 5
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    cfg = load_judge(judge or meta.get("judge"))
    entries = entries_of(meta)
    jdir = os.path.join(run_dir, "judge")
    os.makedirs(jdir, exist_ok=True)
    videos_dir = os.path.join(run_dir, "videos")
    tasks = [t for t in suites.tasks(meta["suite"], meta["samples"], meta.get("per_dim"), meta.get("ratio") or "16-9",
                                     meta["full_info"]) if os.path.exists(os.path.join(videos_dir, t["file"]))]
    status_path = os.path.join(run_dir, "judge_status.json")
    ledger_path = os.path.join(jdir, "usage.jsonl")
    calls0, cost0 = 0, 0.0  # what earlier, interrupted sessions already spent (the ledger is append-only)
    if os.path.exists(ledger_path):
        for line in open(ledger_path, encoding="utf-8", errors="replace"):
            try:
                cost0 += json.loads(line).get("cost") or 0
                calls0 += 1
            except (ValueError, AttributeError):
                continue
    state = {"judge": cfg["name"], "settings": settings(cfg), "currency": cfg.get("currency"), "total": len(tasks),
             "done": 0, "errors": 0,
             "cost": round(cost0, 6), "calls": calls0, "state": "running",
             "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    lock = threading.Lock()

    def save_status():
        with lock:
            snapshot = dict(state)
        write_json(status_path, snapshot)

    def ledger(rec):
        with lock:
            state["calls"] += 1
            state["cost"] = round(state["cost"] + (rec.get("cost") or 0), 6)
            with open(ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({k: rec.get(k) for k in ("t", "tag", "sec", "usage", "finish", "cost")},
                                   ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())

    # 1. camera movement, measured once per video on a GPU (cached in camera.json)
    cam_path = os.path.join(jdir, "camera.json")
    cams = read_json(cam_path) or {}  # missing or damaged: measured again
    hashes = {t["file"]: file_hash(os.path.join(videos_dir, t["file"])) for t in tasks}
    for f in list(cams):  # a measurement of another video under this name (regenerated, replaced) is dropped
        if f in hashes and (not isinstance(cams[f], dict) or cams[f].get("sha1") != hashes[f]):
            del cams[f]
    todo = [t["file"] for t in tasks if t["file"] not in cams]
    if camera and todo:
        log(f"camera: measuring {len(todo)} videos")
        try:
            got = judge_tools.camera(videos_dir, todo, gpus=gpus, log=log)
            cams.update({f: {**(m if isinstance(m, dict) else {"cotracker": m}), "sha1": hashes.get(f)}
                         for f, m in got.items()})
            write_json(cam_path, cams)
        except Exception as e:  # no GPU or VBench missing: the camera items are left out of the scores
            log(f"camera: tool failed, camera items are skipped: {str(e)[:300]}")

    # 2. judge calls, several videos in parallel, the dimensions of one video one after another (prompt cache)
    sett = settings(cfg)
    client = Client(cfg, log)
    fatal, stopped = [], []

    def judge_one(t):
        entry = entries[t["prompt_id"]]
        video = os.path.join(videos_dir, t["file"])
        out_path = os.path.join(jdir, t["file"][:-4] + ".json")
        vhash = hashes.get(t["file"]) or file_hash(video)
        key = hashlib.sha1(json.dumps([sett, items_hash(entry), vhash], sort_keys=True).encode()).hexdigest()[:16]
        call_key = hashlib.sha1(json.dumps([{k: v for k, v in sett.items() if k != "votes"}, items_hash(entry), vhash],
                                           sort_keys=True).encode()).hexdigest()[:16]
        old = read_json(out_path) if os.path.exists(out_path) else None
        if os.path.exists(out_path) and not isinstance(old, dict):
            log(f"judge: {out_path} is damaged, scoring the video again from the saved replies")
        elif old and old.get("key") == key and not old.get("errors"):
            before = json.dumps(old["items"], sort_keys=True)
            camera_items(entry, old["items"], cams.get(t["file"]))
            if json.dumps(old["items"], sort_keys=True) != before:
                write_json(out_path, old)
            with lock:
                state["done"] += 1
            return
        saved = CallLog(os.path.join(jdir, "calls", t["file"][:-4] + ".jsonl"), call_key)
        try:
            r = judge_video(client, entry, video, t.get("image"), cfg, ledger, saved)
        except Fatal as e:
            fatal.append(str(e))
            return
        order_items(entry, r["items"])
        camera_items(entry, r["items"], cams.get(t["file"]))
        errors = sorted(k for k, v in r["items"].items() if v.get("error"))
        rec = {"video": t["file"], "prompt_id": entry["id"], "sample": t["sample"], "key": key, "video_sha1": vhash,
               "settings": sett, "items_hash": items_hash(entry), "items": r["items"], "errors": errors,
               "frames": r["frames"], "seconds": r["seconds"], "calls": r["calls"],
               "judged": time.strftime("%Y-%m-%d %H:%M:%S")}
        write_json(out_path, rec)
        with lock:
            state["done"] += 1
            state["errors"] += bool(errors)
            n = state["done"]
        save_status()
        if n % 10 == 0 or n == state["total"]:
            log(f"judge: {n}/{state['total']} videos, {state['calls']} calls, cost {state['cost']:.4f}")

    stop_file = os.path.join(run_dir, "STOP")  # written by `t2v-batch stop` and the web UI's stop button

    def one(t):
        if fatal or stopped:
            return
        if os.path.exists(stop_file):
            stopped.append(True)
            return
        try:
            judge_one(t)
        except Exception as e:  # network trouble after the retries, an unreadable video, a bug: this video only
            log(f"judge failed on {t['file']}: {type(e).__name__}: {str(e)[:200]}")
            with lock:
                state["errors"] += 1

    save_status()
    log(f"judge: {len(tasks)} videos with {cfg['name']} ({cfg['model']}, effort {cfg.get('reasoning_effort')}, "
        f"{cfg['frames']} frames, {cfg['concurrency']} in parallel)")
    ex = cf.ThreadPoolExecutor(cfg["concurrency"])
    try:
        list(ex.map(one, tasks))
    except BaseException as e:  # Ctrl-C: say so in the status (a kill can't; the rerun rewrites it anyway)
        ex.shutdown(wait=False, cancel_futures=True)  # the videos in progress finish; the queued ones don't start
        state.update(state="stopped", fatal=f"interrupted ({type(e).__name__})")
        save_status()
        raise
    ex.shutdown()
    if fatal:
        state.update(state="stopped", fatal=fatal[0])
        save_status()
        log(f"judge STOPPED: {fatal[0]}")
        return 3
    if stopped:
        state.update(state="stopped", fatal="stopped by request")
        save_status()
        log(f"judge stopped by request: {state['done']}/{state['total']} videos")
        return 4
    state["state"] = "done" if state["done"] == state["total"] and not state["errors"] else "partial"
    state["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_status()
    log(f"judge finished: {state['done']}/{state['total']} videos, {state['errors']} with errors, "
        f"{state['calls']} calls, cost {state['cost']:.4f}")
    return 0 if state["state"] == "done" else 1
