"""Side-by-side comparison of two runs of the same core prompt set (A and B), dimension by dimension: for every pair of
videos made from the same prompt the judge sees both videos at once and says which one is better on one dimension,
why, and where in the frames it sees it. The judge scores of judge.py rate each video alone against a checklist;
they cannot say which of two good videos is better (2026-12-04: MAGI-2 led Kling 4.0 by 4.2 points on the checklist
while a viewer found it no better), so this module compares.

How a pair is judged (and why):
- Both videos are blinded ("Video 1" / "Video 2", no model names) and resized to the same size; their frames are
  taken at the same moments (times, not frame numbers: the models run at 24 and 25 fps), so a frame of one video
  can be compared with the frame of the other at the same time.
- Every dimension is asked twice, with the videos in both positions; the two answers are combined (an "A" and a
  "tie" give A, an "A" and a "B" give tie and count as position-inconsistent). Judges prefer a position; swapping
  cancels it, and the inconsistency rate shows how much the judge's verdicts depend on it.
- One call per dimension, as in judge.py: the answer to one dimension does not colour the others, and all calls of
  one ordering share the same prefix (frames), which the provider caches.
- Motion is judged on bursts of consecutive frames (4 bursts of 4 frames, 2 frames apart), not on the 16 evenly
  spaced stills: stills 0.6 s apart do not show whether motion is smooth or natural. Temporal consistency sees the
  stills and then the bursts (frames 0-15 and 16-31): on stills alone it read a fast camera move as a cut (12-08,
  i05). The bursts cover about 1 s of a 10 s clip, so they show what continuous movement looks like but cannot
  prove there is no cut elsewhere; a scan of all consecutive frames would.
- Styles: every quality dimension judges within the requested style. Physics and structure do not see the prompt,
  so they get the style item's text; on 12-08 the judge marked claymation splashes as a physics error (t09).
- The evidence chain is checkable: every verdict comes with observations that name the video and the frames where
  they are visible (a verdict for one video must cite frames of both, what is better in one and what is worse in
  the other, or the reply is rejected); the dimension's checklist items are answered for both videos. The report
  prints the cited frames so a reader can check every link.
- Camera movement is not judged: the tracking tool's measurement (judge_tools.py, judge/camera.json of each run)
  decides whether each video does what was asked, because judge models read tilts and zooms as pans. The judge is
  asked about camera_style only when a style was requested, and compares the style alone; the two are added up.

Dimensions: the ten of the core sets plus two that the checklists do not cover, aesthetics and realism (the 12-04
report lists composition, lighting and realism among what the checklist score misses). The prompt is shown only to
the dimensions that need it to judge (requested style, requested motion); the other dimensions get the prompt-
specific checklist items, which say what to look for (a judge that knows the prompt reads ambiguous content its way).

Results: <out>/pairs/<pair>.json (both orderings' replies per dimension and the combined verdict),
<out>/calls/<pair>.jsonl (raw replies, for resuming), <out>/usage.jsonl, <out>/status.json, report.md / report.json
(pairwise_report.py). <out> = $T2V_RUNS_DIR/pairwise/<A>__vs__<B>.
"""
import concurrent.futures as cf
import hashlib
import json
import os
import re
import threading
import time

import judge
import suites

ZH = {
    "visual": "画面质量", "aesthetics": "美感", "realism": "真实感与风格完成度", "temporal": "时序一致性",
    "motion": "运动自然度", "physics": "物理合理性", "structure": "结构保真", "content": "内容完整",
    "attribute": "属性绑定", "spatial": "空间关系", "action": "动作与事件", "camera_style": "镜头与风格",
    "subject_fidelity": "首帧主体保真", "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化",
}
DIMS = {"t2v": ["visual", "aesthetics", "realism", "temporal", "motion", "physics", "structure", "content", "attribute",
                "spatial", "action", "camera_style"],
        "i2v": ["visual", "aesthetics", "realism", "temporal", "motion", "physics", "structure", "subject_fidelity",
                "background_fidelity", "text_change", "action", "camera_style"]}
QUALITY = ["visual", "aesthetics", "realism", "temporal", "motion", "physics", "structure"]
# what "better" means in each dimension (shown to the judge)
CRITERIA = {
    "visual": "image quality of the frames: sharpness and detail, noise, compression blocks, rendering artifacts "
              "(smeared or melted textures, color blotches, warped surfaces), exposure, judged within the requested style: "
              "a style's own look (matte clay, flat anime colors, painterly strokes, and the way the style draws "
              "water, smoke or fire) is not a defect, blur and artifacts are. Not composition, not content.",
    "aesthetics": "aesthetic quality as a cinematographer would judge it: composition and framing, lighting, color "
                  "harmony, overall visual appeal, judged within the requested style: a photographic look is not better than "
                  "the style that was asked for. Not whether the prompt is followed.",
    "realism": "how convincing the video looks: for a live-action prompt, how much it looks like real camera footage "
               "(no plastic or CG look, no uncanny faces or bodies); for a stylized prompt (watercolor, claymation, "
               "anime, oil painting, 3D cartoon), how fully and consistently the requested style is carried out.",
    "temporal": "consistency over the whole clip: subjects and background keep their identity, shape, color and "
                "number; nothing appears, vanishes or changes abruptly without cause; no flicker, no cut. The "
                "evenly spaced stills are far apart in time, the bursts show consecutive frames: a large change "
                "between two neighbouring stills while the camera or a subject moves fast is not a cut; call a cut "
                "or jump only when no continuous movement could produce the change.",
    "motion": "the quality of the motion, seen in the bursts of consecutive frames: smooth and continuous, natural "
              "body mechanics and plausible speed, no jitter or stutter, no morphing limbs, sliding feet or rubbery "
              "deformation, no subject frozen when it should move; and the amount of motion the prompt asks for. Judged "
              "within the requested style: how the style draws moving water, smoke or cloth is not unnatural motion.",
    "physics": "physical plausibility: gravity, contact and collisions, liquids, cloth, smoke, reflections and "
               "shadows behave as they would in the real world. For a requested style, judge what happens (things "
               "fall, collide, splash and float as they should), not how it is drawn: water, splashes or smoke "
               "rendered in the requested style are not physics errors.",
    "structure": "structural integrity: hands, faces, limbs and animal bodies are anatomically correct; rigid objects "
                 "keep their shape; no extra, missing or fused parts.",
    "content": "the objects and subjects the prompt asks for are present and recognizable.",
    "attribute": "the requested attributes (colors, clothing, materials, sizes) are on the right subjects.",
    "spatial": "the requested spatial layout (left/right, in front/behind, on/under) is respected.",
    "action": "the requested actions and events happen, completely, in the requested order.",
    "camera_style": "how fully and convincingly the requested visual style is carried out. Do not judge the camera "
                    "movement: a tracking tool measures it and it is scored separately.",
    "subject_fidelity": "the main subject keeps the identity and appearance it has in the input image.",
    "background_fidelity": "the background keeps the layout and appearance it has in the input image, apart from "
                           "changes the camera movement or the prompt cause.",
    "text_change": "the changes the prompt asks for (relative to the input image) actually happen.",
}
PROMPT_DIMS = {"visual", "aesthetics", "realism", "temporal", "motion"}  # see the module docstring
FRAME_KIND = {"motion": "burst", "temporal": "both"}  # the frames a dimension sees; every other dimension: "even"
FRAME_PARTS = {"even": ("even",), "burst": ("burst",), "both": ("even", "burst")}  # stills first, then the bursts
BURST_DIMS = {d for d, k in FRAME_KIND.items() if "burst" in FRAME_PARTS[k]}  # dimensions that need burst frames
BURSTS, BURST_LEN, BURST_STEP = 4, 4, 2
BURST_AT = [0.12, 0.37, 0.62, 0.87]  # burst starts as fractions of the shorter clip

SYSTEM = ("You are a strict, impartial expert who compares two AI-generated videos made from the same request. You "
          "are shown frames of Video 1 and Video 2, taken at the same moments in both videos and resized to the same "
          "size, and sometimes the input image both were generated from. Compare them on one dimension at a time and "
          "judge only what is visible in the frames. The position of a video, its file size or its resolution says "
          "nothing about its quality. When you see no clear difference on the dimension, the answer is a tie. Every "
          "claim must name the video and the frame indices where it is visible. Reply with JSON only.")
ACK = "I have examined the input and every frame of both videos."


class Unsupported(ValueError):
    """A reply that cannot be scored: missing fields, frames out of range, a verdict without evidence on both sides."""


# ---------------------------------------------------------------- frames, aligned in time
def video_info(path):
    import decord
    vr = decord.VideoReader(path)
    fps = vr.get_avg_fps() or 24.0
    return vr, len(vr), fps


def times_even(duration, n):
    """n moments from 0 to the end of the shorter clip (inclusive)."""
    return [0.0] * n if n <= 1 else [duration * k / (n - 1) for k in range(n)]


def burst_times(duration, fps_low):
    """BURSTS bursts of BURST_LEN moments, BURST_STEP frames (of the slower video) apart."""
    dt = BURST_STEP / fps_low
    out = []
    for b, f in enumerate(BURST_AT):
        start = min(f * duration, max(0.0, duration - dt * (BURST_LEN - 1)))
        out += [(b, start + j * dt) for j in range(BURST_LEN)]
    return out


def index_at(t, total, fps):
    return max(0, min(total - 1, int(round(t * fps))))


def aligned(path_a, path_b, n, side, bursts=False):
    """Frames of both videos at the same moments: ({"A": [data urls], "B": [...]}, [labels], meta). Moments run from 0
    to the end of the shorter clip, so the last frames compare the same time even when one video is longer."""
    from PIL import Image
    va, na, fa = video_info(path_a)
    vb, nb, fb = video_info(path_b)
    dur = min((na - 1) / fa, (nb - 1) / fb)
    if bursts:
        tl = burst_times(dur, min(fa, fb))
        times = [t for _, t in tl]
        labels = [f"burst {b + 1}, {t:.2f} s" for b, t in tl]
    else:
        times = times_even(dur, n)
        labels = [f"{t:.1f} s" for t in times]
    out = {}
    for key, vr, total, fps in (("A", va, na, fa), ("B", vb, nb, fb)):
        out[key] = [judge.jpeg(same_side(Image.fromarray(vr[index_at(t, total, fps)].asnumpy()), side), side)
                    for t in times]
    meta = {"seconds": round(dur, 3), "times": [round(t, 3) for t in times], "fps": {"A": fa, "B": fb},
            "frames_total": {"A": na, "B": nb},
            "durations": {"A": round((na - 1) / fa, 3), "B": round((nb - 1) / fb, 3)},
            "indices": {"A": [index_at(t, na, fa) for t in times], "B": [index_at(t, nb, fb) for t in times]}}
    return out, labels, meta


def same_side(im, side):
    """Scale to a long side of exactly `side` (up or down): both videos are shown at the same size, so a lower output
    resolution is not visible as a smaller picture."""
    from PIL import Image
    s = side / max(im.size)
    return im if s == 1 else im.resize((round(im.width * s), round(im.height * s)), Image.BICUBIC)


def frame_kind(dim):
    return FRAME_KIND.get(dim, "even")


def frames_of(frames, kind):
    """({"A": [video frame indices], "B": [...]}, [labels]) of the frames of `kind` as numbered for the judge, from a
    pair record's "frames" (the frame numbers a reply cites are positions in these lists)."""
    idx, labels = {"A": [], "B": []}, []
    for part in FRAME_PARTS[kind]:
        meta = frames.get(part) or {}
        for side in ("A", "B"):
            idx[side] += list((meta.get("indices") or {}).get(side) or [])
        labels += list(frames.get("labels_" + part) or [])
    return idx, labels


def prefix(frames, labels, first, second, image=None, kind="even", n_stills=None):
    """System + both videos' frames, `first` shown as Video 1. Shared by every dimension of one ordering that sees the
    same kind of frames (FRAME_KIND). For "both", the first `n_stills` frames are the stills, the rest the bursts."""
    n = len(labels)
    span = {"even": "", "burst": f" ({BURSTS} bursts of {BURST_LEN} consecutive frames)",
            "both": f": {n_stills} evenly spaced stills (0 to {(n_stills or 0) - 1}), then {BURSTS} bursts of "
                    f"{BURST_LEN} consecutive frames ({n_stills} to {n - 1})"}[kind]
    content = []
    if image:
        content += [{"type": "text", "text": "[input image: the picture both videos were generated from; it is NOT a "
                                             "frame of either video]"}, {"type": "image_url", "image_url": {"url": image}}]
    for num, key in ((1, first), (2, second)):
        content.append({"type": "text", "text": f"Video {num}: frames 0 to {n - 1}{span}."})
        for k, (f, lab) in enumerate(zip(frames[key], labels)):
            content += [{"type": "text", "text": f"[Video {num}, frame {k}, {lab}]"},
                        {"type": "image_url", "image_url": {"url": f}}]
    what = "image-to-video generations from the input image above" if image else "text-to-video generations"
    content.append({"type": "text", "text": f"Both are {what} of the same request; frame k of Video 1 and frame k "
                                            f"of Video 2 are taken at the same moment."})
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content},
            {"role": "assistant", "content": ACK}]


# ---------------------------------------------------------------- questions and replies
def dim_items(entry, dim):
    """The prompt's checklist items of a dimension that the judge answers (judge / event / count; order and camera
    are computed)."""
    return [i for i in entry["items"] if i["dim"] == dim and i["kind"] in ("judge", "event", "count")]


def asked(entry, dim):
    """Whether the judge is asked about a dimension of this prompt: quality dimensions always; a prompt-following
    dimension only where the prompt has checklist items for it (otherwise the prompt asked for nothing to compare).
    camera_style: the judge compares only a requested style (the style items); the camera movement is the tool's
    (tool_verdict), so a prompt without a style request gets no camera_style call."""
    return dim in QUALITY or bool(dim_items(entry, dim))


def tool_verdict(camera):
    """Camera movement from the tool: the video whose measured movement matches the request wins; both or neither
    matching is a tie. None when a measurement is missing."""
    if not camera:
        return None
    pa, pb = camera["pass"]["A"], camera["pass"]["B"]
    return "tie" if pa == pb else ("A" if pa else "B")


def camera_fact(entry, cams):
    """The requested camera move, what the tool measured in each video and whether each passes, from judge/camera.json
    of each run; (None, None) when the prompt asks for no camera move or a run has no measurement."""
    it = next((i for i in entry["items"] if i["kind"] == "camera"), None)
    if not it or not cams or any(not cams.get(k) for k in ("A", "B")):
        return None, None
    passes = {k: judge.camera_pass(it["camera"], cams[k]) for k in ("A", "B")}
    labels = {}
    for k in ("A", "B"):
        g = (cams[k].get("global") or {}).get("label")
        co = cams[k].get("cotracker") or []
        labels[k] = g or (co[0] if co else "unknown")
    return {"item": it["id"], "requested": it["camera"], "measured": labels, "pass": passes}, it


def question(entry, dim, n_frames):
    items = dim_items(entry, dim)
    judged = [i for i in items if i["kind"] == "judge"]
    events = [i for i in items if i["kind"] == "event"]
    counts = [i for i in items if i["kind"] == "count"]
    rule = (entry.get("calib_rules") or {}).get(dim)  # calibration rule for this dimension (load_calib)
    lines = [f"Dimension: {dim.replace('_', ' ')}. Compare the two videos on {CRITERIA[dim]}"
             + (CALIB_RULE.format(rule) if rule else "")]
    if dim in PROMPT_DIMS:
        lines.append(f"The request was: {entry.get('judge_prompt_en') or entry['prompt_en']}")
    elif dim in QUALITY and dim_items(entry, "camera_style"):  # a requested style, without the rest of the prompt
        lines.append("The request asks for a style: " + " ".join(i["q"] for i in dim_items(entry, "camera_style"))
                     + " Judge within that style.")
    if judged:
        lines.append("Answer each check for both videos (yes only if clearly true in that video's frames):")
        lines += [f"- {i['id']}: {i['q']}" for i in judged]
    if events:
        lines.append("For each event, give for each video the first frame where it is clearly happening, or -1:")
        lines += [f"- {i['id']}: {i['q']}" for i in events]
    if counts:
        lines.append("For each count, give for each video the largest number visible at the same time:")
        lines += [f"- {i['id']}: {i['q']}" for i in counts]
    lines.append(f"Then list the observations that decide this dimension: each names one video (1 or 2), the 1 to 4 "
                 f"frame indices (0-{n_frames - 1}) where it is most clearly visible, and what is seen (at most 25 "
                 f"words). If one video is "
                 f"better, cite both: what is better in it and what is worse in the other. Then give the winner "
                 f"(\"1\", \"2\" or \"tie\"), the strength (\"slight\" or \"clear\") and a reason of at most 40 words "
                 f"that uses only these observations.")
    fmt = []
    if judged:
        fmt.append('"checks": [{"id": "<id>", "video_1": "yes" or "no", "frames_1": [<indices>], '
                   '"video_2": "yes" or "no", "frames_2": [<indices>]}]')
    if events:
        fmt.append('"events": [{"id": "<id>", "first_frame_1": <index or -1>, "first_frame_2": <index or -1>}]')
    if counts:
        fmt.append('"counts": [{"id": "<id>", "count_1": <number>, "count_2": <number>}]')
    fmt.append('"observations": [{"video": 1 or 2, "frames": [<indices>], "note": "<what is seen>"}], '
               '"winner": "1" or "2" or "tie", "strength": "slight" or "clear", "reason": "<at most 40 words>"')
    lines.append("Reply with one JSON object: {" + ", ".join(fmt) + "}")
    return "\n".join(lines)


def frames_ok(v, n):
    return isinstance(v, list) and len(v) > 0 and all(judge.is_int(x) and 0 <= judge.as_int(x) < n for x in v)


def frame_list(v, n):
    """In-range frame indices of a checklist answer: a list, or a single number (e.g. -1 for "nowhere")."""
    v = [v] if judge.is_int(v) else v
    return [f for f in (judge.as_int(x) for x in v if judge.is_int(x)) if 0 <= f < n] if isinstance(v, list) else []


def check_reply(reply, entry, dim, n_frames):
    """The scored reply of one call, or raise Unsupported. Winner "1"/"2" is kept only with evidence from both
    videos; checks/events/counts must cover every item. Any malformed part is Unsupported (asked again), never a
    crash that would lose the paid reply."""
    try:
        return _check_reply(reply, entry, dim, n_frames)
    except (TypeError, AttributeError, KeyError) as e:
        raise Unsupported(f"malformed reply ({type(e).__name__}: {str(e)[:80]})")


def _check_reply(reply, entry, dim, n_frames):
    if not isinstance(reply, dict):
        raise Unsupported("not a JSON object")
    w = str(reply.get("winner", "")).strip().lower().replace("video", "").strip()
    if w not in ("1", "2", "tie"):
        raise Unsupported(f"winner {reply.get('winner')!r}")
    obs = reply.get("observations")
    if not isinstance(obs, list):
        raise Unsupported("no observations")
    clean = []
    for o in obs:
        if not isinstance(o, dict) or judge.as_int(o.get("video")) not in (1, 2) or not frames_ok(o.get("frames"), n_frames) \
                or not isinstance(o.get("note"), str) or not o["note"].strip():
            raise Unsupported(f"bad observation {str(o)[:80]}")
        clean.append({"video": judge.as_int(o["video"]), "frames": [judge.as_int(x) for x in o["frames"]],
                      "note": o["note"].strip()})
    if w != "tie" and {o["video"] for o in clean} != {1, 2}:
        raise Unsupported("a winner without observations of both videos")
    out = {"winner": w, "strength": "clear" if str(reply.get("strength", "")).lower().startswith("clear") else "slight",
           "reason": str(reply.get("reason") or "").strip(), "observations": clean, "checks": {}}
    for it in dim_items(entry, dim):
        if it["kind"] == "judge":
            a = judge.found(reply, "checks", it["id"]) or {}
            v1, v2 = judge.yes_no(a.get("video_1")), judge.yes_no(a.get("video_2"))
            if v1 is None or v2 is None:
                raise Unsupported(f"check {it['id']} not answered for both videos")
            out["checks"][it["id"]] = {"1": v1, "2": v2, "frames_1": frame_list(a.get("frames_1"), n_frames),
                                       "frames_2": frame_list(a.get("frames_2"), n_frames)}
        elif it["kind"] == "event":
            a = judge.found(reply, "events", it["id"]) or {}
            e1 = judge.frame_of({"first_frame": a.get("first_frame_1")}, n_frames)
            e2 = judge.frame_of({"first_frame": a.get("first_frame_2")}, n_frames)
            if e1 is None or e2 is None:
                raise Unsupported(f"event {it['id']} not answered for both videos")
            out["checks"][it["id"]] = {"1": e1 >= 0, "2": e2 >= 0, "frames_1": [e1] if e1 >= 0 else [],
                                       "frames_2": [e2] if e2 >= 0 else [], "first_frame": {"1": e1, "2": e2}}
        else:
            a = judge.found(reply, "counts", it["id"]) or {}
            c1, c2 = judge.as_int(a.get("count_1")), judge.as_int(a.get("count_2"))
            if c1 is None or c2 is None:
                raise Unsupported(f"count {it['id']} not answered for both videos")
            out["checks"][it["id"]] = {"1": c1 == it["expected"], "2": c2 == it["expected"], "count": {"1": c1, "2": c2},
                                       "expected": it["expected"], "frames_1": [], "frames_2": []}
    return out


def to_ab(r, first):
    """A reply in positions 1/2 restated for A/B (`first` is the video shown as Video 1)."""
    second = "B" if first == "A" else "A"
    pos = {"1": first, "2": second}
    return {"winner": pos.get(r["winner"], "tie"), "strength": r["strength"], "reason": r["reason"],
            "observations": [{**o, "video": pos[str(o["video"])]} for o in r["observations"]],
            "checks": {i: {**{pos[k]: c[k] for k in ("1", "2")}, f"frames_{first}": c["frames_1"],
                           f"frames_{second}": c["frames_2"],
                           **({"first_frame": {pos[k]: v for k, v in c["first_frame"].items()}} if "first_frame" in c else {}),
                           **({"count": {pos[k]: v for k, v in c["count"].items()}, "expected": c["expected"]}
                              if "count" in c else {})} for i, c in r["checks"].items()}}


def combine(r0, r1):
    """Verdict of a dimension from the two orderings (each already in A/B terms, or None when unusable).
    B=+1, A=-1, tie=0, summed: > 0 -> B, < 0 -> A, 0 -> tie. 'consistent' when both orderings agree;
    'flip' when one says A and the other B (the judge followed the position, not the videos). No verdict unless both
    orderings have a usable reply: one ordering alone keeps the position bias (the pair stays open, and a rerun asks
    only the missing ordering)."""
    val = {"A": -1, "tie": 0, "B": 1}
    got = [r for r in (r0, r1) if r]
    if len(got) < 2:
        return {"winner": None, "consistent": None, "flip": None, "score": None, "orderings": len(got)}
    s = sum(val[r["winner"]] for r in got)
    w = "B" if s > 0 else "A" if s < 0 else "tie"
    both = len(got) == 2
    flip = both and {r0["winner"], r1["winner"]} == {"A", "B"}
    strength = "clear" if both and all(r["winner"] == w and r["strength"] == "clear" for r in got) else "slight"
    return {"winner": w, "strength": strength if w != "tie" else None, "consistent": both and r0["winner"] == r1["winner"],
            "flip": flip, "score": {"A": 0.0, "tie": 0.5, "B": 1.0}[w], "orderings": len(got)}


def with_tool(style, tv, camera, entry):
    """camera_style = the tool's camera verdict and the judge's style verdict (when a style was requested), summed
    like the two orderings: one decides when the other is a tie or missing, opposite verdicts give a tie."""
    val = {"A": -1, "tie": 0, "B": 1}
    if style is not None and style.get("winner") is None:  # a style was asked for, no verdict on it yet
        return {**style, "winner": None, "score": None, "strength": None, "tool_winner": tv, "style_winner": None,
                "tool_only": False}
    parts = [w for w in (tv, (style or {}).get("winner")) if w]
    s = sum(val[w] for w in parts)
    w = "B" if s > 0 else "A" if s < 0 else "tie"
    base = style or {"orderings": [None, None], "consistent": None, "flip": None,
                     "items": item_diff(entry, "camera_style", None, None, camera)}
    return {**base, "winner": w, "score": {"A": 0.0, "tie": 0.5, "B": 1.0}[w],
            "strength": (style or {}).get("strength") if w != "tie" else None,
            "tool_winner": tv, "style_winner": (style or {}).get("winner"), "tool_only": style is None}


def item_diff(entry, dim, r0, r1, camera):
    """Checklist evidence for the dimension, per item: pass for A and B (yes in both orderings; null when the two
    orderings disagree on that video), and the tool's camera result."""
    out = {}
    for it in dim_items(entry, dim):
        vals = {}
        for k in ("A", "B"):
            vs = [r["checks"][it["id"]][k] for r in (r0, r1) if r and it["id"] in r["checks"]]
            vals[k] = vs[0] if vs and all(v == vs[0] for v in vs) else None
        frames = {k: sorted({f for r in (r0, r1) if r and it["id"] in r["checks"]
                             for f in r["checks"][it["id"]].get(f"frames_{k}", [])}) for k in ("A", "B")}
        out[it["id"]] = {"A": vals["A"], "B": vals["B"], "frames": frames, "q": it["q"], "zh": it.get("zh")}
    if dim == "camera_style" and camera:
        out[camera["item"]] = {"A": camera["pass"]["A"], "B": camera["pass"]["B"], "tool": True,
                               "measured": camera["measured"], "requested": camera["requested"]}
    return out


_SAMPLE = {"id": "x", "prompt_en": "P", "items": [
    {"id": f"{d}.{k}", "dim": d, "kind": k, "q": "Q", "expected": 2} for d in CRITERIA for k in ("judge", "event", "count")]}
FORMAT = hashlib.sha1("\n".join([  # see settings(): instructions, questions, frame text, how frames are picked and sized
    SYSTEM, ACK, json.dumps(sorted(PROMPT_DIMS)), json.dumps(FRAME_KIND, sort_keys=True),
    *[question(_SAMPLE, d, 16) for d in sorted(CRITERIA)],
    json.dumps(prefix({"A": ["F"], "B": ["G"]}, ["L"], "A", "B", "I")),
    json.dumps(prefix({"A": ["F"], "B": ["G"]}, ["L"], "B", "A", None, "burst")),
    json.dumps(prefix({"A": ["F", "F"], "B": ["G", "G"]}, ["L", "M"], "B", "A", None, "both", 1)),
    json.dumps(times_even(10.0, 16)), json.dumps(burst_times(10.0, 24.0)), "same_side: exact long side"]).encode()
                      ).hexdigest()[:10]


def settings(cfg):
    return {**{k: cfg.get(k) for k in ("model", "base_url", "reasoning_effort", "frames", "side", "max_tokens")},
            "format": FORMAT}


# ---------------------------------------------------------------- one pair
def judge_pair(client, entry, video_a, video_b, image, cams, cfg, ledger, dims, saved=None, log=print):
    """All calls of one pair: dims x 2 orderings. Returns {"dims": {dim: {...}}, "calls": [...], "frames": meta}."""
    img = judge.load_image(image, cfg["side"]) if image else None
    even, labels_e, meta_e = aligned(video_a, video_b, cfg["frames"], cfg["side"])
    need_burst = any(d in BURST_DIMS and asked(entry, d) for d in dims)
    burst, labels_b, meta_b = aligned(video_a, video_b, 0, cfg["side"], bursts=True) if need_burst else (None, [], None)
    sets = {"even": (even, labels_e)}
    if need_burst:
        sets["burst"] = (burst, labels_b)
        sets["both"] = ({k: even[k] + burst[k] for k in ("A", "B")}, labels_e + labels_b)
    camera, _ = camera_fact(entry, cams)
    calls, results = [], {}
    for o, first in enumerate(("A", "B")):
        second = "B" if first == "A" else "A"
        pre = {kind: prefix(fr, lab, first, second, img, kind, len(labels_e)) for kind, (fr, lab) in sets.items()}
        for dim in dims:
            if not asked(entry, dim):
                continue
            n = len(sets[frame_kind(dim)][1])
            old = saved.get(dim, o) if saved else None
            parsed = None
            if old:
                try:
                    parsed = check_reply(judge.parse_json(old["reply"]), entry, dim, n)
                    calls.append({**{k: old.get(k) for k in ("t", "sec", "usage", "finish", "cost")}, "dim": dim,
                                  "ordering": o, "reused": True})
                except ValueError:
                    parsed = None
            if parsed is None:
                q = question(entry, dim, n)
                err = None
                for attempt in range(2):
                    text, rec = client.ask(pre[frame_kind(dim)] + [{"role": "user", "content": q}], ledger,
                                           f"{entry['id']} {dim} o{o}")
                    rec.update(dim=dim, ordering=o, reply=text)
                    try:
                        parsed = check_reply(judge.parse_json(text), entry, dim, n)
                        usable = True
                    except ValueError as e:
                        parsed, usable, err = None, False, str(e)
                        rec["error"] = err
                    calls.append(rec)
                    if saved:
                        saved.add(dim, o, text, rec, usable)
                    if usable:
                        break
                if parsed is None:
                    log(f"pairwise: {entry['id']} {dim} ordering {o}: no usable reply ({err})")
            results.setdefault(dim, [None, None])[o] = to_ab(parsed, first) if parsed else None
    out = {}
    for dim, (r0, r1) in results.items():
        out[dim] = {**combine(r0, r1), "orderings": [r0, r1], "items": item_diff(entry, dim, r0, r1, camera)}
    if "camera_style" in dims:
        tv = tool_verdict(camera)
        style = out.get("camera_style")
        if tv is not None or style:
            out["camera_style"] = with_tool(style, tv, camera, entry)
    return {"dims": out, "calls": calls, "frames": {"even": meta_e, "burst": meta_b, "labels_even": labels_e,
                                                    "labels_burst": labels_b}, "camera": camera}


# ---------------------------------------------------------------- run
def verdict_dims(entry, dims, cams):
    """The dimensions of `dims` that get a verdict for this prompt: the judge's (asked) and camera_style when the
    tool measured both videos' camera or a style was requested."""
    out = [d for d in dims if d != "camera_style" and asked(entry, d)]
    if "camera_style" in dims and (asked(entry, "camera_style") or tool_verdict(camera_fact(entry, cams)[0]) is not None):
        out.append("camera_style")
    return out


def pair_name(pid, video_a):
    return f"{pid}-{video_a.rsplit('-', 1)[1][:-4]}"


def out_dir(run_a, run_b, calib=None):
    """<T2V_RUNS_DIR>/pairwise/<A>__vs__<B>, with __calib-<name> for a calibrated comparison (its own results)."""
    root = os.environ.get("T2V_RUNS_DIR", "/opt/t2v_runs")
    name = f"{os.path.basename(run_a.rstrip('/'))}__vs__{os.path.basename(run_b.rstrip('/'))}"
    return os.path.join(root, "pairwise", name + (f"__calib-{calib}" if calib else ""))


# ---------------------------------------------------------------- calibration
CALIB_RULE = " Also check: {}"  # how a calibration rule is appended to a dimension's criteria (part of the rule hash)
CALIB_ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}"


def load_calib(path, suite):
    """A calibration file (JSON) written from human ratings: {"name": "<name>", "rules": {dim: text}, "items":
    {prompt id: [{"id", "dim", "q", "zh"}]}}, with at least one rule or item. A rule is one line appended to the
    dimension's criteria ("Also check: ..."). Items are extra yes/no checks (kind judge) added to the prompt's checklist
    and, like every checklist item, are phrased as something the better video does: yes = pass ("The cup stays one cup
    while it is handled", not "the cup doubles"); a dimension the prompt has no checks for cannot get one (it would be
    judged in the calibrated comparison only). The rules are in the settings (sha) and the items in the prompt's
    checklist hash, so calibrated replies never mix with uncalibrated ones; a calibrated comparison also has an output
    directory of its own (out_dir). Raises ValueError on anything malformed."""
    with open(path, encoding="utf-8") as f:
        c = json.load(f)
    if not isinstance(c, dict):
        raise ValueError("calibration: not a JSON object")
    extra = sorted(set(c) - {"name", "rules", "items", "note"})
    if extra:
        raise ValueError(f"calibration: unknown keys {', '.join(extra)} (name, rules, items, note)")
    name = c.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,39}", name):
        raise ValueError("calibration: name must be 1-40 letters, digits, '_', '-', '.' (not starting with '.')")
    rules, items = c.get("rules", {}), c.get("items", {})
    if not isinstance(rules, dict) or not isinstance(items, dict):
        raise ValueError("calibration: rules and items must be objects")
    if not rules and not any(items.values()):
        raise ValueError("calibration: no rules and no items (it would change nothing)")
    judged = [d for d in DIMS[suite] if d != "camera_style"]  # camera_style compares the requested style only
    for d, t in rules.items():
        if d not in judged or not isinstance(t, str) or not t.strip() or "\n" in t.strip():
            raise ValueError(f"calibration: bad rule for {d!r}: one line of text for one of {', '.join(judged)}")
    ids = set()
    for pid, its in items.items():
        if not isinstance(its, list):
            raise ValueError(f"calibration: items of {pid} must be a list")
        for it in its:
            ok = (isinstance(it, dict) and not set(it) - {"id", "dim", "kind", "q", "zh"}
                  and isinstance(it.get("id"), str) and re.fullmatch(CALIB_ID, it["id"]) and it.get("dim") in judged
                  and isinstance(it.get("q"), str) and it["q"].strip() and "\n" not in it["q"]
                  and isinstance(it.get("zh", ""), str) and it.get("kind", "judge") == "judge")
            if not ok:
                raise ValueError(f"calibration: bad item {str(it)[:120]} of {pid} (keys id, dim, q, zh; id "
                                 f"{CALIB_ID}; one-line q; kind judge)")
            if it["id"] in ids:
                raise ValueError(f"calibration: item id {it['id']} twice")
            ids.add(it["id"])
    rules = {d: t.strip() for d, t in rules.items()}
    # the settings key: what the rules add to the questions (items change only their prompt's checklist hash)
    sha = hashlib.sha1(json.dumps({"rules": rules, "template": CALIB_RULE}, sort_keys=True).encode()).hexdigest()[:12]
    return {"name": name, "rules": rules, "items": {p: v for p, v in items.items() if v}, "sha": sha}


def calibrated(entry, calib):
    """The prompt's entry with the calibration's extra checks and rules (a new dict; the run's entry is unchanged).
    ValueError on an item id already in the checklist or a check for a dimension the prompt is not asked about."""
    extra = [{"id": it["id"], "dim": it["dim"], "kind": "judge", "q": it["q"].strip(), "zh": it.get("zh") or it["q"]}
             for it in calib["items"].get(entry["id"], [])]
    clash = {i["id"] for i in entry["items"]} & {i["id"] for i in extra}
    if clash:
        raise ValueError(f"calibration: item ids already in the checklist of {entry['id']}: {', '.join(sorted(clash))}")
    new = sorted({i["dim"] for i in extra if not asked(entry, i["dim"])})
    if new:
        raise ValueError(f"calibration: {entry['id']} has no checks for {', '.join(new)}; an extra check there would "
                         f"make it a dimension only the calibrated comparison judges")
    return {**entry, "items": entry["items"] + extra, "calib_rules": calib["rules"]}


def calib_summary(calib, entries, dims):
    """What a calibration changes in this selection: (dimensions with a rule, number of extra checks, prompts with
    one), counting only the selected dimensions and prompts."""
    ruled = [d for d in dims if d in calib["rules"]]
    its = [(p, it) for p in entries for it in calib["items"].get(p, []) if it["dim"] in dims]
    return ruled, len(its), len({p for p, _ in its})


def pairs_of(run_a, run_b, samples=None, prompts=None):
    """[(prompt id, file A, file B)] for the prompts and sample indices both runs have videos for, matched by sample
    index. Raises ValueError when the runs are not comparable (suite, prompt ids or checklists differ)."""
    ma = json.load(open(os.path.join(run_a, "run.json")))
    mb = json.load(open(os.path.join(run_b, "run.json")))
    if ma["suite"] != mb["suite"]:
        raise ValueError(f"different suites: {ma['suite']} vs {mb['suite']}")
    ea, eb = judge.entries_of(ma), judge.entries_of(mb)
    if set(ea) != set(eb):
        raise ValueError("the two runs use prompt sets with different ids")
    jp = lambda e: e.get("judge_prompt_en") or e["prompt_en"]  # noqa: E731
    diff = [k for k in ea if ea[k]["items"] != eb[k]["items"] or jp(ea[k]) != jp(eb[k])]
    if diff:
        raise ValueError(f"checklists or judged prompts differ for {', '.join(sorted(diff)[:5])}")
    out = []
    for pid in sorted(ea):
        if prompts and pid not in prompts:
            continue
        for s in range(min(ma["samples"], mb["samples"])):
            if samples is not None and s not in samples:
                continue
            fa, fb = f"{pid}-{s}.mp4", f"{pid}-{s}.mp4"
            if os.path.exists(os.path.join(run_a, "videos", fa)) and os.path.exists(os.path.join(run_b, "videos", fb)):
                out.append((pid, fa, fb))
    return out, ma, mb, ea


def estimate(run_a, run_b, cfg, samples=None, prompts=None, dims=None, calib=None):
    pairs, ma, _, entries = pairs_of(run_a, run_b, samples, prompts)
    dims = check_dims(dims, ma["suite"])
    est = {"pairs": len(pairs), "dims": dims, "calls": 2 * len(pairs) * len(dims)}
    if calib:  # checked before anything is paid: unknown prompts, ids already in a checklist, new dimensions
        unknown = sorted(set(calib["items"]) - set(entries))
        if unknown:
            raise ValueError(f"calibration: checks for prompts the runs do not have: {', '.join(unknown[:5])}")
        for e in entries.values():
            calibrated(e, calib)
        sel = {p for p, _, _ in pairs}
        ruled, n_items, n_prompts = calib_summary(calib, sel, dims)
        if not ruled and not n_items:
            raise ValueError("calibration: no rule or extra check applies to the selected prompts and dimensions")
        est["calib"] = {"rules": ruled, "items": n_items, "prompts": n_prompts}
    return est


def check_dims(dims, suite):
    """The dimensions to compare (all of the suite's by default); ValueError on a name the suite does not have."""
    unknown = [d for d in dims or [] if d not in DIMS[suite]]
    if unknown:
        raise ValueError(f"unknown dimensions for {suite}: {', '.join(unknown)} (known: {', '.join(DIMS[suite])})")
    return list(dims) if dims else list(DIMS[suite])


def evaluate(run_a, run_b, judge_name=None, samples=None, prompts=None, dims=None, log=print, out=None, calib=None):
    """Judge every pair. Returns 0 when every pair has a verdict on every dimension, 1 when some do not, 3 on a key /
    balance error, 4 when stopped (STOP file in the output directory), 5 when another comparison of the same runs is
    running, 6 when the output directory holds a calibrated comparison with other rules under the same name. calib: a calibration (load_calib) applied to every prompt."""
    import fcntl
    out = out or out_dir(run_a, run_b, calib and calib["name"])
    os.makedirs(os.path.join(out, "pairs"), exist_ok=True)
    lock_file = open(os.path.join(out, ".lock"), "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("pairwise: another comparison of these runs is running")
        return 5
    if os.path.exists(os.path.join(out, "STOP")):  # left by an earlier stop (only now: a running comparison keeps it)
        os.remove(os.path.join(out, "STOP"))
    cfg = judge.load_judge(judge_name)
    pairs, ma, mb, entries = pairs_of(run_a, run_b, samples, prompts)
    dims = check_dims(dims, ma["suite"])
    sett = settings(cfg)
    if calib:
        old = judge.read_json(os.path.join(out, "meta.json")) or {}
        if old.get("calib") and old["calib"].get("sha") != calib["sha"]:  # its results would drop out of the report
            log(f"pairwise: {out} has results of other rules named {calib['name']}; give this calibration a new name")
            return 6
        entries = {pid: calibrated(e, calib) for pid, e in entries.items()}
        sett = {**sett, "calib": calib["sha"]}  # the rules (the items are in each prompt's checklist hash)
    cams = {k: judge.read_json(os.path.join(r, "judge", "camera.json")) or {} for k, r in (("A", run_a), ("B", run_b))}
    meta = {"a": {"run": ma["run"], "model": ma["model"], "dir": os.path.abspath(run_a)},
            "b": {"run": mb["run"], "model": mb["model"], "dir": os.path.abspath(run_b)},
            "suite": ma["suite"], "prompts": suites.prompt_set_name(ma["full_info"]), "dims": dims,
            "samples": samples, "settings": sett, "judge": cfg["name"], "pairs": [pair_name(p, fa) for p, fa, _ in pairs],
            "calib": {"name": calib["name"], "sha": calib["sha"], "rules": calib["rules"],
                      "items": {p: v for p, v in calib["items"].items() if p in entries}} if calib else None}
    judge.write_json(os.path.join(out, "meta.json"), meta)
    ledger_path = os.path.join(out, "usage.jsonl")
    state = {"judge": cfg["name"], "total": len(pairs), "done": 0, "errors": 0, "calls": 0, "cost": 0.0,
             "state": "running", "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    lock = threading.Lock()

    def ledger(rec):
        with lock:
            state["calls"] += 1
            state["cost"] = round(state["cost"] + (rec.get("cost") or 0), 6)
            with open(ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({k: rec.get(k) for k in ("t", "tag", "sec", "usage", "finish", "cost")}) + "\n")

    def save_status():
        with lock:
            judge.write_json(os.path.join(out, "status.json"), dict(state))

    client = judge.Client(cfg, log)
    fatal, stopped = [], []
    current = {}  # pair name -> key of this comparison (the report shows these pairs only)
    stop_file = os.path.join(out, "STOP")

    def one(p):
        pid, fa, fb = p
        if fatal or stopped:
            return
        if os.path.exists(stop_file):
            stopped.append(True)
            return
        entry = entries[pid]
        va, vb = os.path.join(run_a, "videos", fa), os.path.join(run_b, "videos", fb)
        ha, hb = judge.file_hash(va), judge.file_hash(vb)
        name = pair_name(pid, fa)

        def measured(c, h):  # this video's camera measurement (None if missing, stale or in an old format)
            return c if isinstance(c, dict) and c.get("sha1") in (None, h) else None
        cam = {"A": measured(cams["A"].get(fa), ha), "B": measured(cams["B"].get(fb), hb)}
        # what the judge saw (reused replies): settings, checklist, both videos. The verdict also depends on the
        # camera measurement, which is recomputed from the saved replies when it changes.
        key = hashlib.sha1(json.dumps([sett, judge.items_hash(entry), ha, hb], sort_keys=True).encode()).hexdigest()[:16]
        cam_key = hashlib.sha1(json.dumps(cam, sort_keys=True).encode()).hexdigest()[:16]
        path = os.path.join(out, "pairs", name + ".json")
        old = judge.read_json(path)
        if not (isinstance(old, dict) and old.get("key") == key and isinstance(old.get("dims"), dict)):
            old = None
        with lock:
            current[name] = key
            judge.write_json(os.path.join(out, "meta.json"), {**meta, "keys": dict(sorted(current.items()))})
        if old and old.get("cam_key") == cam_key and all((old["dims"].get(d) or {}).get("winner") is not None
                                                         for d in verdict_dims(entry, dims, cam)):
            with lock:
                state["done"] += 1
            return
        saved = judge.CallLog(os.path.join(out, "calls", name + ".jsonl"), key)
        image = suites.tasks(ma["suite"], 1, full_info=ma["full_info"])  # input image path of this prompt
        image = next((t["image"] for t in image if t["prompt_id"] == pid), None)
        try:
            r = judge_pair(client, entry, va, vb, image, cam, cfg, ledger, dims, saved, log)
        except judge.Fatal as e:
            fatal.append(str(e))
            return
        errors = sorted(d for d, v in r["dims"].items() if v["winner"] is None)
        # dimensions judged earlier on the same videos and settings (another --dims) are kept
        kept = {d: v for d, v in (old or {}).get("dims", {}).items()
                if d not in dims and (d != "camera_style" or old.get("cam_key") == cam_key)}
        frames = dict(r["frames"])
        if frames.get("burst") is None and ((old or {}).get("frames") or {}).get("burst"):
            # burst frames not needed this time (no motion in --dims): a kept motion verdict still cites them, and
            # the same key means the same videos and settings, so the same frame indices
            frames["burst"], frames["labels_burst"] = old["frames"]["burst"], old["frames"].get("labels_burst") or []
        calls = [c for c in (old or {}).get("calls") or [] if c.get("dim") in kept] + r["calls"]
        rec = {"pair": name, "prompt_id": pid, "video_a": fa, "video_b": fb, "sha1": {"A": ha, "B": hb}, "key": key,
               "cam_key": cam_key, "settings": sett, "items_hash": judge.items_hash(entry),
               "dims": {**kept, **r["dims"]}, "errors": errors,
               "frames": frames, "camera": r["camera"], "calls": calls,
               "judged": time.strftime("%Y-%m-%d %H:%M:%S")}
        judge.write_json(path, rec)
        with lock:
            state["done"] += 1
            state["errors"] += bool(errors)
            n = state["done"]
        save_status()
        log(f"pairwise: {n}/{state['total']} pairs, {state['calls']} calls, cost {state['cost']:.4f}")

    def safe(p):
        try:
            one(p)
        except Exception as e:  # an unreadable video, network trouble after the retries: this pair only
            log(f"pairwise failed on {p[0]} {p[1]}: {type(e).__name__}: {str(e)[:200]}")
            with lock:
                state["errors"] += 1

    save_status()
    log(f"pairwise: {len(pairs)} pairs x {len(dims)} dimensions x 2 orderings with {cfg['name']} ({cfg['model']}), "
        f"{cfg['frames']} frames + {BURSTS}x{BURST_LEN} burst frames per video, {cfg['concurrency']} pairs in parallel")
    with cf.ThreadPoolExecutor(cfg["concurrency"]) as ex:
        list(ex.map(safe, pairs))
    judge.write_json(os.path.join(out, "meta.json"), {**meta, "keys": dict(sorted(current.items()))})
    if fatal:
        state.update(state="stopped", fatal=fatal[0])
        save_status()
        return 3
    if stopped:
        state.update(state="stopped", fatal="stopped by request")
        save_status()
        return 4
    state["state"] = "done" if state["done"] == state["total"] and not state["errors"] else "partial"
    state["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_status()
    return 0 if state["state"] == "done" else 1
