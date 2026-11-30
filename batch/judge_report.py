"""Report of a run scored by the judge (core prompt sets): score per dimension with 95% intervals, the items that
fail most often, scores per prompt, and the judge's cost.

A video's score in a dimension is the share of that dimension's items it passes (items the judge did not answer, or
the camera item when the tool could not run, are left out). A dimension's score is the mean over its videos, and
its interval comes from the same cluster bootstrap over prompts as the VBench reports (stats.py). The overall scores
are plain means of the dimensions: quality = the five quality dimensions, adherence = the other five, total = all.
"""
import collections
import json
import os

import report
import stats
import suites

DIM_ZH = {
    "visual": "画面质量", "temporal": "时序一致性", "motion": "运动质量", "physics": "物理合理性",
    "structure": "结构保真", "action": "动作与事件", "camera_style": "镜头与风格", "content": "内容完整",
    "attribute": "属性绑定", "spatial": "空间关系", "subject_fidelity": "首帧主体保真",
    "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化",
}
QUALITY = ["visual", "temporal", "motion", "physics", "structure"]
OVERALL_KEYS = {"t2v": [["total", "总分"], ["quality", "质量分"], ["adherence", "提示词遵循分"]],
                "i2v": [["total", "总分"], ["quality", "质量分"], ["adherence", "遵循与保真分"]]}
METHOD_NOTE = ("评分方法：每道题有一份是/否检查表，每一项只属于一个维度。judge 模型每个维度单独调用一次，只看到这个维度的检查项；"
               "镜头运动由工具测量（VBench-I2V 的 CoTracker 镜头分类 + RANSAC 全局运动拟合；要求固定不动时以全局拟合为准），不问 judge。一个视频在某维度的分数 = 通过的检查项占比，"
               "维度分 = 所有视频的平均。")
CI_NOTE = ("区间是 95% 区间：按提示词做聚类 bootstrap（同一提示词的几个视频算一簇，2000 次，固定随机种子；Miller, arXiv 2411.00640）。"
           "只说明换一批同类题目时分数会变化多少，不包含 judge 本身的误差；judge 和人工标注的一致度要看试点校准。")
ARROW_NOTE = "↑ 表示越高越好。"


def totals_fn(suite):
    def f(scores):
        q = [scores[d] for d in QUALITY if d in scores]
        a = [s for d, s in scores.items() if d not in QUALITY]
        mean = lambda xs: sum(xs) / len(xs) if xs else None  # noqa: E731
        return {"total": mean(list(scores.values())), "quality": mean(q), "adherence": mean(a)}
    return f


def load_results(run_dir):
    jdir = os.path.join(run_dir, "judge")
    out = []
    if not os.path.isdir(jdir):
        return out
    for f in sorted(os.listdir(jdir)):
        if f.endswith(".json") and f != "camera.json":
            try:
                out.append(json.load(open(os.path.join(jdir, f), encoding="utf-8")))
            except ValueError:
                continue
    return out


def video_dim_scores(entry, result):
    """dim -> share of passed items, over the items the video has an answer for."""
    acc = collections.defaultdict(list)
    for it in entry["items"]:
        r = result["items"].get(it["id"])
        if r and r.get("pass") is not None:
            acc[it["dim"]].append(1.0 if r["pass"] else 0.0)
    return {d: sum(v) / len(v) for d, v in acc.items()}


def current(run_dir, entries, results):
    """(results to score, stale ones): a result counts only for the video that is there now, the checklist of now
    and the judge settings of the last judge run; others (an interrupted re-judge under new settings, a replaced or
    deleted video) are left out and reported."""
    import judge
    st = judge.read_json(os.path.join(run_dir, "judge_status.json")) or {}
    sett = st.get("settings")
    ok, stale = [], []
    for r in results:
        e = entries.get(r.get("prompt_id"))
        video = os.path.join(run_dir, "videos", r.get("video") or "")
        fresh = (e is not None and os.path.isfile(video) and r.get("items_hash") == judge.items_hash(e)
                 and (not sett or r.get("settings") == sett)
                 and (not r.get("video_sha1") or r["video_sha1"] == judge.file_hash(video)))
        (ok if fresh else stale).append(r)
    return ok, stale


def clusters(run_dir, with_stale=False):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    entries = {e["id"]: e for e in json.load(open(meta["full_info"], encoding="utf-8"))}
    rows = collections.defaultdict(list)
    results, stale = current(run_dir, entries, load_results(run_dir))
    for r in results:
        e = entries.get(r.get("prompt_id"))
        if not e:
            continue
        for d, s in video_dim_scores(e, r).items():
            rows[d].append((e["id"], s))
    out = {d: stats.Clusters(v) for d, v in rows.items()}, entries, results
    return out + (stale,) if with_stale else out


def build(run_dir):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    suite = meta["suite"]
    cl, entries, results, stale = clusters(run_dir, with_stale=True)
    dims = suites.dims_of(suite, meta["full_info"])
    expected = suites.expected_per_dim(suite, meta["samples"], meta.get("per_dim"), meta["full_info"])
    have = set(os.listdir(os.path.join(run_dir, "videos"))) if os.path.isdir(os.path.join(run_dir, "videos")) else set()
    judged = {r["video"] for r in results}
    dim_ci, total_ci = stats.bootstrap({d: cl[d] for d in dims if d in cl}, totals_fn(suite))
    rows, scores = [], {}
    for d in dims:
        c = cl.get(d)
        score = c.mean if c and c.prompts else None
        if score is not None:
            scores[d] = score
        exp = expected.get(d, [])
        r = {"dimension": d, "name": DIM_ZH.get(d, d), "score": score, "ci": dim_ci.get(d), "tier": None,
             "videos_expected": len(exp), "videos_generated": sum(n in have for n in exp),
             "videos_evaluated": sum(n in judged for n in exp), "prompts": len(c.prompts) if c else 0,
             "state": "done" if score is not None else "pending"}
        if score is not None and r["prompts"] < stats.MIN_PROMPTS:
            r["ci_note"] = f"只有 {r['prompts']} 条提示词，不给区间"
        rows.append(r)
    missing = [r["dimension"] for r in rows if r["score"] is None]
    totals = totals_fn(suite)(scores) if scores and not missing else None

    # items that fail most often, and agreement between votes when there were several
    fails = collections.defaultdict(lambda: [0, 0])
    agree = [0, 0]
    skipped_camera = 0
    for res in results:
        e = entries.get(res.get("prompt_id"))
        if not e:
            continue
        for it in e["items"]:
            x = res["items"].get(it["id"]) or {}
            if x.get("skipped"):
                skipped_camera += 1
            if x.get("pass") is None:
                continue
            f = fails[it["id"]]
            f[0] += not x["pass"]
            f[1] += 1
            v = x.get("votes")
            if isinstance(v, list) and len(v) > 1:
                agree[0] += len(set(v)) == 1
                agree[1] += 1
    item_meta = {it["id"]: (e["id"], it) for e in entries.values() for it in e["items"]}
    top = sorted(((f[0] / f[1], f[1], k) for k, f in fails.items() if f[1]), reverse=True)[:20]
    top_fails = [{"item": k, "prompt": item_meta[k][0], "dim": item_meta[k][1]["dim"], "zh": item_meta[k][1]["zh"],
                  "kind": item_meta[k][1]["kind"], "fail_rate": rate, "videos": n} for rate, n, k in top if rate > 0]

    corr = correlations(entries, results, [r["dimension"] for r in rows])

    per_prompt = []
    for pid, e in entries.items():
        vids = [r for r in results if r.get("prompt_id") == pid]
        if not vids:
            continue
        ds = collections.defaultdict(list)
        for r in vids:
            for d, s in video_dim_scores(e, r).items():
                ds[d].append(s)
        per_prompt.append({"id": pid, "prompt_zh": e["prompt_zh"], "videos": len(vids),
                           "dims": {d: sum(v) / len(v) for d, v in ds.items()}})

    js = {}
    sp = os.path.join(run_dir, "judge_status.json")
    if os.path.exists(sp):
        js = json.load(open(sp))
    reasons = [f"核心题库 {suites.prompt_set_name(meta['full_info'])} + judge 评分：分数只能和同一题库、同一 judge 设置的其他运行比较，"
               "不能和 VBench 排行榜比较"]
    reasons += [x for x in meta.get("nonstandard_reasons") or [] if not x.startswith("核心题库")]  # e.g. --per-dim
    short = [r["dimension"] for r in rows if r["videos_evaluated"] < r["videos_expected"]]
    if short:
        reasons.append(f"有 {len(short)} 个维度还有视频没评完（没生成、生成失败或 judge 出错）")
    if skipped_camera:
        reasons.append(f"镜头测量工具没有跑（{skipped_camera} 项被跳过），镜头与风格只按风格项计分")
    return {"run": meta["run"], "model": meta["model"], "suite": suite, "samples": meta["samples"],
            "prompts": suites.prompt_set_name(meta["full_info"]), "per_dim": meta.get("per_dim"),
            "ratio": meta.get("ratio"), "created": meta["created"], "scorer": "judge", "standard": False,
            "nonstandard_reasons": reasons, "missing_dimensions": missing, "overall": totals,
            "overall_ci": total_ci if totals else None, "overall_keys": OVERALL_KEYS[suite], "dimensions": rows,
            "generation": report.generation_summary(run_dir), "top_fails": top_fails, "per_prompt": per_prompt,
            "vote_agreement": agree[0] / agree[1] if agree[1] else None, "correlations": corr,
            "stale_results": sorted(r.get("video") or "?" for r in stale),
            "judge": {k: js.get(k) for k in ("judge", "settings", "calls", "cost", "currency", "done", "total", "errors",
                                             "state", "fatal")}}


MIN_CORR_VIDEOS = 20


def correlations(entries, results, dims):
    """Pearson correlation between dimensions over the videos scored on both (the check that the dimensions do not
    measure the same thing). None for a pair with fewer than MIN_CORR_VIDEOS videos or no variation."""
    import numpy as np
    per = []
    for r in results:
        e = entries.get(r.get("prompt_id"))
        if e:
            per.append(video_dim_scores(e, r))
    out = {}
    for i, a in enumerate(dims):
        for b in dims[i + 1:]:
            xs = [(v[a], v[b]) for v in per if a in v and b in v]
            if len(xs) < MIN_CORR_VIDEOS:
                continue
            x = np.array(xs)
            if x[:, 0].std() == 0 or x[:, 1].std() == 0:
                continue
            out[f"{a}|{b}"] = round(float(np.corrcoef(x[:, 0], x[:, 1])[0, 1]), 3)
    return out


def pct(x):
    return "—" if x is None else f"{100 * x:.1f}"


def pct_ci(x, ci):
    return pct(x) + (f" [{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]" if ci and x is not None else "")


def markdown(r):
    kind = "文生视频" if r["suite"] == "t2v" else "图生视频"
    j = r["judge"] or {}
    st = j.get("settings") or {}
    lines = [f"# 评测报告：{r['model']}（{kind}，核心题库）", "",
             f"- 运行：`{r['run']}`，创建于 {r['created']}",
             f"- 题目：`{r['prompts']}`，每条 {r['samples']} 个视频" + (f"，输入图比例 {r['ratio']}" if r["ratio"] else ""),
             f"- judge：{j.get('judge') or '—'}（{st.get('model') or '—'}，推理强度 {st.get('reasoning_effort') or '默认'}，"
             f"每个视频 {st.get('frames') or '—'} 帧，投票 {st.get('votes') or 1} 次）；{j.get('calls') or 0} 次调用，"
             f"花费 {j.get('cost') or 0:.4f} {j.get('currency') or ''}".rstrip() + ("（按配置里的单价估算）" if j.get("cost") else ""),
             "- " + "；".join(r["nonstandard_reasons"]), ""]
    if r.get("stale_results"):
        lines += [f"- **注意**：{len(r['stale_results'])} 个视频的打分结果是旧的（judge 设置、检查表或视频本身变了，"
                  f"或视频已删除），没有算进分数，重新运行评测会补上：{', '.join(r['stale_results'][:10])}"
                  + (" ……" if len(r["stale_results"]) > 10 else ""), ""]
    if r["overall"]:
        keys = r["overall_keys"]
        lines += ["| " + " | ".join(f"{n} ↑" for _, n in keys) + " |", "|" + "---|" * len(keys),
                  "| " + " | ".join(pct_ci(r["overall"][k], (r.get("overall_ci") or {}).get(k)) for k, _ in keys) + " |",
                  ""]
    else:
        lines += [f"总分算不出来：缺少维度 {', '.join(r['missing_dimensions'])}。", ""]
    lines += ["| 维度 | 分数 ↑ [95% 区间] | 题数 | 视频（评测/生成/应有） | 说明 |", "|---|---|---|---|---|"]
    for d in r["dimensions"]:
        lines.append(f"| {d['name']} `{d['dimension']}` | {pct_ci(d['score'], d.get('ci'))} | {d['prompts']} | "
                     f"{d['videos_evaluated']}/{d['videos_generated']}/{d['videos_expected']} | {d.get('ci_note', '')} |")
    if r["top_fails"]:
        lines += ["", "## 最常不通过的检查项", "", "| 题 | 维度 | 检查项 | 不通过率 | 视频数 |", "|---|---|---|---|---|"]
        for f in r["top_fails"]:
            lines.append(f"| {f['prompt']} | {DIM_ZH.get(f['dim'], f['dim'])} | {f['zh']} | {100 * f['fail_rate']:.0f}% | "
                         f"{f['videos']} |")
    if r["per_prompt"]:
        dims = [d["dimension"] for d in r["dimensions"]]
        lines += ["", "## 每道题的分数 ↑", "", "| 题 | " + " | ".join(DIM_ZH.get(d, d) for d in dims) + " |",
                  "|---|" + "---|" * len(dims)]
        for p in r["per_prompt"]:
            lines.append(f"| {p['id']} | " + " | ".join(pct(p["dims"].get(d)) for d in dims) + " |")
    if r.get("correlations"):
        dims = [d["dimension"] for d in r["dimensions"]]
        lines += ["", "## 维度之间的相关系数（逐视频，Pearson）", "",
                  "| | " + " | ".join(DIM_ZH.get(d, d) for d in dims) + " |", "|---|" + "---|" * len(dims)]
        for a in dims:
            cells = []
            for b in dims:
                v = r["correlations"].get(f"{a}|{b}", r["correlations"].get(f"{b}|{a}"))
                cells.append("—" if a == b or v is None else f"{v:+.2f}")
            lines.append(f"| {DIM_ZH.get(a, a)} | " + " | ".join(cells) + " |")
        high = sorted(((abs(v), k) for k, v in r["correlations"].items() if abs(v) >= 0.8), reverse=True)
        lines += ["", "相关系数的绝对值 ≥ 0.8 的两个维度在这批视频上几乎同涨同跌，可以考虑合并："
                  + ("、".join(f"{DIM_ZH.get(k.split('|')[0])}–{DIM_ZH.get(k.split('|')[1])}" for _, k in high) or "没有")
                  + f"。只算两个维度都有分、且至少 {MIN_CORR_VIDEOS} 个视频的组合。"]
    if r.get("vote_agreement") is not None:
        lines += ["", f"judge 多次投票的一致率：{100 * r['vote_agreement']:.1f}%（同一检查项几次回答完全相同的比例）"]
    g = r["generation"]
    if g:
        lines += ["", f"生成：{json.dumps(g['states'], ensure_ascii=False)}"]
        for reason, n in g["failure_reasons"]:
            lines.append(f"- 失败 {n} 个：{reason}")
    lines += ["", ARROW_NOTE + "分数是百分制（通过的检查项占比 × 100）。", "", METHOD_NOTE, "", CI_NOTE]
    return "\n".join(lines) + "\n"


def write(run_dir):
    r = build(run_dir)
    json.dump(r, open(os.path.join(run_dir, "report.json"), "w"), indent=1, ensure_ascii=False)
    md = markdown(r)
    open(os.path.join(run_dir, "report.md"), "w", encoding="utf-8").write(md)
    return md


def compare(run_a, run_b):
    """Paired differences (B - A) between two judge-scored runs of the same prompt set."""
    ma = json.load(open(os.path.join(run_a, "run.json")))
    mb = json.load(open(os.path.join(run_b, "run.json")))
    if ma["suite"] != mb["suite"]:
        raise ValueError(f"different suites: {ma['suite']} vs {mb['suite']}")
    res = stats.paired(clusters(run_a)[0], clusters(run_b)[0], totals_fn(ma["suite"]))
    warnings = []
    if ma.get("full_info") != mb.get("full_info"):
        warnings.append(f"两个运行的题库不同：A {suites.prompt_set_name(ma.get('full_info'))}，"
                        f"B {suites.prompt_set_name(mb.get('full_info'))}。差值里包含题库（提示词）改动的影响，"
                        f"不能当作两个模型的差距")
    sa, sb = ({}, {})
    for d, s in ((run_a, sa), (run_b, sb)):
        p = os.path.join(d, "judge_status.json")
        if os.path.exists(p):
            s.update(json.load(open(p)).get("settings") or {})
    if sa != sb:
        warnings.append(f"两个运行的 judge 设置不同：A {sa}，B {sb}")
    if ma["samples"] != mb["samples"]:
        warnings.append(f"每条提示词的视频数不同：A {ma['samples']} 个，B {mb['samples']} 个")
    few = [d for d, x in res["dims"].items() if x["prompts_shared"] < stats.MIN_PROMPTS]
    if few:
        warnings.append(f"{len(few)} 个维度共同提示词少于 {stats.MIN_PROMPTS} 条，不给区间，也不下结论：{', '.join(few)}")
    return {"a": {"run": ma["run"], "model": ma["model"]}, "b": {"run": mb["run"], "model": mb["model"]},
            "suite": ma["suite"], "scorer": "judge", "warnings": warnings, **res}


def compare_markdown(c):
    lines = [f"# 对比：A = {c['a']['model']}（`{c['a']['run']}`），B = {c['b']['model']}（`{c['b']['run']}`）", ""]
    lines += [f"- **注意**：{w}" for w in c["warnings"]] + ([""] if c["warnings"] else [])
    names = dict(OVERALL_KEYS[c["suite"]])
    if c["totals"]:
        lines += ["| 总分 | A ↑ | B ↑ | B − A [95% 区间] | 结论 |", "|---|---|---|---|---|"]
        for k, x in c["totals"].items():
            ci = x["ci"]
            lines.append(f"| {names.get(k, k)} | {pct(x['a'])} | {pct(x['b'])} | {report.signed(x['diff'])}"
                         f"{f' [{report.signed(ci[0])}, {report.signed(ci[1])}]' if ci else ''} | {report.verdict(ci)} |")
        lines.append("")
    lines += ["| 维度 | A ↑ | B ↑ | B − A [95% 区间] | 结论 |", "|---|---|---|---|---|"]
    for d, x in c["dims"].items():
        ci = x["ci"]
        lines.append(f"| {DIM_ZH.get(d, d)} `{d}` | {pct(x['a'])} | {pct(x['b'])} | {report.signed(x['diff'])}"
                     f"{f' [{report.signed(ci[0])}, {report.signed(ci[1])}]' if ci else ''} | {report.verdict(ci)} |")
    lines += ["", ARROW_NOTE + "差值单位是百分点。区间来自配对的聚类 bootstrap，区间不含 0 才算显著。"]
    return "\n".join(lines) + "\n"
