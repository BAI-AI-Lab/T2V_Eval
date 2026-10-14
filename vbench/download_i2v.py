#!/usr/bin/env python3
"""Download what VBench-I2V needs on top of VBench 1.0, verify, and unpack. Reuses download_models.py.
Usage: python download_i2v.py [models] [data]   (default: both)"""
import os, sys, zipfile, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from download_models import download, log, CACHE, GH_RAW, MS

# co-tracker pinned to the commit VBench vendored (vbench2_beta_i2v/third_party/cotracker matches it file-for-file,
# except VBench's own visualizer.py). This is the pre-CoTracker3 main of 2024-06-28.
COTRACKER_REV = "9ed05317b794cd177674e681321780614a65e073"
COTRACKER_DIR = f"{CACHE}/cotracker_model/co-tracker"
COTRACKER_FILES = [
  ("LICENSE.md", 19332, "e395ca3e2cdebf48a6375a3c1022d10caabba7db"),
  ("cotracker/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/datasets/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/datasets/dataclass_utils.py", 6223, "11e103b6002b4ecf72b463a829fe16d31cc65cff"),
  ("cotracker/datasets/dr_dataset.py", 5202, "70af653e8852ae4b70776beba3bf12a324723f5a"),
  ("cotracker/datasets/kubric_movif_dataset.py", 16580, "366d7383e2797359500508448806f39d8b298ac5"),
  ("cotracker/datasets/tap_vid_datasets.py", 8036, "72e000177c95fb54b1dba22d2dd96e9db9f0096e"),
  ("cotracker/datasets/utils.py", 2940, "30149f1e8d6248684ae519dfba964992f7ea77b3"),
  ("cotracker/evaluation/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/evaluation/core/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/evaluation/core/eval_utils.py", 6181, "7002fa557eb4af487cf8536df87b297fd94ae236"),
  ("cotracker/evaluation/core/evaluator.py", 9236, "ffc697ec5458b6bc071cb40abbe4234bd581395f"),
  ("cotracker/evaluation/evaluate.py", 5756, "5d679d2a14250e9daa10a643d357f573ad720cf8"),
  ("cotracker/models/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/models/build_cotracker.py", 999, "1ae5f90413c9df16b7b6640d68a4502a719290c0"),
  ("cotracker/models/core/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/models/core/cotracker/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/models/core/cotracker/blocks.py", 11691, "8d61b2581be967a31f1891fe93c326d5ce7451df"),
  ("cotracker/models/core/cotracker/cotracker.py", 19797, "53178fbe067552da46224c5e09760d2c747d8e16"),
  ("cotracker/models/core/cotracker/losses.py", 2107, "2bdcc2ead92b31e4aebce77449a108793d6e5425"),
  ("cotracker/models/core/embeddings.py", 3968, "897cd5d9f41121a9692281a719a2d24914293318"),
  ("cotracker/models/core/model_utils.py", 8515, "321d1ee94d42aeae883dae62a1f5c62b8099bd65"),
  ("cotracker/models/evaluation_predictor.py", 3712, "87f8e18611e88fce4b69346d2210cf3c32d206fe"),
  ("cotracker/predictor.py", 10275, "575095bf64606cfa9b4985506d897dfb29f4cb6f"),
  ("cotracker/utils/__init__.py", 197, "5277f46157403e47fd830fc519144b97ef69d4ae"),
  ("cotracker/utils/visualizer.py", 12415, "88287c37b3f3c63d77a5698cbd8d81fd5a9ced46"),
  ("cotracker/version.py", 221, "4bdf9b49a56185f1ee87988877b5b3f1d2c36794"),
  ("hubconf.py", 1344, "da130309d1647179d1fd85b1ddc3bf7e7d7fca42"),
]
GD = "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vbench2_beta_i2v", "data")

def models():
    for path, size, sha in COTRACKER_FILES:
        download(f"{COTRACKER_DIR}/{path}", GH_RAW.format(repo="facebookresearch/co-tracker", ref=COTRACKER_REV, path=path), size, "gitsha1", sha)
    # hash = HF facebook/cotracker LFS sha256
    ck = download("cotracker_model/cotracker2.pth", MS.format(repo="facebook/cotracker", path="cotracker2.pth"), 204396415, "sha256",
                  "362f5274376d610dc987b6daf2c2fefe63e06e1835f4ec1a10d0a15c5a4eef4f")
    hub_ck = f"{CACHE}/torch/hub/checkpoints"; os.makedirs(hub_ck, exist_ok=True)
    if not os.path.lexists(f"{hub_ck}/cotracker2.pth"):
        os.symlink(ck, f"{hub_ck}/cotracker2.pth")
    # DreamSim ensemble (dreamsim>=0.2), official GitHub release; no published hash -> zip CRC check
    if os.path.exists(f"{CACHE}/dreamsim_model/.pretrained.zip.done"):
        log("OK (already unpacked)", f"{CACHE}/dreamsim_model"); return
    z = download("dreamsim_model/pretrained.zip",
                 "https://github.com/ssundaram21/dreamsim/releases/download/v0.2.0-checkpoints/dreamsim_ensemble_checkpoint.zip",
                 1261181618, "none", "")
    unzip(z, os.path.dirname(z))

def data():
    os.makedirs(DATA, exist_ok=True)
    j = download(f"{DATA}/i2v-bench-info.json", GD.format(id="1zmWs_m_A4q6YgTZwIZ230jW0ttknlGJA"), 454612, "none", "")
    json.load(open(j))
    for name, fid, size in [("origin.zip", "1qhkLCSBkzll0dkKpwlDTwLL0nxdQ4nrY", 632512065),
                            ("crop.zip", "1Y_JnYnyJ3a6QhiranoX0MQVZFcTDPekZ", 2459914664)]:
        if os.path.exists(f"{DATA}/.{name}.done"):
            log("OK (already unpacked)", f"{DATA}/{name}"); continue
        z = download(f"{DATA}/{name}", GD.format(id=fid), size, "none", "")
        unzip(z, DATA)

def unzip(z, dest):
    if not os.path.exists(z):
        log("OK (already unpacked)", z); return
    with zipfile.ZipFile(z) as zf:
        bad = zf.testzip()
        if bad: raise IOError(f"CRC error in {z}: {bad}")
        zf.extractall(dest)
        log("OK unzip", z, len(zf.namelist()), "entries, CRC verified")
    os.remove(z)
    open(os.path.join(os.path.dirname(z), "." + os.path.basename(z) + ".done"), "w").write("unpacked, CRC verified\n")

if __name__ == "__main__":
    what = set(sys.argv[1:]) or {"models", "data"}
    failed = []
    for name, fn in [("models", models), ("data", data)]:
        if name in what:
            try: fn()
            except Exception as e: log("FAIL", name, e); failed.append(name)
    log("ALL_DONE" if not failed else f"DONE_WITH_FAILURES {failed}")
