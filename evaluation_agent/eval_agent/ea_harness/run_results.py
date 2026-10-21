"""Answer from a finished t2v-batch run instead of sampling: `run:<name>` with the dimension already evaluated.

A full batch run has scored every prompt x sample of every dimension with official VBench, so the agent does not
need to re-score a few videos: the exact score, the weakest and strongest prompts, and their videos are on disk.
"""
import glob
import json
import os
import re

RUNS = os.environ.get("T2V_RUNS_DIR", "/opt/t2v_runs")
_SAMPLE = re.compile(r"^(.*)-(\d+)\.mp4$")
# official VBench stores imaging_quality per video on a 0-100 scale and divides only the average by 100
PER_VIDEO_SCALE = {"imaging_quality": 0.01}


def result_file(run, dim):
    hits = sorted(glob.glob(os.path.join(RUNS, run, "eval", dim, "*_eval_results.json")))
    return hits[-1] if hits else None


def full_results(run, dim):
    """None, or {score, n, prompts: [(prompt, mean, [(sample, score, video_path)])] sorted worst first}."""
    rf = result_file(run, dim)
    if not rf:
        return None
    data = json.load(open(rf))[dim]
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[0], (int, float)):
        return None
    scale = PER_VIDEO_SCALE.get(dim, 1.0)
    by_prompt = {}
    for v in data[1]:
        s = v.get("video_results") if isinstance(v, dict) else None
        if not isinstance(s, (bool, int, float)):
            continue
        m = _SAMPLE.match(os.path.basename(v["video_path"]))
        prompt, sample = (m.group(1), int(m.group(2))) if m else (os.path.basename(v["video_path"]), 0)
        by_prompt.setdefault(prompt, []).append((sample, float(s) * scale, v["video_path"]))
    if not by_prompt:
        return None
    prompts = sorted(((p, sum(x[1] for x in vs) / len(vs), sorted(vs)) for p, vs in by_prompt.items()),
                     key=lambda r: r[1])
    return {"score": float(data[0]), "n": sum(len(vs) for vs in by_prompt.values()), "prompts": prompts,
            "result_file": rf}
