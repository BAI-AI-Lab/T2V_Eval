#!/usr/bin/env python3
"""Pull individual files out of a split ZIP (`zip -s`, .z01 ... .zip) or a single ZIP hosted on Google Drive,
using HTTP range requests, without downloading the whole archive. Stdlib only; CRC-checked.
  python remote_zip.py list  <name>                -> prints member names
  python remote_zip.py fetch <name> <out_dir> <names_file>   (one member name per line)"""
import json, os, struct, sys, time, urllib.request, zlib
UA = {"User-Agent": "Mozilla/5.0"}
GD = "https://drive.usercontent.google.com/download?id={}&export=download&confirm=t"
ARCHIVES = {  # official VBench-I2V sampled videos (Google Drive): segments in disk order, or {disk: id} when some are missing
    "modelscope-t2v": ["1UH2-lALFShjBywyImjDPPHTpE43eoMQE"],  # official VBench T2V sampled videos: t2v_sampled_videos/per_dimension/modelscope.zip
    # the official CogVideoX1.5 upload has 7 disks but .z05/.z06 were never uploaded; members on disks 0-3 and 6 are readable
    "CogVideoX1.5-5B-I2V": {0: "1yFxtXJzl6cFrO7HaMj8YVMDqowD6epEr", 1: "1OBZ4Icp_8WqdW2fYd-vSFUgkZwJiqzWJ", 2: "1VRCvXOAmdbzh8DFTAMzvobH38qg_UoWo",
                            3: "1gTMJCnydxL_t-N-GWlUBY5jSQD8nCTA9", 6: "1vpEZvyYfNW1I3QAdRLIsNUYnvSbMdWNp"},
    "Wan2.2-TI2V-5B": ["1TAyFylw48ien6DGSihhYy3ZEmJcgi_eE", "1QFhu84joG2471rJsXBuvfrsURs3MA_Ch", "1AuCkamojTbrTNvUgHE0GxD1gImrtdarP",
                       "1xOHcf0z8kyu4AGNfxG9ZTqavxTrzJbeC", "1jveaAA6wlbPJUD7yTOy9BDQ73usmK-WE", "1pR2per_yDZ732TlzXBSBA9fUqQxliHiT",
                       "1xyx7Kn3JUUZV5jxhlE2fsHBNM6VoFiLM", "1FF8cqNyONilYfxFGYNeV49Tq3vOepfOr", "1c6S_aWkNlZhypJT-61laY_-3i2lV_UWI",
                       "1Z45Ya2krB3rAYTjlUDIU79CWo1G9Nb-2", "1zgyB7wwQcUQMxLCXh-_Re5cYUxuC8bKM", "12IEx-xCpMrRRZfGoOrrvUhb_nYX0aThm",
                       "1Z4GNEs2YAi3LiDDInATaDx-fduYBt8of", "1QoftAgMSRqdr9w8RqIjsssjTn4ko5DG0", "168CxiJg6I-tNsxhTToxfixirsbXQw0lZ",
                       "1LBCP4rPKwvqXLImSpLWgses71u-nn0t1", "1G8mHsbScBpEAdsMl3GBNBNAlDkOp2klP", "1MPmqhrvdFHmJbIBh1cH2hS0IA1PiEeaR",
                       "1MWrFNoCzxcnJp3OvQ2nV9ySZ21m_4AKq", "158AaWzHPrjfR-LvfDi1d4vCz963d8Wpq", "1nJGJyMlW3p3J36QSJed9Y6zR_JCcvLBr",
                       "188ma1vcRtCjSKupXi4zXBbjUfHiegg1U", "1JnkYrNx4ukdhBlucSBoNcuMrOSug7znx", "1OmbVT5TnUZ7l_nPtrCh8fL65QEySet5C",
                       "128r22mKynk8p2docPnP0DxnTK_nbQpF1"],
}
CACHE = "/tmp/remote_zip_cache"

class QuotaExceeded(IOError): pass

def get(fid, a, b, tries=8):
    for t in range(tries):
        try:
            req = urllib.request.Request(GD.format(fid), headers={**UA, "Range": f"bytes={a}-{b}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                d = r.read()
            if len(d) == b - a + 1: return d
            if b"Quota exceeded" in d[:4000]:  # Drives per-file daily quota: retrying wont help for hours
                raise QuotaExceeded(f"Google Drive download quota exceeded for {fid}; it usually resets within 24 h")
            raise IOError(f"short read {len(d)} of {b - a + 1}")
        except QuotaExceeded:
            raise
        except Exception as e:
            err = e; time.sleep(3 * (t + 1))
    raise IOError(f"range {a}-{b} of {fid} failed: {err}")

def size(fid):
    req = urllib.request.Request(GD.format(fid), headers={**UA, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=60) as r: return int(r.headers["Content-Range"].split("/")[-1])

class Archive:
    def __init__(self, name):
        ids = ARCHIVES[name]
        self.ids = dict(enumerate(ids)) if isinstance(ids, list) else dict(ids); os.makedirs(CACHE, exist_ok=True)
        cf = f"{CACHE}/{name}.json"
        if os.path.exists(cf):
            c = json.load(open(cf)); self.sizes = {int(k): v for k, v in c["sizes"].items()}; self.entries = c["entries"]; return
        self.sizes = {d: size(i) for d, i in self.ids.items()}
        self.entries = self._central_directory()
        json.dump({"sizes": self.sizes, "entries": self.entries}, open(cf, "w"))

    def read(self, disk, off, n):  # n bytes starting at (disk, off), continuing into following segments
        out = b""
        while n > 0:
            if disk not in self.ids: raise IOError(f"archive segment {disk + 1} was not published")
            take = min(n, self.sizes[disk] - off)
            out += get(self.ids[disk], off, off + take - 1); n -= take; disk += 1; off = 0
        return out

    def _central_directory(self):
        last = max(self.ids); tail_n = min(self.sizes[last], 70000)
        tail = get(self.ids[last], self.sizes[last] - tail_n, self.sizes[last] - 1)
        p = tail.rfind(b"PK\x05\x06")
        _, disk_no, cd_disk, _, total, cd_size, cd_off = struct.unpack("<IHHHHII", tail[p:p + 20])
        if 0xFFFF in (cd_disk, total) or 0xFFFFFFFF in (cd_size, cd_off):  # ZIP64
            q = tail.rfind(b"PK\x06\x07", 0, p)
            _, eocd64_disk, eocd64_off, _ = struct.unpack("<IIQI", tail[q:q + 20])
            r = self.read(eocd64_disk, eocd64_off, 56)
            (_, _, _, _, _, cd_disk, _, total, cd_size, cd_off) = struct.unpack("<IQHHIIQQQQ", r)
        cd = self.read(cd_disk, cd_off, cd_size)
        entries, i = {}, 0
        while i < len(cd) and cd[i:i + 4] == b"PK\x01\x02":
            (method, crc, csize, usize, nl, xl, cl, disk, lho) = struct.unpack("<10xH4xIIIHHHH6xI", cd[i:i + 46])
            name = cd[i + 46:i + 46 + nl].decode("utf8", "replace")
            extra = cd[i + 46 + nl:i + 46 + nl + xl]; j = 0
            while j + 4 <= len(extra):
                hid, hl = struct.unpack("<HH", extra[j:j + 4]); body = extra[j + 4:j + 4 + hl]
                if hid == 1:  # zip64 extended info: only the fields that overflowed, in this order
                    k = 0
                    if usize == 0xFFFFFFFF: usize = struct.unpack("<Q", body[k:k + 8])[0]; k += 8
                    if csize == 0xFFFFFFFF: csize = struct.unpack("<Q", body[k:k + 8])[0]; k += 8
                    if lho == 0xFFFFFFFF: lho = struct.unpack("<Q", body[k:k + 8])[0]; k += 8
                    if disk == 0xFFFF: disk = struct.unpack("<I", body[k:k + 4])[0]
                j += 4 + hl
            entries[name] = [method, crc, csize, usize, disk, lho]
            i += 46 + nl + xl + cl
        return entries

    def extract(self, name, dest):
        method, crc, csize, usize, disk, lho = self.entries[name]
        h = self.read(disk, lho, 30)
        assert h[:4] == b"PK\x03\x04", "bad local header"
        nl, xl = struct.unpack("<HH", h[26:30])
        off = lho + 30 + nl + xl
        while disk in self.sizes and off >= self.sizes[disk]: off -= self.sizes[disk]; disk += 1
        data = self.read(disk, off, csize)
        if method == 8: data = zlib.decompressobj(-15).decompress(data)
        elif method != 0: raise IOError(f"unsupported compression {method}")
        if len(data) != usize or (zlib.crc32(data) & 0xFFFFFFFF) != crc: raise IOError(f"CRC/size mismatch for {name}")
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        open(dest, "wb").write(data)
        return len(data)

if __name__ == "__main__":
    cmd, name = sys.argv[1], sys.argv[2]
    a = Archive(name)
    if cmd == "list":
        for n, e in a.entries.items(): print(e[3], "ok" if e[4] in a.ids else "missing-segment", n)
    else:
        out, want = sys.argv[3], [l.strip() for l in open(sys.argv[4]) if l.strip()]
        for n in want:
            dest = os.path.join(out, os.path.basename(n))
            if os.path.exists(dest) and os.path.getsize(dest) == a.entries[n][3]: print("cached", n); continue
            print("OK", a.extract(n, dest), n, flush=True)
