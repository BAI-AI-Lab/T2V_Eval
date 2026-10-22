"""The VBench prompt suites a batch run generates videos for.

A task is one video: (prompt, sample index[, input image]). File names follow VBench's standard mode,
`{prompt}-{i}.mp4`, which is what `evaluate.py` / `evaluate_i2v.py` look up.
"""
import json
import os

VBENCH = os.environ.get("T2V_VBENCH", "/opt/VBench")
HERE = os.path.dirname(os.path.abspath(__file__))
# prompt lists other than VBench's own, by name (datasets/make_composite.py builds composite_v1)
PROMPT_SETS = {"composite_v1": os.path.join(HERE, "datasets", "composite_v1.json"),
               # single-aspect twins of the first 5 prompts of each composite type (20 in all), for the pilot in #39
               "composite_v1_atomic": os.path.join(HERE, "datasets", "composite_v1_atomic.json")}
# I2V input images: <root>/<ratio>/<image_name>
I2V_IMAGES = os.environ.get("T2V_I2V_IMAGES", f"{VBENCH}/vbench2_beta_i2v/data/crop")

T2V_DIMS = [
    "subject_consistency", "background_consistency", "temporal_flickering", "motion_smoothness",
    "dynamic_degree", "aesthetic_quality", "imaging_quality", "object_class", "multiple_objects",
    "human_action", "color", "spatial_relationship", "scene", "temporal_style", "appearance_style",
    "overall_consistency",
]
# the 9 dimensions of the VBench-I2V leaderboard
I2V_DIMS = [
    "i2v_subject", "i2v_background", "camera_motion", "subject_consistency", "background_consistency",
    "motion_smoothness", "dynamic_degree", "aesthetic_quality", "imaging_quality",
]
I2V_RATIOS = ["1-1", "8-5", "7-4", "16-9", "3-2"]
SAMPLES_STANDARD = 5  # VBench scores every prompt over 5 videos


def default_full_info(suite):
    if suite == "t2v":
        return f"{VBENCH}/vbench/VBench_full_info.json"
    return f"{VBENCH}/vbench2_beta_i2v/vbench2_i2v_full_info.json"


def resolve_prompts(name_or_path):
    """None for VBench's own list, else the path of a custom prompt list (a PROMPT_SETS name or a .json path)."""
    if not name_or_path or name_or_path == "vbench":
        return None
    if name_or_path in PROMPT_SETS:
        return PROMPT_SETS[name_or_path]
    if name_or_path.endswith(".json") and os.path.exists(name_or_path):
        return os.path.abspath(name_or_path)
    raise ValueError(f"unknown prompt set {name_or_path} (one of: vbench, {', '.join(PROMPT_SETS)}, or a .json path)")


def prompt_set_name(full_info):
    if not full_info:
        return "vbench"
    return next((k for k, v in PROMPT_SETS.items() if os.path.abspath(v) == os.path.abspath(full_info)), full_info)


def video_name(prompt, sample):
    return f"{prompt}-{sample}.mp4"


def load_prompts(suite, full_info=None):
    """[{prompt, dimension: [...], image_name?}], one entry per distinct prompt (the T2V list repeats two)."""
    entries = json.load(open(full_info or default_full_info(suite), encoding="utf-8"))
    merged = {}
    for e in entries:
        p = merged.setdefault(e["prompt_en"], {"prompt": e["prompt_en"], "dimension": []})
        for d in e["dimension"]:
            if d not in p["dimension"]:
                p["dimension"].append(d)
        if "image_name" in e:
            p["image_name"] = e["image_name"]
    return list(merged.values())


def dims_of(suite, full_info=None):
    """The suite's dimensions; with a custom prompt list, only those some prompt of the list is scored on."""
    dims = T2V_DIMS if suite == "t2v" else I2V_DIMS
    if not full_info:
        return dims
    used = {d for e in json.load(open(full_info, encoding="utf-8")) for d in e["dimension"]}
    return [d for d in dims if d in used]


def select(prompts, suite, per_dim=None):
    """All prompts, or the first `per_dim` prompts of every dimension (a quick run that still covers each one)."""
    if not per_dim:
        return prompts
    keep = set()
    for d in dims_of(suite):
        keep.update(p["prompt"] for p in [p for p in prompts if d in p["dimension"]][:per_dim])
    return [p for p in prompts if p["prompt"] in keep]


def tasks(suite, samples, per_dim=None, ratio="16-9", full_info=None, image_root=None):
    prompts = select(load_prompts(suite, full_info), suite, per_dim)
    out = []
    for p in prompts:
        image = None
        if suite == "i2v":
            image = os.path.join(image_root or os.path.join(I2V_IMAGES, ratio), p["image_name"])
        for i in range(samples):
            out.append({"prompt": p["prompt"], "sample": i, "file": video_name(p["prompt"], i), "image": image,
                        "dimension": p["dimension"]})
    return out


def expected_per_dim(suite, samples, per_dim=None, full_info=None):
    """dimension -> list of expected video file names, for the coverage table in the report."""
    prompts = select(load_prompts(suite, full_info), suite, per_dim)
    return {d: [video_name(p["prompt"], i) for p in prompts if d in p["dimension"] for i in range(samples)]
            for d in dims_of(suite, full_info)}
