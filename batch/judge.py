"""Score a run of a core prompt set (datasets/core_*_v1.json) with a judge model and one measuring tool.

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
<run>/judge/usage.jsonl (one line per call, with cost), <run>/judge_status.json. Rerunning continues where it
stopped; a video is redone when the judge settings or its prompt's items changed.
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
    """What decides a judge result; a video is redone when this changes."""
    return {k: cfg.get(k) for k in ("model", "base_url", "reasoning_effort", "frames", "side", "votes")}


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
def sample_frames(path, n, side):
    """n frames at the centres of n equal segments, longest side at most `side` px, as JPEG data URLs."""
    import decord
    from PIL import Image
    vr = decord.VideoReader(path)
    total = len(vr)
    idx = [min(total - 1, int((i + 0.5) * total / n)) for i in range(n)]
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
                raise Fatal(f"judge key rejected: {str(e)[:200]}")
            except Exception as e:  # rate limits, timeouts, 5xx: retry with backoff
                text = repr(e).lower()
                if getattr(e, "status_code", None) == 402 or "insufficient" in text and "balance" in text:
                    raise Fatal(f"judge account out of balance: {str(e)[:200]}")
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


def judge_video(client, entry, video, image, cfg, ledger):
    """All judge calls for one video. Returns {"items": {id: {...}}, "calls": [...]}"""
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
            q = question(judged, events, image=bool(img), counts=counts,
                         prompt=entry["prompt_en"] if dim in PROMPT_DIMS else None)
            parsed = None
            for attempt in range(2):  # one more try when the reply is not usable JSON or misses items
                text, rec = client.ask(prefix + [{"role": "user", "content": q}], ledger, f"{entry['id']} {dim}")
                rec.update(dim=dim, vote=v, reply=text)
                calls.append(rec)
                try:
                    parsed = parse_json(text)
                    got = {a.get("id") for k in ("answers", "events", "counts") for a in parsed.get(k, [])
                           if isinstance(a, dict)}
                    if all(i["id"] in got for i in judged + events + counts):
                        break
                except ValueError as e:
                    rec["parse_error"] = str(e)
                    parsed = None
            votes.append(parsed or {})
        for i in judged:
            ans = [next((a for a in p.get("answers", []) if a.get("id") == i["id"]), None) for p in votes]
            yes = [str(a.get("answer", "")).strip().lower() == "yes" for a in ans if a]
            if not yes:
                out[i["id"]] = {"pass": None, "error": "no answer"}
                continue
            first = next(a for a in ans if a)
            out[i["id"]] = {"pass": sum(yes) * 2 > len(yes), "votes": yes, "frames": first.get("frames"),
                            "why": first.get("why")}
        for i in events:
            ans = [next((e for e in p.get("events", []) if e.get("id") == i["id"]), None) for p in votes]
            ff = []
            for a in ans:
                try:
                    ff.append(int(a.get("first_frame")))
                except (AttributeError, TypeError, ValueError):
                    pass
            if not ff:
                out[i["id"]] = {"pass": None, "error": "no answer"}
                continue
            seen = [f for f in ff if f >= 0]
            frame = sorted(seen)[len(seen) // 2] if len(seen) * 2 > len(ff) else -1
            out[i["id"]] = {"pass": frame >= 0, "first_frame": frame, "votes": ff,
                            "why": next((a.get("why") for a in ans if a), None)}
        for i in counts:
            ans = [next((c for c in p.get("counts", []) if c.get("id") == i["id"]), None) for p in votes]
            ns = []
            for a in ans:
                try:
                    ns.append(int(a.get("count")))
                except (AttributeError, TypeError, ValueError):
                    pass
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
    the fit is missing); a movement passes when either method reports it."""
    if isinstance(measured, list):
        measured = {"cotracker": measured}
    co = measured.get("cotracker") or []
    gl = (measured.get("global") or {}).get("label")
    if target == "static":
        return gl == "static" if gl else bool(co) and set(co) <= {"static", "None"}
    return target in co or target == gl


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
    return hashlib.sha1(json.dumps([entry["prompt_en"], entry["items"]], sort_keys=True).encode()).hexdigest()[:12]


def evaluate(run_dir, judge=None, gpus=None, log=print, camera=True):
    """Judge every generated video of the run. Returns 0 when every video is scored, 1 when some are not,
    3 when the run stopped on a key / balance error."""
    import judge_tools
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    cfg = load_judge(judge or meta.get("judge"))
    entries = entries_of(meta)
    jdir = os.path.join(run_dir, "judge")
    os.makedirs(jdir, exist_ok=True)
    videos_dir = os.path.join(run_dir, "videos")
    tasks = [t for t in suites.tasks(meta["suite"], meta["samples"], meta.get("per_dim"), meta.get("ratio") or "16-9",
                                     meta["full_info"]) if os.path.exists(os.path.join(videos_dir, t["file"]))]
    status_path = os.path.join(run_dir, "judge_status.json")
    state = {"judge": cfg["name"], "settings": settings(cfg), "total": len(tasks), "done": 0, "errors": 0,
             "cost": 0.0, "calls": 0, "state": "running", "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    lock = threading.Lock()

    def save_status():
        tmp = status_path + ".tmp"
        json.dump(state, open(tmp, "w"), indent=1, ensure_ascii=False)
        os.replace(tmp, status_path)

    ledger_path = os.path.join(jdir, "usage.jsonl")

    def ledger(rec):
        with lock:
            state["calls"] += 1
            state["cost"] = round(state["cost"] + (rec.get("cost") or 0), 6)
            with open(ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({k: rec[k] for k in ("t", "tag", "sec", "usage", "finish", "cost")},
                                   ensure_ascii=False) + "\n")

    # 1. camera movement, measured once per video on a GPU (cached in camera.json)
    cam_path = os.path.join(jdir, "camera.json")
    cams = json.load(open(cam_path)) if os.path.exists(cam_path) else {}
    todo = [t["file"] for t in tasks if t["file"] not in cams]
    if camera and todo:
        log(f"camera: measuring {len(todo)} videos")
        try:
            cams.update(judge_tools.camera(videos_dir, todo, gpus=gpus, log=log))
            json.dump(cams, open(cam_path, "w"), indent=1)
        except Exception as e:  # no GPU or VBench missing: the camera items are left out of the scores
            log(f"camera: tool failed, camera items are skipped: {str(e)[:300]}")

    # 2. judge calls, several videos in parallel, the dimensions of one video one after another (prompt cache)
    sett = settings(cfg)
    client = Client(cfg, log)
    fatal = []

    def one(t):
        if fatal:
            return
        entry = entries[t["prompt_id"]]
        out_path = os.path.join(jdir, t["file"][:-4] + ".json")
        if os.path.exists(out_path):
            old = json.load(open(out_path))
            if old.get("settings") == sett and old.get("items_hash") == items_hash(entry) and not old.get("errors"):
                camera_items(entry, old["items"], cams.get(t["file"]))
                json.dump(old, open(out_path, "w"), indent=1, ensure_ascii=False)
                with lock:
                    state["done"] += 1
                return
        try:
            r = judge_video(client, entry, os.path.join(videos_dir, t["file"]), t.get("image"), cfg, ledger)
        except Fatal as e:
            fatal.append(str(e))
            return
        except Exception as e:
            log(f"judge failed on {t['file']}: {str(e)[:200]}")
            with lock:
                state["errors"] += 1
            return
        order_items(entry, r["items"])
        camera_items(entry, r["items"], cams.get(t["file"]))
        errors = sorted(k for k, v in r["items"].items() if v.get("error"))
        rec = {"video": t["file"], "prompt_id": entry["id"], "sample": t["sample"], "settings": sett,
               "items_hash": items_hash(entry), "items": r["items"], "errors": errors, "frames": r["frames"],
               "seconds": r["seconds"], "calls": r["calls"], "judged": time.strftime("%Y-%m-%d %H:%M:%S")}
        json.dump(rec, open(out_path, "w"), indent=1, ensure_ascii=False)
        with lock:
            state["done"] += 1
            state["errors"] += bool(errors)
            if state["done"] % 10 == 0 or state["done"] == state["total"]:
                log(f"judge: {state['done']}/{state['total']} videos, {state['calls']} calls, cost {state['cost']:.4f}")
                save_status()

    save_status()
    log(f"judge: {len(tasks)} videos with {cfg['name']} ({cfg['model']}, effort {cfg.get('reasoning_effort')}, "
        f"{cfg['frames']} frames, {cfg['concurrency']} in parallel)")
    with cf.ThreadPoolExecutor(cfg["concurrency"]) as ex:
        list(ex.map(one, tasks))
    if fatal:
        state.update(state="stopped", fatal=fatal[0])
        save_status()
        log(f"judge STOPPED: {fatal[0]}")
        return 3
    state["state"] = "done" if state["done"] == state["total"] and not state["errors"] else "partial"
    state["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_status()
    log(f"judge finished: {state['done']}/{state['total']} videos, {state['errors']} with errors, "
        f"{state['calls']} calls, cost {state['cost']:.4f}")
    return 0 if state["state"] == "done" else 1
