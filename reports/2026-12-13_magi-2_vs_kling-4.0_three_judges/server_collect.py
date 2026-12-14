"""Collect the three evaluations of MAGI-2 vs Kling 4.0 into paper_data.json (pair ids and scores only;
screen positions are kept only as per-suite counts, so the file does not reveal which side showed which model).
Run on the evaluation machine: server_collect.py CLAUDE_RUNS VOTE_MAPPING VOTE_RESULTS_DIR ASTRA_DIR OUT.json
Sign convention everywhere: +1/+2 = MAGI-2 better, -1/-2 = Kling 4.0 better, 0 = tie / no difference."""
import json, glob, os, sys
claude_root, mapping, vote_dir, astra_dir, out = sys.argv[1:6]
SUITES = ("t2v", "i2v")
pairs = {}
def rec(suite, pid):
    return pairs.setdefault(f"{suite}/{pid}", {"suite": suite, "prompt": pid.rsplit("-", 1)[0], "sample": int(pid.rsplit("-", 1)[1])})
# Claude pairwise judge: video A = Kling 4.0, video B = MAGI-2, both orderings per dimension
for suite in SUITES:
    for f in sorted(glob.glob(f"{claude_root}/pairwise/*_{suite}_*/pairs/*.json")):
        r = json.load(open(f)); pid = os.path.basename(f)[:-5]
        d = {}
        for k, v in r["dims"].items():
            w = v.get("winner")
            d[k] = {"w": {"A": -1, "B": 1, "tie": 0}.get(w), "strength": v.get("strength"), "consistent": v.get("consistent"), "flip": v.get("flip")}
        rec(suite, pid)["claude"] = d
# human blind vote: rater files p*.txt in name order; one duplicate rater file (link #4) is excluded; raters numbered 1.. in that order
m = json.load(open(mapping))
clip = {p["clips"][s].split(".")[0]: (p["pair_id"], s) for p in m["pairs"] for s in "AB"}   # A = Kling, B = MAGI-2
files = [f for f in sorted(glob.glob(f"{vote_dir}/p*.txt")) if json.loads(open(f, encoding="utf-8-sig").readline().split(" ", 1)[1])["p"] != 4]
for ri, f in enumerate(files, 1):
    L = open(f, encoding="utf-8-sig").read().splitlines()
    seen = {}
    for l in L[3:]:
        x = l.split("\t")
        if x[9] != "-": continue              # skipped by the rater (e.g. "play": the video would not play) = not rated
        pl, sl = clip[x[1]]; pr, sr = clip[x[2]]
        assert pl == pr and sl != sr
        s = 1 if sr == "B" else -1            # slider +2 = right better; right = MAGI-2 -> positive = MAGI-2
        v = [s * int(t) for t in x[5:9]]
        suite, pid = pl.split("/")
        if pl in seen:
            rec(suite, pid).setdefault("human_repeat", []).append({"rater": ri, "first": seen[pl], "second": v})
        else:
            seen[pl] = v; rec(suite, pid).setdefault("human", []).append({"rater": ri, "s": v, "magi_right": sr == "B"})
# GPT-6.3 Astra independent blind review: key.json order = LOGBOOK order; code letters per item (L/R upper = clearly, lower = slightly, '=' tie)
key = json.load(open(f"{astra_dir}/key.json"))
lines = open(f"{astra_dir}/LOGBOOK.md", encoding="utf-8").read().splitlines()[1:]
assert len(key) == len(lines) == 120
for k, l in zip(key, lines):
    _, num, _, code, _ = l.split(" ", 4)
    top_magi = k["L"] == "magi2"
    v = [(1 if (c.lower() == "l") == top_magi else -1) * (0 if c == "=" else 2 if c.isupper() else 1) for c in code]
    suite = "t2v" if k["sample"].startswith("t") else "i2v"
    rec(suite, k["sample"])["astra"] = {"s": v, "magi_top": top_magi, "picked_top": code[0] in "lL", "tie": code[0] == "="}
# position tests: 2x2 counts per suite (where MAGI-2 was shown x which side the evaluator picked), then drop per-pair positions
def position(pairs):
    pos = {}
    for key, p in pairs.items():
        q = pos.setdefault(p["suite"], {"human": {"magi_right": [0, 0], "magi_left": [0, 0]}, "astra": {"magi_top": [0, 0], "kling_top": [0, 0]}})
        for r in p.get("human", []):
            if r["s"][0]:
                c = q["human"]["magi_right" if r["magi_right"] else "magi_left"]; c[0] += 1; c[1] += (r["s"][0] > 0) == r["magi_right"]
        a = p.get("astra")
        if a and not a["tie"]:
            c = q["astra"]["magi_top" if a["magi_top"] else "kling_top"]; c[0] += 1; c[1] += a["picked_top"]
    for p in pairs.values():
        for r in p.get("human", []): r.pop("magi_right", None)
        if "astra" in p: p["astra"] = {"s": p["astra"]["s"]}
    return pos   # each cell: [decisive ratings, picked right (human) / picked top (astra)]
pos = position(pairs)
json.dump({"pairs": pairs, "position": pos, "astra_dense_frames": 5}, open(out, "w"), ensure_ascii=False, indent=1, sort_keys=True)
print(len(pairs), "pairs;", sum("claude" in p for p in pairs.values()), "claude,", sum("human" in p for p in pairs.values()), "human,", sum("astra" in p for p in pairs.values()), "astra")
