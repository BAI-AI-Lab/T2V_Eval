"""Why does the Open-EA verdict differ from the full VBench number? Re-score one dimension of the official
ModelScope videos with the agent's own tool and split the gap into: 5 samples vs 1, all prompts vs 3, and
which 3 prompts the agent picked (vs every possible triple).

  python ea_sampling_check.py fetch <dim> [workers]   # online: pull every official sample of every prompt of <dim>
  python ea_sampling_check.py eval <dim>              # scores on $CUDA_VISIBLE_DEVICES; writes $OUT/<dim>/
"""
import collections
import itertools
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

AGENT_DIR = "/opt/Evaluation-Agent/eval_agent"
OUT = os.environ.get("EA_SAMPLING_DIR", "/tmp/ea_sampling_check")
os.chdir(AGENT_DIR)
sys.path.insert(0, AGENT_DIR)
from eval_agent_for_vbench_open import OpenEvalAgent
from eval_models.official_replay.official_replay_predict import CACHE_DIR, Archive, _key

ARCHIVE = "modelscope-t2v"
PAPER = {"subject_consistency": 0.8987, "multiple_objects": 0.3898, "object_class": 0.8225,
         "spatial_relationship": 0.3368, "color": 0.8172}
# the prompts Open-EA picked in the two runs of 2026-10-15 (eval_vbench_results/modelscope-official/)
PICKS = {
    "subject_consistency": [
        ["a person swimming in ocean", "a person giving a presentation to a room full of colleagues", "a person eating a burger"],
        ["a person swimming in ocean", "a person playing guitar", "a person washing the dishes"]],
    "multiple_objects": [["a cat and a dog", "a dog and a horse", "a sheep and a cow"],
                         ["a dog and a horse", "a sheep and a cow", "a bottle and a chair"]],
    "object_class": [["a cat", "a dog", "a sheep"]],
    "spatial_relationship": [["a car on the right of a motorcycle, front view",
                              "a traffic light on the left of a fire hydrant, front view",
                              "a bird on the left of a cat, front view"]],
    "color": [["a red bird", "a blue bird", "a pink bird"]],
}


def members(dim):
    """prompt -> {sample index: archive member}, taken from the <dim> folder of the archive"""
    archive = Archive(ARCHIVE)
    folder = collections.defaultdict(dict)
    for name in sorted(archive.entries):
        parts = name.split("/")
        if name.startswith("__MACOSX") or not name.endswith(".mp4") or parts[-2] != dim:
            continue
        prompt, sample = parts[-1][:-4].rsplit("-", 1)
        folder[_key(prompt)].setdefault(int(sample), name)
    prompts = OpenEvalAgent._load_prompt_list(dim)
    wanted = {_key(p["prompt"]) for p in prompts}
    extra = sorted(k for k in folder if k not in wanted)
    return archive, prompts, folder, extra


def cached(member):
    return os.path.join(CACHE_DIR, ARCHIVE, member)


def fetch(dim, workers):
    archive, prompts, folder, extra = members(dim)
    todo = []
    for p in prompts:
        for sample, member in sorted(folder.get(_key(p["prompt"]), {}).items()):
            path = cached(member)
            if not (os.path.exists(path) and os.path.getsize(path) == archive.entries[member][3]):
                todo.append(member)
    missing = [p["prompt"] for p in prompts if _key(p["prompt"]) not in folder]
    print(f"{dim}: {len(prompts)} prompts, {len(missing)} without videos, {len(extra)} extra prompts in folder, "
          f"{len(todo)} videos to fetch", flush=True)
    local = threading.local()
    done = [0]
    lock = threading.Lock()

    def get(member):
        if not hasattr(local, "archive"):
            local.archive = Archive(ARCHIVE)
        path = cached(member)
        local.archive.extract(member, path + ".part")
        os.replace(path + ".part", path)
        with lock:
            done[0] += 1
            if done[0] % 50 == 0 or done[0] == len(todo):
                print(f"  fetched {done[0]}/{len(todo)}", flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(get, todo))
    print("FETCH_DONE", dim, flush=True)


def tiers(dim):
    name = dim.replace("_", " ").title()
    for line in open(os.path.join(AGENT_DIR, "vbench_dimension_scores.tsv")):
        cells = line.rstrip("\n").split("\t")
        if cells[0] == name:
            labels = ["Very High", "High", "Moderate", "Low", "Very Low"]
            return [(lab, float(c.strip("[)").split(",")[0])) for lab, c in zip(labels, cells[1:])]
    raise KeyError(name)


def tier(table, score):
    return next(lab for lab, low in table if score >= low)


def eval_dim(dim):
    from tools import ToolBox
    archive, prompts, folder, extra = members(dim)
    pairs = []
    for p in prompts:
        for sample, member in sorted(folder.get(_key(p["prompt"]), {}).items()):
            pair = {"prompt": p["prompt"], "content_path": cached(member), "sample": sample}
            if p.get("auxiliary_info") is not None:
                pair["auxiliary_info"] = p["auxiliary_info"]
            pairs.append(pair)
    result = ToolBox().call(dim, pairs)
    full, per_video = result["score"]
    sample_of = {pr["content_path"]: pr["sample"] for pr in pairs}
    scores = collections.defaultdict(dict)  # prompt -> sample -> score
    for v in per_video:
        scores[v["prompt"]][sample_of[v["video_path"]]] = float(v["video_results"])

    table = tiers(dim)
    mean = lambda xs: sum(xs) / len(xs)
    s0 = {p: s[0] for p, s in scores.items() if 0 in s}
    all_videos = [x for s in scores.values() for x in s.values()]
    lines = [f"== {dim}  ({len(prompts)} prompts; {len(all_videos)} videos scored; "
             f"{len(extra)} folder prompts outside the VBench list ignored)",
             f"paper (full VBench)                       {PAPER[dim]:.4f}  {tier(table, PAPER[dim])}",
             f"agent tool, all prompts x all samples     {float(full):.4f}  {tier(table, float(full))}"
             f"   (mean of per-video scores {mean(all_videos):.4f})",
             f"agent tool, all prompts, sample 0 only    {mean(list(s0.values())):.4f}  {tier(table, mean(list(s0.values())))}"
             f"   ({len(s0)} videos)"]
    triples = [mean(c) for c in itertools.combinations(s0.values(), 3)]
    dist = collections.Counter(tier(table, t) for t in triples)
    lines.append("every possible 3-prompt pick (sample 0): " + ", ".join(
        f"{lab} {100 * dist[lab] / len(triples):.1f}%" for lab, _ in table) + f"  (n={len(triples)})")
    for pick in PICKS.get(dim, []):
        got = [s0[p] for p in pick if p in s0]
        m = mean(got)
        pct = 100 * sum(t <= m for t in triples) / len(triples)
        lines.append(f"agent's pick {got and [round(x, 4) for x in got]} -> {m:.4f} {tier(table, m)}; "
                     f"at least as high as {pct:.1f}% of all triples")
    print("\n".join(lines), flush=True)
    os.makedirs(f"{OUT}/{dim}", exist_ok=True)
    json.dump({"summary": lines, "scores": scores}, open(f"{OUT}/{dim}/result.json", "w"), indent=1)


if __name__ == "__main__":
    cmd, dim = sys.argv[1], sys.argv[2]
    if cmd == "fetch":
        fetch(dim, int(sys.argv[3]) if len(sys.argv) > 3 else 4)
    else:
        eval_dim(dim)
