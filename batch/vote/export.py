#!/usr/bin/env python3
"""Results of the blind vote (server.py): per aspect how often the raters preferred each run, B's win rate with a
95% interval (cluster bootstrap over prompts, stats.py, as in the side-by-side judge's report), how consistent the
raters were, and human.json files for the judge's report (pairwise_report.py) to measure its agreement with people.

Win rate: a vote scores 1 when B is better ("a bit" or "much"), 0.5 for "about the same", 0 when A is better, as the
judge's win rate. One vote per rater and pair (repeats only measure consistency). Interval: votes share a prompt
(both samples, every rater) and a rater (all their pairs), so each bootstrap replicate draws Poisson weights for
prompts and for raters and weighs a vote by the product (the two-way "pigeonhole" bootstrap); a few raters who vote
on everything then widen the interval as they should. The "all" rows exist only when both suites compare the same
two models in the same order.

human_<suite>.json: {"<pair>": {"overall": w, "<dimension>": w}} for the pairs at least --min-raters raters voted
on; w is the middle rater's answer (tally.labels). Each aspect is written to the judge dimensions it stands for
(tally.DIMS), so the judge's agreement on, say, physics is measured against the raters' motion-and-physics answer.
--human-into SUITE=DIR also writes it as DIR/human.json, after checking that DIR is a side-by-side comparison of the
same two runs in the same order (its meta.json); a reversed comparison would otherwise invert every label silently.

Run on the server: python batch/vote/export.py --data DIR --out DIR [--min-raters 3] [--human-into t2v=DIR ...]
"""
import argparse
import datetime
import json
import os
import sqlite3
import statistics
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import stats  # noqa: E402
import tally  # noqa: E402


def pct(x):
    return "—" if x is None else f"{100 * x:.0f}%"


def verdict(ci, prompts, a, b):
    if not ci or prompts < stats.MIN_PROMPTS:
        return "题目太少，不下结论"
    if ci[0] > 0.5:
        return f"{b} 更好"
    if ci[1] < 0.5:
        return f"{a} 更好"
    return "差别不显著"


def two_way(votes, aspect, b=stats.B, seed=stats.SEED):
    """95% interval of B's win rate, resampling prompts and raters (product of Poisson weights per vote)."""
    if len({(v["suite"], v["prompt_id"]) for v in votes}) < stats.MIN_PROMPTS:
        return None
    wp = stats.poisson_weights([f"prompt/{v['suite']}/{v['prompt_id']}" for v in votes], b, seed)
    wr = stats.poisson_weights([f"rater/{v['rater']}" for v in votes], b, seed)
    w = np.stack([wp[f"prompt/{v['suite']}/{v['prompt_id']}"] * wr[f"rater/{v['rater']}"] for v in votes])
    s = np.array([tally.score(v["b"][aspect]) for v in votes])[:, None]
    with np.errstate(invalid="ignore", divide="ignore"):
        reps = (w * s).sum(0) / w.sum(0)
    return stats.interval(reps)


def build(data, min_raters=tally.MIN_RATERS):
    mapping = json.load(open(os.path.join(data, "private", "mapping.json"), encoding="utf-8"))
    pairs = {p["pair_id"]: p for p in mapping["pairs"]}
    db = sqlite3.connect(f"file:{os.path.join(data, 'db', 'votes.sqlite')}?mode=ro", uri=True)
    rows = tally.load_rows(db, pairs)
    votes = tally.first_votes(rows)
    names = {}
    for s, m in mapping["suites"].items():
        names[s] = {side: m[side]["model"] or side for side in "AB"}
    summ = tally.summary(votes)
    if len({tuple(n.items()) for n in names.values()}) > 1:
        summ.pop("all", None)  # different models (or order) per suite: pooling would mix directions
    for suite, per in summ.items():
        vs = [v for v in votes if suite == "all" or v["suite"] == suite]
        for k in tally.ASPECTS:
            per[k]["ci"] = two_way(vs, k)
    return {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "models": names,
            "pairs": len(pairs), "pairs_per_suite": {s: sum(p["suite"] == s for p in pairs.values()) for s in names},
            "summary": summ, "labels": tally.labels(votes, min_raters), "min_raters": min_raters,
            "coverage": tally.coverage(votes, len(pairs)), "consistency": tally.consistency(rows),
            "left": tally.left_share(votes), "agreement": tally.agreement(votes),
            "raters": tally.per_rater(rows), "votes": len(votes)}


def report(r):
    names = {n for m in r["models"].values() for n in m.values()}
    m = next(iter(r["models"].values()))
    a, b = m["A"], m["B"]
    same = all(x == m for x in r["models"].values())
    lines = [f"# 盲评结果：{a} vs {b}" if same else f"# 盲评结果（{' / '.join(sorted(names))}）", ""]
    raters = [x for x in r["raters"] if x["votes"]]
    labelled = sum(len(v) for v in r["labels"].values())
    lines += [f"数据截至 {r['time'][:16].replace('T', ' ')}。{len(raters)} 人参与，共 {r['votes']} 票；"
              f"{r['pairs']} 对视频中 {labelled} 对已有至少 {r['min_raters']} 票。",
              "",
              "评分人看到的是同一条提示词、同一个样本编号下两个模型的视频，左右随机（同一对在评分人之间轮换左右），不显示模型名称；"
              "视频统一转成 1280×720、去掉声音和元数据。每人每对只计第一次的票。", ""]
    lines += [f"| 范围 | 方面 | 票数 | 题数 | {a} 更好 | 差不多 | {b} 更好 | {b} 胜率 ↑（95% 区间） | 结论 |",
              "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for suite in ("t2v", "i2v", "all"):
        if suite not in r["summary"]:
            continue
        sa, sb = (r["models"][suite]["A"], r["models"][suite]["B"]) if suite in r["models"] else (a, b)
        for k in tally.ASPECTS:
            x = r["summary"][suite][k]
            ci = x.get("ci")
            ci_s = f" [{100 * ci[0]:.0f}, {100 * ci[1]:.0f}]" if ci else ""
            lines.append(f"| {tally.SUITE_ZH[suite]} | {tally.ZH[k]} | {x['votes']} | {x['prompts']} | {x['A']} | "
                         f"{x['tie']} | {x['B']} | {pct(x['win_rate_b'])}{ci_s} | {verdict(ci, x['prompts'], sa, sb)} |")
    lines += ["",
              f"↑：{b} 胜率越高越说明 {b} 更好（{b} 更好记 1，差不多记 0.5，{a} 更好记 0），50% 表示两者相当；"
              f"区间整体高于 50% 才算 {b} 更好，整体低于 50% 才算 {a} 更好。区间用双向自助法，同时对提示词和评分人"
              f"重抽样（同一提示词的票、同一个人的票各自相关），题数少于 {stats.MIN_PROMPTS} 不下结论。", ""]
    c, lf, ag = r["consistency"], r["left"], r["agreement"]
    secs = [x["median_seconds"] for x in raters if x["median_seconds"] is not None]
    per = sorted(x["votes"] for x in raters)
    lines += ["## 评分质量", "",
              "| 指标 | 数值 | 说明 |", "|---|---:|---|",
              f"| 重复题一致率 ↑ | {pct(c['rate'])}（{c['same']}/{c['repeats']}） | 同一人隔几题再看同一对（左右重新随机），"
              f"整体结论相同的比例；结论反过来的 {c['opposite']} 次 |",
              f"| 选左边的比例 | {pct(lf['rate'])}（{lf['left']}/{lf['votes']}） | 整体方面不是「差不多」的票中选左边的比例，"
              "接近 50% 说明没有位置偏好 |",
              f"| 评分人之间一致率 ↑ | {pct(ag['rate'])}（{ag['same']}/{ag['comparisons']}） | 同一对的任意两人整体结论相同的比例 |",
              f"| 每人票数 | {per[0] if per else 0}–{per[-1] if per else 0}，中位 {statistics.median(per) if per else 0:g} | |",
              f"| 每对用时（中位） | {statistics.median(secs):.0f} 秒 | 从页面给出这一对到提交（每人的中位数再取中位） |"
              if secs
              else "| 每对用时（中位） | — | |",
              "", "↑：越高越好。没有箭头的是描述性数字。", ""]
    lines += ["## 与 judge 对照", "",
              f"human_t2v.json / human_i2v.json 收录至少 {r['min_raters']} 人评过的对，每个方面写成它对应的 judge 维度"
              "（取中间那个人的结论）：", ""]
    for suite in ("t2v", "i2v"):
        if suite in r["models"]:
            lines.append(f"- {tally.SUITE_ZH[suite]}：" + "；".join(
                f"{tally.ZH[k]} → {', '.join(ds)}" for k, ds in tally.DIMS[suite].items()) + "；整体 → overall")
    lines += ["", "用 `--human-into <类型>=<横评输出目录>` 写成那里的 human.json（会先核对两个运行和顺序），"
              "再重新生成横评报告，即可得到 judge 与人的一致率。", ""]
    return "\n".join(lines)


def check_into(data, suite, out, labels):
    """Why <out> must not get these labels as human.json, or None: it must be a side-by-side comparison of the same
    runs in the same order (meta.json), and every labelled pair it judged must have the same two videos (pairs/<pair>
    .json sha1), so a reversed comparison or a run regenerated in the same folder is refused."""
    mapping = json.load(open(os.path.join(data, "private", "mapping.json"), encoding="utf-8"))
    m = mapping["suites"].get(suite)
    if not m:
        return f"the vote has no {suite} pairs"
    try:
        meta = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return f"{out}/meta.json not readable; is it a pairwise.py output directory?"
    same = lambda x, y: os.path.realpath(x) == os.path.realpath(y)  # noqa: E731
    ok = same((meta.get("a") or {}).get("dir") or "?", m["A"]["run"]) and \
        same((meta.get("b") or {}).get("dir") or "?", m["B"]["run"])
    if meta.get("suite") != suite or not ok:
        return (f"{out} compares {(meta.get('a') or {}).get('dir')} (A) vs {(meta.get('b') or {}).get('dir')} (B), "
                f"the vote {m['A']['run']} (A) vs {m['B']['run']} (B)")
    sha = {p["pair"]: p.get("sha1") for p in mapping["pairs"] if p["suite"] == suite}
    for pair in labels:
        try:
            rec = json.load(open(os.path.join(out, "pairs", pair + ".json"), encoding="utf-8"))
        except FileNotFoundError:
            continue  # the judge has not judged this pair: the report will not use its label
        except (OSError, ValueError) as e:
            return f"{out}/pairs/{pair}.json not readable: {e}"
        if rec.get("sha1") != sha.get(pair):
            return f"{pair}: the judge saw other videos than the raters ({rec.get('sha1')} vs {sha.get(pair)})"
    return None


def write_human(out, labels, overwrite=False):
    """<out>/human.json, never through a symbolic link, and never over an existing file unless overwrite."""
    path = os.path.join(out, "human.json")
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_TRUNC if overwrite else os.O_EXCL)
    try:
        fd = os.open(path, flags, 0o644)
    except FileExistsError:
        sys.exit(f"{path} exists (pass --overwrite to replace it)")
    except OSError as e:
        sys.exit(f"{path}: {e.strerror} (a symbolic link?)")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False, indent=1, sort_keys=True)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-raters", type=int, default=tally.MIN_RATERS)
    ap.add_argument("--human-into", action="append", default=[], metavar="SUITE=DIR",
                    help="also write the labels as DIR/human.json (DIR: pairwise.py output of the same runs)")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing human.json")
    a = ap.parse_args(argv)
    into = []
    for x in a.human_into:
        suite, sep, d = x.partition("=")
        if not sep or not d:
            sys.exit(f"--human-into wants SUITE=DIR, got {x}")
        into.append((suite, d))
    r = build(a.data, a.min_raters)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "report.md"), "w", encoding="utf-8") as f:
        f.write(report(r))
    for suite in r["models"]:
        with open(os.path.join(a.out, f"human_{suite}.json"), "w", encoding="utf-8") as f:
            json.dump(r["labels"].get(suite, {}), f, ensure_ascii=False, indent=1, sort_keys=True)
    print(f"{r['votes']} votes -> {a.out}/report.md, summary.json, " +
          ", ".join(f"human_{s}.json ({len(r['labels'].get(s, {}))} pairs)" for s in r["models"]))
    for suite, d in into:  # every target is checked before any is written
        why = check_into(a.data, suite, d, r["labels"].get(suite, {}))
        if why:
            sys.exit(f"--human-into {suite}: {why}")
    for suite, d in into:
        print("  ->", write_human(d, r["labels"].get(suite, {}), a.overwrite))
    return r


if __name__ == "__main__":
    main()
