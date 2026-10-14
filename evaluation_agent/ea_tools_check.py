"""Check the Evaluation Agent's 15 VBench tools on official ModelScope videos, with the network blocked.

  python ea_tools_check.py fetch          # online: pull 3 official videos per tool through the replay model
  python ea_tools_check.py eval [tool..]  # offline: run each tool in its own process, 4 GPUs in parallel
"""
import json
import os
import subprocess
import sys
import threading
import queue

AGENT_DIR = "/opt/Evaluation-Agent/eval_agent"
OUT = os.environ.get("EA_CHECK_DIR", "/tmp/ea_tools_check")
TOOLS = ["subject_consistency", "background_consistency", "motion_smoothness", "dynamic_degree",
         "aesthetic_quality", "imaging_quality", "object_class", "multiple_objects", "human_action",
         "color", "spatial_relationship", "scene", "temporal_style", "appearance_style", "overall_consistency"]
OFFLINE = {"http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
           "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}

os.chdir(AGENT_DIR)
sys.path.insert(0, AGENT_DIR)


def fetch():
    from eval_agent_for_vbench_open import OpenEvalAgent
    from tools import GenModel
    gen = GenModel("modelscope-official")
    for tool in TOOLS:
        pairs = []
        for item in OpenEvalAgent._load_prompt_list(tool)[:3]:
            prompt, path = gen.predict(item["prompt"], f"{OUT}/{tool}")
            pair = {"prompt": prompt, "content_path": path}
            if item.get("auxiliary_info") is not None:
                pair["auxiliary_info"] = item["auxiliary_info"]
            pairs.append(pair)
        json.dump(pairs, open(f"{OUT}/{tool}/pairs.json", "w"), indent=1)
        print("fetched", tool, len(pairs), flush=True)


def eval_one(tool):
    from tools import ToolBox
    pairs = json.load(open(f"{OUT}/{tool}/pairs.json"))
    result = ToolBox().call(tool, pairs)
    score, per_video = result["score"]
    json.dump(result, open(f"{OUT}/{tool}/result.json", "w"), indent=1, default=float)
    print(f"RESULT {tool} {float(score):.4f} " + " ".join(f"{float(v['video_results']):.4f}" for v in per_video))


def eval_all(tools):
    jobs, gpus, lock, rows = list(tools), queue.Queue(), threading.Lock(), {}
    for g in range(4):
        gpus.put(g)

    def run(tool):
        g = gpus.get()
        try:
            env = {**os.environ, **OFFLINE, "CUDA_VISIBLE_DEVICES": str(g)}
            with open(f"{OUT}/{tool}/eval.log", "w") as log:
                p = subprocess.run([sys.executable, __file__, "eval1", tool], env=env, stdout=subprocess.PIPE,
                                   stderr=log, text=True)
            line = next((l for l in p.stdout.splitlines() if l.startswith("RESULT")), "")
            with lock:
                rows[tool] = (p.returncode, line[len("RESULT ") + len(tool) + 1:] if line else "")
        finally:
            gpus.put(g)

    threads = [threading.Thread(target=run, args=(t,)) for t in jobs]
    [t.start() for t in threads]
    [t.join() for t in threads]
    ok = 0
    for tool in tools:
        rc, line = rows[tool]
        ok += rc == 0 and bool(line)
        print(f"{'PASS' if rc == 0 and line else 'FAIL'} {tool:24s} rc={rc} {line}")
    print(f"CHECK {ok}/{len(tools)} tools passed offline; logs in {OUT}/<tool>/eval.log")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fetch":
        fetch()
    elif cmd == "eval1":
        eval_one(sys.argv[2])
    else:
        eval_all(sys.argv[2:] or TOOLS)
