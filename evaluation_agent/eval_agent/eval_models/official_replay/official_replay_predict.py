"""Replay the official VBench sampled videos of a model instead of generating new ones.

The Open-EA prompt agent only picks prompts from VBench_full_info.json, and VBench publishes the
videos it sampled for exactly those prompts. By default this serves the lowest-numbered official
sample of a prompt (normally `<prompt>-0.mp4`); `predict(..., sample=i)` serves sample i, which the
harness runner (t2v_agent.py) uses to draw from all 5. Videos are pulled from the Google Drive archive
by HTTP range request (see /opt/VBench/tools/remote_zip.py) and cached locally.
"""
import collections
import os
import shutil
import sys
import unicodedata

sys.path.insert(0, "/opt/VBench/tools")
from remote_zip import Archive

CACHE_DIR = os.environ.get("OFFICIAL_REPLAY_CACHE", "/opt/vbench_demo/t2v_replay")


def _key(prompt):
    # the archives were zipped on macOS: names are NFD, and prompts differing only in case share a folder
    return unicodedata.normalize("NFC", prompt).casefold()


class OfficialReplay:
    def __init__(self, archive):
        self.archive_name = archive
        self.archive = Archive(archive)
        self.index = collections.defaultdict(list)
        for name in self.archive.entries:
            if name.startswith("__MACOSX") or not name.endswith(".mp4"):
                continue
            prompt, sample = name.rsplit("/", 1)[-1][:-4].rsplit("-", 1)
            self.index[_key(prompt)].append((int(sample), name))
        for samples in self.index.values():
            samples.sort()
        self.cache = os.path.join(CACHE_DIR, archive)

    def samples(self, prompt):
        """The official sample indices that exist for this prompt."""
        return sorted({i for i, _ in self.index.get(_key(prompt), [])})  # a prompt can sit in several folders

    def predict(self, prompt, save_name, sample=None):
        if _key(prompt) not in self.index:
            raise KeyError(f"no official {self.archive_name} video for prompt: {prompt}")
        hits = self.index[_key(prompt)]
        member = hits[0][1] if sample is None else dict(hits)[sample]
        cached = os.path.join(self.cache, member)
        if not (os.path.exists(cached) and os.path.getsize(cached) == self.archive.entries[member][3]):
            self.archive.extract(member, cached)
        shutil.copyfile(cached, save_name)
