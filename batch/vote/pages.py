#!/usr/bin/env python3
"""Static version of the blind vote, for GitHub Pages when the vote server cannot be reached from outside.

There is no server to hand out pairs or receive answers, so the pairs are split into fixed groups and each rater is
given a group number and a seat number within the group. The page plays the group's pairs, then shows a result code
(the answers, base64) that the rater sends back by chat; import_codes.py loads the codes into the vote database and
export.py reports as usual.

What the published site holds: the blinded clips (same files and random names as prepare.py made), the prompts, and
per pair its two clip names in an order drawn here at random (so the order says nothing about which run is which).
Which clip is whose stays in <data>/private/mapping.json, which is never published.

Groups: the pairs of each suite are spread round-robin over the groups after a seeded shuffle of the prompts, so every
group has as many text-to-video as image-to-video pairs, and the two samples of a prompt land in different groups.
Each group also repeats one of its pairs at the end with the sides swapped (consistency, as in the server version).
Order and sides (plan.js): each seat gets the group's pairs in its own fixed order; pair i shows its second clip on
the left for seats where i + seat is odd, so a pair's raters alternate sides.

Run on the server: python batch/vote/pages.py --data DIR --out SITE_DIR [--groups 8] [--seed 0]
"""
import argparse
import collections
import json
import os
import random
import secrets
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "pages_static")
SUITE_ZH = {"t2v": "文生视频", "i2v": "图生视频"}


def groups_of(pairs, n_groups, seed=0):
    """[[pair, ...] per group]: per suite, prompts shuffled (seeded), sample 0 of every prompt then sample 1,
    dealt round-robin, so a prompt's samples sit n_prompts % n_groups groups apart (never together when that is
    not 0)."""
    rng = random.Random(seed)
    groups = [[] for _ in range(n_groups)]
    k = 0
    for suite in sorted({p["suite"] for p in pairs}):
        mine = [p for p in pairs if p["suite"] == suite]
        prompts = sorted({p["prompt_id"] for p in mine})
        rng.shuffle(prompts)
        order = {pid: i for i, pid in enumerate(prompts)}
        for p in sorted(mine, key=lambda p: (p["sample"], order[p["prompt_id"]])):
            groups[k % n_groups].append(p)
            k += 1
    for i, g in enumerate(groups):
        both = [key for key, n in collections.Counter((p["suite"], p["prompt_id"]) for p in g).items() if n > 1]
        if both:
            raise SystemExit(f"group {i + 1} would hold two samples of prompt {'/'.join(both[0])}; "
                             f"pick another --groups than {n_groups}")
    return groups


def site_data(mapping, n_groups, seed=0, rng=None):
    """What pairs.json holds: per group, per pair the prompt, suite, input image and the two clips in random order."""
    rng = rng or secrets.SystemRandom()
    out = []
    for g in groups_of(mapping["pairs"], n_groups, seed):
        items = []
        for p in g:
            clips = [p["clips"]["A"], p["clips"]["B"]]
            rng.shuffle(clips)
            items.append({"prompt": p["prompt_zh"], "suite": SUITE_ZH[p["suite"]],
                          "image": "c/" + p["image"] if p.get("image") else None, "clips": ["c/" + c for c in clips]})
        out.append(items)
    # a new id per deal: a page holding progress from another deal keeps the answers; a round already started ends
    # where it is and the next one is dealt from the new site
    return {"version": 1, "build": secrets.token_hex(4), "groups": out}


def same_deal(old, new):
    """Whether two pairs.json hold the same pairs in the same groups and order (which clip is left aside)."""
    def key(d):
        return [[sorted(it["clips"]) for it in g] for g in d["groups"]]
    return key(old) == key(new)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--groups", type=int, default=8)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--new-deal", action="store_true",
                    help="draw new sides and a new build id even when the groups are those already in --out")
    a = ap.parse_args(argv)
    mapping = json.load(open(os.path.join(a.data, "private", "mapping.json"), encoding="utf-8"))
    if len(mapping["pairs"]) % a.groups:
        print(f"note: {len(mapping['pairs'])} pairs do not split evenly into {a.groups} groups", file=sys.stderr)
    data = site_data(mapping, a.groups, a.seed)
    old_path = os.path.join(a.out, "pairs.json")
    if not a.new_deal and os.path.exists(old_path):
        old = json.load(open(old_path, encoding="utf-8"))
        if same_deal(old, data):
            # the same groups as the site already built: keep its sides and build id, so that progress saved in
            # browsers still resumes (a text fix need not send raters back to the start)
            for g_new, g_old in zip(data["groups"], old["groups"]):
                for it_new, it_old in zip(g_new, g_old):
                    it_new["clips"] = it_old["clips"]
            del data["build"]
            if old.get("build"):
                data["build"] = old["build"]
            print("kept the sides and build id of the pairs.json already there (--new-deal to draw new ones)")
    os.makedirs(os.path.join(a.out, "c"), exist_ok=True)
    used = {os.path.basename(x) for g in data["groups"] for it in g for x in it["clips"] + [it["image"] or ""] if x}
    for name in sorted(used):
        dst = os.path.join(a.out, "c", name)
        if not os.path.exists(dst):
            shutil.copy2(os.path.join(a.data, "clips", name), dst)  # keeps the single fixed mtime
    for name in os.listdir(os.path.join(a.out, "c")):
        if name not in used:
            os.remove(os.path.join(a.out, "c", name))
    for name in ("index.html", "plan.js", "app.js", "README.md"):
        shutil.copy(os.path.join(STATIC, name), os.path.join(a.out, name))
    shutil.copy(os.path.join(HERE, "static", "style.css"), os.path.join(a.out, "style.css"))
    with open(os.path.join(a.out, "pairs.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    open(os.path.join(a.out, ".nojekyll"), "w").close()
    sizes = [len(g) for g in data["groups"]]
    print(f"{a.out}: {len(data['groups'])} groups ({', '.join(map(str, sizes))} pairs), {len(used)} files in c/")


if __name__ == "__main__":
    main()
