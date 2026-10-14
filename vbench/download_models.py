#!/usr/bin/env python3
"""Download VBench pretrained weights into $VBENCH_CACHE_DIR from domestic mirrors, verify against official hashes.
Parallel HTTP range download, resumable per part. Stdlib only."""
import hashlib, os, sys, threading, time, urllib.request, zipfile, shutil, json

CACHE = os.environ.get("VBENCH_CACHE_DIR", "/opt/vbench_cache")
MS = "https://www.modelscope.cn/models/{repo}/resolve/master/{path}"
GH_RAW = "https://raw.githubusercontent.com/{repo}/{ref}/{path}"
BERT_REV = "86b5e0934494bd15c9632b12f734a8a67f723594"   # google-bert/bert-base-uncased main on HF
BERT_DIR = f"{CACHE}/hf/hub/models--bert-base-uncased/snapshots/{BERT_REV}"

# (dest, url, size, hash_kind, hash, source_note)
#   hash_kind: sha256 (official LFS/sha256) | gitsha1 (official git blob id) | none (official source, no published hash)
FILES = [
  ("clip_model/ViT-B-32.pt", MS.format(repo="user66666666/vbench", path="clip_model/ViT-B-32.pt"), 353976522, "sha256",
   "40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af", "hash = OpenAI CLIP official URL path"),
  ("clip_model/ViT-L-14.pt", MS.format(repo="user66666666/vbench", path="clip_model/ViT-L-14.pt"), 932768134, "sha256",
   "b8cca3fd41ae0c99ba7e8951adf17d267cdb84cd88be6f7c2e0eca1737a03836", "hash = OpenAI CLIP official URL path"),
  ("amt_model/amt-s.pth", MS.format(repo="user66666666/vbench", path="amt_model/amt-s.pth"), 12038359, "sha256",
   "07e7e03405c213fe4405678db9b42d05671e48c56faf6a441b99bb0047d3cf77", "hash = HF lalala125/AMT"),
  ("pyiqa_model/musiq_spaq_ckpt-358bb6af.pth", MS.format(repo="user66666666/vbench", path="pyiqa_model/musiq_spaq_ckpt-358bb6af.pth"), 108610983, "sha256",
   "358bb6af275e28ea56821d44fb55c6cb83645db11f394d3ad65b2d149965ab50", "hash = HF chaofengc/IQA-PyTorch-Weights"),
  ("grit_model/grit_b_densecap_objectdet.pth", MS.format(repo="OpenGVLab/VBench_Used_Models", path="grit_b_densecap_objectdet.pth"), 417381733, "sha256",
   "53b6e9b3fd948eac55b574c9b6f94ad0743dff46ba449df7ac2d33009ee92ef1", "hash = HF OpenGVLab/VBench_Used_Models"),
  ("umt_model/l16_ptk710_ftk710_ftk400_f16_res224.pth", MS.format(repo="OpenGVLab/VBench_Used_Models", path="l16_ptk710_ftk710_ftk400_f16_res224.pth"), 607024201, "sha256",
   "bfee78a03bf806fbc0c216309e8f92792011b7db6556fa860e9d869c1e69fecd", "hash = HF OpenGVLab/VBench_Used_Models"),
  ("ViCLIP/ViClip-InternVid-10M-FLT.pth", MS.format(repo="OpenGVLab/VBench_Used_Models", path="ViClip-InternVid-10M-FLT.pth"), 1710545812, "sha256",
   "7a4d6ad6eac6632db3693f4b97f9f8f6445b65b1e139a6fc6686150522238c56", "hash = HF OpenGVLab/VBench_Used_Models"),
  ("caption_model/tag2text_swin_14m.pth", MS.format(repo="hawkzou/tag2text", path="tag2text_swin_14m.pth"), 4478705095, "sha256",
   "4ce96f0ce98f940a6680d567f66a38ccc9ca8c4e638e5f5c5c2e881a0e3502ac", "hash = HF space xinyu1205/recognize-anything"),
  ("dino_model/dino_vitbase16_pretrain.pth", "https://dl.fbaipublicfiles.com/dino/dino_vitbase16_pretrain/dino_vitbase16_pretrain.pth", 343242485, "none",
   "", "official Meta URL"),
  ("raft_model/models.zip", "https://dl.dropboxusercontent.com/s/4j4z58wuv8o0mfz/models.zip", None, "none", "", "official RAFT URL"),
  ("aesthetic_model/emb_reader/sa_0_4_vit_l_14_linear.pth", GH_RAW.format(repo="LAION-AI/aesthetic-predictor", ref="main", path="sa_0_4_vit_l_14_linear.pth"), None, "none", "", "official LAION repo"),
  ("dino_model/facebookresearch_dino_main/hubconf.py", GH_RAW.format(repo="facebookresearch/dino", ref="main", path="hubconf.py"), None, "none", "", "official DINO repo"),
  ("dino_model/facebookresearch_dino_main/vision_transformer.py", GH_RAW.format(repo="facebookresearch/dino", ref="main", path="vision_transformer.py"), None, "none", "", "official DINO repo"),
  ("dino_model/facebookresearch_dino_main/utils.py", GH_RAW.format(repo="facebookresearch/dino", ref="main", path="utils.py"), None, "none", "", "official DINO repo"),
  ("dino_model/facebookresearch_dino_main/LICENSE", GH_RAW.format(repo="facebookresearch/dino", ref="main", path="LICENSE"), None, "none", "", "official DINO repo"),
]
for name, size, sha1 in [("config.json", 570, "45a2321a7ecfdaaf60a6c1fd7f5463994cc8907d"),
                         ("tokenizer.json", 466062, "949a6f013d67eb8a5b4b5b46026217b888021b88"),
                         ("tokenizer_config.json", 48, "e5c73d8a50df1f56fb5b0b8002d7cf4010afdccb"),
                         ("vocab.txt", 231508, "fb140275c155a9c7c5a3b3e0e77a9e839594a938")]:
    FILES.append((f"{BERT_DIR}/{name}", MS.format(repo="AI-ModelScope/bert-base-uncased", path=name), size, "gitsha1", sha1, "hash = HF google-bert/bert-base-uncased"))
FILES.append((f"{BERT_DIR}/model.safetensors", MS.format(repo="AI-ModelScope/bert-base-uncased", path="model.safetensors"), 440449768, "sha256",
              "68d45e234eb4a928074dfd868cead0219ab85354cc53d20e772753c6bb9169d3", "hash = HF google-bert/bert-base-uncased"))

UA = {"User-Agent": "vbench-setup/1.0"}
PART = 16 * 1024 * 1024

def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)

def head_size(url):
    req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        cr = r.headers.get("Content-Range")
        if cr and "/" in cr:
            return int(cr.split("/")[-1])
        return None

def fetch_range(url, start, end, path, tries=30):
    want = end - start + 1
    for t in range(tries):
        have = os.path.getsize(path) if os.path.exists(path) else 0
        if have == want:
            return
        if have > want:
            os.remove(path); have = 0
        try:
            req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={start+have}-{end}"})
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "ab") as f:
                if r.status != 206:
                    raise IOError(f"status {r.status}")
                while True:
                    b = r.read(1 << 20)
                    if not b: break
                    f.write(b)
        except Exception as e:
            time.sleep(min(60, 3 * (t + 1)))
    if os.path.getsize(path) != want:
        raise IOError(f"range {start}-{end} incomplete for {url}")

def fetch_whole(url, dest, tries=20):
    for t in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r, open(dest + ".tmp", "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            os.replace(dest + ".tmp", dest); return
        except Exception as e:
            log("  retry", t + 1, os.path.basename(dest), e); time.sleep(min(60, 3 * (t + 1)))
    raise IOError(f"failed {url}")

def digest(path, kind):
    if kind == "gitsha1":
        h = hashlib.sha1(); h.update(b"blob %d\0" % os.path.getsize(path))
    else:
        h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""): h.update(b)
    return h.hexdigest()

def download(dest, url, size, kind, want, workers=int(os.environ.get('DL_WORKERS', '8'))):
    if not dest.startswith("/"): dest = f"{CACHE}/{dest}"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.exists(dest) and (size is None or os.path.getsize(dest) == size) and (kind == "none" or digest(dest, kind) == want):
        log("OK (cached)", dest); return dest
    if size is None:
        try: size = head_size(url)
        except Exception: size = None
    if size is None or size < 4 * PART:
        fetch_whole(url, dest)
    else:
        pdir = dest + ".parts"; os.makedirs(pdir, exist_ok=True)
        ranges = [(i, s, min(s + PART, size) - 1) for i, s in enumerate(range(0, size, PART))]
        lock = threading.Lock(); queue = list(ranges); done = [0]
        def worker():
            while True:
                with lock:
                    if not queue: return
                    i, s, e = queue.pop(0)
                fetch_range(url, s, e, f"{pdir}/{i:05d}")
                with lock:
                    done[0] += 1
                    if done[0] % 10 == 0 or done[0] == len(ranges):
                        log(f"  {os.path.basename(dest)}: {done[0]}/{len(ranges)} parts")
        ths = [threading.Thread(target=worker) for _ in range(workers)]
        [t.start() for t in ths]; [t.join() for t in ths]
        with open(dest + ".tmp", "wb") as out:
            for i, _, _ in ranges:
                with open(f"{pdir}/{i:05d}", "rb") as f: shutil.copyfileobj(f, out, 1 << 22)
        os.replace(dest + ".tmp", dest); shutil.rmtree(pdir)
    if size is not None and os.path.getsize(dest) != size:
        raise IOError(f"size mismatch {dest}: {os.path.getsize(dest)} != {size}")
    if kind != "none":
        got = digest(dest, kind)
        if got != want:
            os.rename(dest, dest + ".BAD")
            raise IOError(f"HASH MISMATCH {dest}: {got} != {want}")
    log("OK", dest, os.path.getsize(dest), (kind + " verified") if kind != "none" else "(official source)")
    return dest

def main():
    only = set(sys.argv[1:])
    failed = []
    # small files first, then big ones (smallest first so most dimensions become usable early)
    order = sorted(FILES, key=lambda x: (x[2] or 0))
    for dest, url, size, kind, want, note in order:
        if only and not any(o in dest for o in only): continue
        try:
            log("GET", dest, "<-", url, f"[{note}]")
            download(dest, url, size, kind, want)
        except Exception as e:
            log("FAIL", dest, e); failed.append(dest)
    # RAFT zip -> models/raft-things.pth
    z = f"{CACHE}/raft_model/models.zip"
    if os.path.exists(z):
        try:
            with zipfile.ZipFile(z) as zf: zf.extractall(f"{CACHE}/raft_model/")
            os.remove(z); log("OK unzip RAFT ->", os.listdir(f"{CACHE}/raft_model/models"))
        except Exception as e:
            log("FAIL unzip RAFT", e); failed.append(z)
    # HF cache ref for bert-base-uncased
    os.makedirs(f"{CACHE}/hf/hub/models--bert-base-uncased/refs", exist_ok=True)
    open(f"{CACHE}/hf/hub/models--bert-base-uncased/refs/main", "w").write(BERT_REV)
    # torch.hub checkpoint location used by DINO hubconf (pretrained=True)
    ck = f"{CACHE}/torch/hub/checkpoints"; os.makedirs(ck, exist_ok=True)
    link = f"{ck}/dino_vitbase16_pretrain.pth"
    if not os.path.lexists(link):
        os.symlink(f"{CACHE}/dino_model/dino_vitbase16_pretrain.pth", link)
    log("ALL_DONE" if not failed else f"DONE_WITH_FAILURES {failed}")

if __name__ == "__main__":
    main()
