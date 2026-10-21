"""Replay the videos of a finished t2v-batch run (model name `run:<run name>`), so Open-EA can answer questions
about a model that was batch-generated without calling its API again.

For each prompt the agent picks, this serves the lowest-numbered video of that prompt from
/opt/t2v_runs/<run>/videos/ (VBench naming, `<prompt>-<i>.mp4`); `predict(..., sample=i)` serves
sample i (the harness runner, t2v_agent.py, draws from all of them). Only T2V runs over the whole prompt list
are useful: the agent can pick any VBench prompt.
"""
import collections
import os
import re
import shutil
import unicodedata

RUNS = os.environ.get("T2V_RUNS_DIR", "/opt/t2v_runs")


def _key(prompt):
    return unicodedata.normalize("NFC", prompt).casefold()


class RunReplay:
    def __init__(self, run):
        self.run = run
        self.videos = os.path.join(RUNS, run, "videos")
        if not os.path.isdir(self.videos):
            raise FileNotFoundError(f"no batch run {run} (looked in {self.videos})")
        self.index = collections.defaultdict(list)
        for name in os.listdir(self.videos):
            m = re.match(r"^(.*)-(\d+)\.mp4$", name)
            if m:
                self.index[_key(m.group(1))].append((int(m.group(2)), name))
        for samples in self.index.values():
            samples.sort()

    def samples(self, prompt):
        """The sample indices this run has a video for."""
        return sorted({i for i, _ in self.index.get(_key(prompt), [])})  # a prompt can sit in several folders

    def predict(self, prompt, save_name, sample=None):
        hits = self.index.get(_key(prompt))
        if not hits:
            raise KeyError(f"batch run {self.run} has no video for prompt: {prompt} "
                           "(it failed, or the run covered only part of the prompt list)")
        name = hits[0][1] if sample is None else dict(hits)[sample]
        shutil.copyfile(os.path.join(self.videos, name), save_name)
