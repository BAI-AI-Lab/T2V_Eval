"""Download a ModelScope model repo, checking every file against the sha256 the ModelScope API lists.

usage: python download_ms_model.py <repo, e.g. Qwen/Qwen2.5-3B-Instruct> <dest_dir>
"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, "/opt/VBench")
from download_models import download, log, MS


def main():
    repo, dest = sys.argv[1], sys.argv[2]
    api = f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Recursive=true"
    with urllib.request.urlopen(api, timeout=60) as r:
        files = [f for f in json.load(r)["Data"]["Files"] if f["Type"] == "blob"]
    os.makedirs(dest, exist_ok=True)
    json.dump(files, open(f"{dest}/.modelscope_files.json", "w"), indent=1)
    for f in sorted(files, key=lambda f: f["Size"]):
        kind = "sha256" if f.get("Sha256") else "none"
        download(f"{dest}/{f['Path']}", MS.format(repo=repo, path=f["Path"]), f["Size"], kind, f.get("Sha256"))
    open(f"{dest}/.download.done", "w").close()
    log("ALL_DONE", repo, sum(f["Size"] for f in files), "bytes")


if __name__ == "__main__":
    main()
