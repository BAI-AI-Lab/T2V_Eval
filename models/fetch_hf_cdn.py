"""Download LFS files of a Hugging Face repo through its CDN when huggingface.co itself is blocked.

The signed CDN URL for each file expires after about an hour, so it is read from
<dest_dir>/.urls/<file>.url on every attempt; another machine refreshes those files.
Each file is fetched in 16 MB ranges, reassembled, and checked against the LFS sha256.

usage: python fetch_hf_cdn.py <dest_dir> <file>:<size>:<sha256> [...]
"""
import hashlib
import os
import shutil
import sys
import threading
import time
import urllib.request

PART = 16 * 1024 * 1024
WORKERS = int(os.environ.get("DL_WORKERS", "8"))
UA = {"User-Agent": "curl/8"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def current_url(dest_dir, name):
    with open(f"{dest_dir}/.urls/{name}.url") as f:
        return f.read().strip()


def fetch_range(dest_dir, name, start, end, path):
    want = end - start + 1
    for t in range(1000):
        have = os.path.getsize(path) if os.path.exists(path) else 0
        if have == want:
            return
        if have > want:
            os.remove(path)
            have = 0
        try:
            req = urllib.request.Request(current_url(dest_dir, name), headers={**UA, "Range": f"bytes={start + have}-{end}"})
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "ab") as f:
                if r.status != 206:
                    raise IOError(f"status {r.status}")
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
        except Exception as e:
            # 403 means the signed URL expired; wait for the refresher to write a new one
            time.sleep(30 if "403" in str(e) else min(60, 3 * (t % 10 + 1)))
    raise IOError(f"range {start}-{end} of {name} incomplete")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def download(dest_dir, name, size, want):
    dest = f"{dest_dir}/{name}"
    if os.path.exists(dest) and os.path.getsize(dest) == size and sha256(dest) == want:
        log("OK (cached)", dest)
        return
    pdir = dest + ".parts"
    os.makedirs(pdir, exist_ok=True)
    ranges = [(i, s, min(s + PART, size) - 1) for i, s in enumerate(range(0, size, PART))]
    lock = threading.Lock()
    queue = list(ranges)
    done = [0]

    def worker():
        while True:
            with lock:
                if not queue:
                    return
                i, s, e = queue.pop(0)
            fetch_range(dest_dir, name, s, e, f"{pdir}/{i:05d}")
            with lock:
                done[0] += 1
                if done[0] % 10 == 0 or done[0] == len(ranges):
                    log(f"  {name}: {done[0]}/{len(ranges)} parts")

    threads = [threading.Thread(target=worker) for _ in range(WORKERS)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    with open(dest + ".tmp", "wb") as out:
        for i, _, _ in ranges:
            with open(f"{pdir}/{i:05d}", "rb") as f:
                shutil.copyfileobj(f, out, 1 << 22)
    got = sha256(dest + ".tmp")
    if got != want:
        os.rename(dest + ".tmp", dest + ".BAD")
        raise IOError(f"HASH MISMATCH {name}: {got} != {want}")
    os.replace(dest + ".tmp", dest)
    shutil.rmtree(pdir)
    log("OK", dest, size, "sha256 verified")


def main():
    dest_dir = sys.argv[1]
    specs = [a.split(":") for a in sys.argv[2:]]
    for name, size, want in specs:
        download(dest_dir, name, int(size), want)
    open(f"{dest_dir}/.lfs.done", "w").close()
    log("ALL_DONE")


if __name__ == "__main__":
    main()
