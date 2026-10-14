"""Apply the server-local patches to the Evaluation Agent checkout (idempotent; originals in .orig_upstream/)."""
import os
import shutil

ROOT = os.environ.get("EA_ROOT", "/opt/Evaluation-Agent")
FILES = ["eval_agent/tools.py", "eval_agent/eval_tools/vbench/aesthetic_quality.py",
         "eval_agent/eval_tools/vbench/appearance_style.py"]


def patch(path, old, new):
    s = open(path).read()
    if new in s:
        return
    assert s.count(old) == 1, (path, old)
    open(path, "w").write(s.replace(old, new))


os.chdir(ROOT)
for f in FILES:
    backup = f".orig_upstream/{f}"
    os.makedirs(os.path.dirname(backup), exist_ok=True)
    if not os.path.exists(backup):
        shutil.copy2(f, backup)

# 1. register the replay "model" that serves VBench's own sampled ModelScope videos
old = """            from eval_models.show1.show1_predict import Show1
            self.predictor = Show1()
"""
patch("eval_agent/tools.py", old, old + """        elif model_name == "modelscope-official":
            # not a generator: serves VBench's own sampled ModelScope videos for the chosen prompts
            from eval_models.official_replay.official_replay_predict import OfficialReplay
            self.predictor = OfficialReplay("modelscope-t2v")
""")

# 2-3. load CLIP from the local VBench cache instead of downloading it into ~/.cache/clip
patch("eval_agent/eval_tools/vbench/aesthetic_quality.py",
      "    vit_path = 'ViT-L/14'\n",
      "    vit_path = f'{CACHE_DIR}/clip_model/ViT-L-14.pt'\n")
imp = "from vbench.utils import load_video, load_dimension_info, clip_transform, read_frames_decord_by_fps, clip_transform_Image\n"
patch("eval_agent/eval_tools/vbench/appearance_style.py", imp, imp.rstrip("\n") + ", CACHE_DIR\n")
patch("eval_agent/eval_tools/vbench/appearance_style.py",
      "    submodules_list = {\"name\": 'ViT-B/32'}\n",
      "    submodules_list = {\"name\": f'{CACHE_DIR}/clip_model/ViT-B-32.pt'}\n")
# 4. register run:<name>, which serves the videos of a finished t2v-batch run
old = """            self.predictor = OfficialReplay("modelscope-t2v")
"""
patch("eval_agent/tools.py", old, old + """        elif model_name.startswith("run:"):
            # not a generator: serves the videos of a finished t2v-batch run (/opt/t2v_runs/<name>)
            from eval_models.run_replay.run_replay_predict import RunReplay
            self.predictor = RunReplay(model_name[len("run:"):])
""")
print("patched")
