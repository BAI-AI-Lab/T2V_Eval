"""Report of a run: score, tier and coverage per dimension, plus VBench's overall scores (T2V: Total / Quality /
Semantic; I2V: Total / I2V / Quality), computed with VBench's own scripts/cal_*_final_score.py.
Overall scores need every dimension; with one missing they are left out rather than counted as 0.

Every score has a 95% interval from a cluster bootstrap over prompts (stats.py), and the dimensions that recent
studies found saturated or barely better than chance on current models are marked "sanity check only".
`compare(a, b)` gives paired differences between two runs over the same prompts."""
import collections
import json
import os
import sys

import stats
import suites
from bench_eval import result_file

TIERS_TSV = os.environ.get("T2V_TIERS", "/opt/Evaluation-Agent/eval_agent/vbench_dimension_scores.tsv")
DIM_ZH = {
    "subject_consistency": "主体一致性", "background_consistency": "背景一致性", "temporal_flickering": "时间闪烁",
    "motion_smoothness": "运动平滑度", "dynamic_degree": "动态程度", "aesthetic_quality": "美学质量",
    "imaging_quality": "成像质量", "object_class": "物体类别", "multiple_objects": "多物体", "human_action": "人物动作",
    "color": "颜色", "spatial_relationship": "空间关系", "scene": "场景", "temporal_style": "时间风格",
    "appearance_style": "外观风格", "overall_consistency": "整体一致性", "i2v_subject": "主体与输入图一致",
    "i2v_background": "背景与输入图一致", "camera_motion": "镜头运动",
}


# Dimensions whose VBench metric no longer separates current models. Kept in the report and in VBench's overall
# score (so it stays comparable with the leaderboard), but flagged so nobody ranks models on them.
# UVE (Liu et al., arXiv 2503.09949, Table 4): accuracy of VBench's own metric at telling a better video from a worse
# one in single-video rating, on videos of 2024-25 models. VideoScore (He et al., arXiv 2406.15252): "most models have
# subject/background consistency scores over 97% in VBench".
SANITY_ONLY = {
    "subject_consistency": "UVE：DINO 指标判断视频好坏的准确率 54.0%（随机 48.2%）",
    "motion_smoothness": "UVE：AMT 指标的准确率 50.2%（随机 46.2%）",
    "overall_consistency": "UVE：ViCLIP 指标的准确率 54.4%（随机 48.6%）",
    "background_consistency": "VideoScore：多数模型都在 97% 以上，已饱和",
}
SANITY_NOTE = ("标「仅作检查」的维度，在近期模型上已经饱和，或者判断视频好坏的准确率接近随机"
               "（UVE, arXiv 2503.09949 表 4；VideoScore, arXiv 2406.15252）。它们仍然计入 VBench 总分，以便和排行榜比较，"
               "但不要用它们来区分模型。")
CI_NOTE = ("区间是 95% 区间：按提示词做聚类 bootstrap（同一提示词的几个视频算一簇，2000 次，固定随机种子），"
           "方法见 Miller, Adding Error Bars to Evals, arXiv 2411.00640。只说明换一批同类题目时分数会变化多少，不包含评测模型本身的误差。")


def tiers():
    out = {}
    if not os.path.exists(TIERS_TSV):
        return out
    with open(TIERS_TSV, encoding="utf-8") as f:
        labels = f.readline().rstrip("\n").split("\t")[1:]
        for line in f:
            cells = line.rstrip("\n").split("\t")
            if len(cells) > 1:
                out[cells[0].strip().lower().replace(" ", "_")] = [
                    (lab, float(c.strip().strip("[)").split(",")[0])) for lab, c in zip(labels, cells[1:])]
    return out


def tier_of(table, dim, score):
    if dim not in table or score is None:
        return None
    return next((lab for lab, low in table[dim] if score >= low), table[dim][-1][0])


def totals_fn(suite):
    return lambda scores: overall(suite, scores)


def clusters(run_dir, suite):
    """dim -> stats.Clusters from the per-video results of every evaluated dimension."""
    out = {}
    for d in suites.dims_of(suite):
        rf = result_file(os.path.join(run_dir, "eval", d))
        if rf:
            official, rows = stats.per_video(rf, d)
            if rows:
                out[d] = stats.Clusters(rows, official)
    return out


def overall(suite, scores):
    sys.path.insert(0, os.path.join(suites.VBENCH, "scripts"))
    if suite == "t2v":
        import cal_final_score as c
        n = c.get_nomalized_score({d.replace("_", " "): s for d, s in scores.items()})
        q, s = c.get_quality_score(n), c.get_semantic_score(n)
        return {"total": c.get_final_score(q, s), "quality": q, "semantic": s}
    import cal_i2v_final_score as c
    from constant import I2VKEY
    n = c.get_nomalized_score({I2VKEY[d]: s for d, s in scores.items()})
    q, i = c.get_i2v_quality_score(n), c.get_i2v_score(n)
    return {"total": c.get_final_score(q, i), "i2v": i, "quality": q}


def generation_summary(run_dir):
    path = os.path.join(run_dir, "manifest.jsonl")
    if not os.path.exists(path):
        return {}
    last = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        last[e["file"]] = e
    states = collections.Counter(e["event"] for e in last.values())
    reasons = collections.Counter(e.get("reason", "")[:120] for e in last.values() if e["event"] == "failed")
    return {"states": dict(states), "failure_reasons": reasons.most_common(5),
            "failed_files": sorted(f for f, e in last.items() if e["event"] == "failed")[:50]}


def build(run_dir):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    suite = meta["suite"]
    expected = suites.expected_per_dim(suite, meta["samples"], meta["per_dim"], meta.get("full_info"))
    have = set(os.listdir(os.path.join(run_dir, "videos")))
    status = {}
    sp = os.path.join(run_dir, "evaluate_status.json")
    if os.path.exists(sp):
        status = json.load(open(sp)).get("dims", {})
    # the tier table comes from the T2V leaderboard on VBench's own prompts; it means nothing on another prompt list
    table = tiers() if suite == "t2v" and not meta.get("full_info") else {}
    rows, scores = [], {}
    for d in suites.dims_of(suite, meta.get("full_info")):
        rf = result_file(os.path.join(run_dir, "eval", d))
        score = evaluated = None
        if rf:
            score = float(json.load(open(rf))[d][0])
            info = json.load(open(rf.replace("_eval_results.json", "_full_info.json")))
            evaluated = sum(len(e.get("video_list", [])) for e in info if d in e.get("dimension", []))
            scores[d] = score
        exp = expected[d]
        rows.append({"dimension": d, "name": DIM_ZH.get(d, d), "score": score, "tier": tier_of(table, d, score),
                     "videos_expected": len(exp), "videos_generated": sum(n in have for n in exp),
                     "videos_evaluated": evaluated, "state": status.get(d, {}).get("state", "done" if rf else "pending"),
                     "eval_seconds": status.get(d, {}).get("seconds")})
    cl = clusters(run_dir, suite)
    dim_ci, total_ci = stats.bootstrap(cl, totals_fn(suite) if len(cl) == len(rows) else None)
    for r in rows:
        r["ci"] = dim_ci.get(r["dimension"])
        r["prompts"] = len(cl[r["dimension"]].prompts) if r["dimension"] in cl else 0
        if r["score"] is not None and r["prompts"] < stats.MIN_PROMPTS:
            r["ci_note"] = f"只有 {r['prompts']} 条提示词，不给区间"
        r["sanity_only"] = SANITY_ONLY.get(r["dimension"])
        c = cl.get(r["dimension"])
        if c and c.score is not None and abs(c.score - c.mean) > 0.005 and r["ci"]:
            # VBench weights some dimensions by frame count; the interval is for the plain per-video mean
            r["ci_note"] = f"区间按逐视频平均（{100 * c.mean:.2f}%）计算，和 VBench 按帧加权的分数略有差别"
    reasons = list(meta["nonstandard_reasons"])
    missing = [r["dimension"] for r in rows if r["score"] is None]
    short = [r["dimension"] for r in rows if r["videos_generated"] < r["videos_expected"]]
    if short:
        reasons.append(f"有 {len(short)} 个维度缺视频（生成失败或还没生成）")
    if meta["suite"] == "t2v" and meta["samples"] != suites.SAMPLES_STANDARD:
        reasons.append("时间闪烁是逐个视频过滤静态视频，不是 VBench「同一提示词 5 个视频都静态」的规则")
    totals = overall(suite, scores) if not missing else None
    return {"run": meta["run"], "model": meta["model"], "suite": suite, "samples": meta["samples"],
            "prompts": suites.prompt_set_name(meta.get("full_info")) if suite == "t2v" else None,
            "per_dim": meta["per_dim"], "ratio": meta.get("ratio"), "created": meta["created"],
            "standard": not reasons, "nonstandard_reasons": reasons, "missing_dimensions": missing,
            "overall": totals, "overall_ci": total_ci if totals else None, "dimensions": rows, "generation": generation_summary(run_dir)}


def pct(x):
    return "—" if x is None else f"{100 * x:.2f}%"


def pct_ci(x, ci):
    return pct(x) + (f" [{100 * ci[0]:.2f}, {100 * ci[1]:.2f}]" if ci and x is not None else "")


def markdown(r):
    kind = "文生视频" if r["suite"] == "t2v" else "图生视频"
    prompts = "全套" if not r["per_dim"] else f"每个维度前 {r['per_dim']} 条"
    if r.get("prompts") and r["prompts"] != "vbench":
        prompts = f"自定义题库 `{r['prompts']}`，" + prompts
    lines = [f"# 评测报告：{r['model']}（{kind}）", "",
             f"- 运行：`{r['run']}`，创建于 {r['created']}",
             f"- 题目：{'' if r.get('prompts') not in (None, 'vbench') else 'VBench '}{prompts}，每条 {r['samples']} 个视频" + (f"，输入图比例 {r['ratio']}" if r["ratio"] else "")]
    if r["standard"]:
        lines.append("- 标准评测：和 VBench 排行榜的做法一致，分数可以直接比较。")
    else:
        lines.append("- **不是标准评测，分数不能直接和 VBench 排行榜比较**：" + "；".join(r["nonstandard_reasons"]))
    lines.append("")
    o = r["overall"]
    if o:
        keys = [("total", "总分"), ("quality", "质量分"), ("semantic", "语义分")] if r["suite"] == "t2v" else \
            [("total", "总分"), ("i2v", "图生视频一致性分"), ("quality", "质量分")]
        lines += ["| " + " | ".join(n for _, n in keys) + " |", "|" + "---|" * len(keys),
                  "| " + " | ".join(pct_ci(o[k], (r.get("overall_ci") or {}).get(k)) for k, _ in keys) + " |", ""]
    else:
        lines += [f"总分算不出来：缺少维度 {', '.join(r['missing_dimensions'])}。", ""]
    lines += ["| 维度 | 分数 [95% 区间] | 等级 | 视频（评测/生成/应有） | 用时 | 说明 |", "|---|---|---|---|---|---|"]
    for d in r["dimensions"]:
        lines.append(f"| {d['name']} `{d['dimension']}` | {pct_ci(d['score'], d.get('ci'))} | {d['tier'] or '—'} | "
                     f"{d['videos_evaluated'] if d['videos_evaluated'] is not None else '—'}/{d['videos_generated']}/"
                     f"{d['videos_expected']} | {d['eval_seconds'] or '—'}{'s' if d['eval_seconds'] else ''} | "
                     f"{'；'.join(x for x in ('仅作检查：' + d['sanity_only'] if d.get('sanity_only') else '', d.get('ci_note', '')) if x)} |")
    g = r["generation"]
    if g:
        lines += ["", f"生成：{json.dumps(g['states'], ensure_ascii=False)}"]
        for reason, n in g["failure_reasons"]:
            lines.append(f"- 失败 {n} 个：{reason}")
    lines += ["", CI_NOTE, "", SANITY_NOTE]
    if r["suite"] == "t2v" and r.get("prompts") not in (None, "vbench"):
        lines += ["", "自定义题库不给等级：等级表是按 VBench 原题在排行榜上的分数划分的，换了题目就没有意义。"
                  "时间闪烁的「评测」数是静态视频过滤后留下的数量。"]
    elif r["suite"] == "t2v":
        lines += ["", "等级按 Evaluation Agent 的 `vbench_dimension_scores.tsv` 划分。这张表来自 2023–2024 年的 T2V 排行榜，"
                  "近期模型大多挤在最高的一两档里，等级只作粗略参考。时间闪烁的「评测」数是静态视频过滤后留下的数量。"]
    return "\n".join(lines) + "\n"


def write(run_dir):
    r = build(run_dir)
    json.dump(r, open(os.path.join(run_dir, "report.json"), "w"), indent=1, ensure_ascii=False)
    md = markdown(r)
    open(os.path.join(run_dir, "report.md"), "w", encoding="utf-8").write(md)
    return md


def compare(run_a, run_b):
    """Paired differences (B - A) between two runs of the same suite, with 95% intervals over shared prompts."""
    ma = json.load(open(os.path.join(run_a, "run.json")))
    mb = json.load(open(os.path.join(run_b, "run.json")))
    if ma["suite"] != mb["suite"]:
        raise ValueError(f"different suites: {ma['suite']} vs {mb['suite']}")
    suite = ma["suite"]
    res = stats.paired(clusters(run_a, suite), clusters(run_b, suite), totals_fn(suite))
    warnings = []
    partial = [d for d, x in res["dims"].items() if x["shared_only"]]
    if partial:
        warnings.append(f"{len(partial)} 个维度两个运行的提示词不完全相同，只比较共同的提示词，表里的分数是共同提示词上的平均分，"
                        f"不是各自的完整分数：{', '.join(partial)}")
    few = [d for d, x in res["dims"].items() if x["prompts_shared"] < stats.MIN_PROMPTS]
    if few:
        warnings.append(f"{len(few)} 个维度共同提示词少于 {stats.MIN_PROMPTS} 条，不给区间，也不下结论：{', '.join(few)}")
    if ma.get("full_info") != mb.get("full_info"):
        warnings.append(f"两个运行的题库不同：A {suites.prompt_set_name(ma.get('full_info'))}，"
                        f"B {suites.prompt_set_name(mb.get('full_info'))}")
    if ma["samples"] != mb["samples"]:
        warnings.append(f"每条提示词的视频数不同：A {ma['samples']} 个，B {mb['samples']} 个")
    if suite == "i2v" and ma.get("ratio") != mb.get("ratio"):
        warnings.append(f"输入图比例不同：A {ma.get('ratio')}，B {mb.get('ratio')}")
    return {"a": {"run": ma["run"], "model": ma["model"]}, "b": {"run": mb["run"], "model": mb["model"]},
            "suite": suite, "warnings": warnings, **res}


def signed(x):
    return "—" if x is None else f"{100 * x:+.2f}"


def verdict(ci):
    if not ci:
        return "题目太少"
    if ci[0] > 0:
        return "B 更高"
    if ci[1] < 0:
        return "A 更高"
    return "差别不显著"


def compare_markdown(c):
    lines = [f"# 对比：A = {c['a']['model']}（`{c['a']['run']}`），B = {c['b']['model']}（`{c['b']['run']}`）", ""]
    for w in c["warnings"]:
        lines.append(f"- **注意**：{w}")
    if c["warnings"]:
        lines.append("")
    if c["totals"]:
        lines += ["| 总分 | A | B | B − A [95% 区间] | 结论 |", "|---|---|---|---|---|"]
        names = {"total": "总分", "quality": "质量分", "semantic": "语义分", "i2v": "图生视频一致性分"}
        for k, x in c["totals"].items():
            ci = x["ci"]
            lines.append(f"| {names.get(k, k)} | {pct(x['a'])} | {pct(x['b'])} | {signed(x['diff'])}"
                         f"{f' [{signed(ci[0])}, {signed(ci[1])}]' if ci else ''} | {verdict(ci)} |")
        lines.append("")
    lines += ["| 维度 | A | B | B − A [95% 区间] | 结论 |", "|---|---|---|---|---|"]
    for d, x in c["dims"].items():
        ci = x["ci"]
        flag = "（仅作检查）" if d in SANITY_ONLY else ""
        lines.append(f"| {DIM_ZH.get(d, d)} `{d}`{flag} | {pct(x['a'])} | {pct(x['b'])} | {signed(x['diff'])}"
                     f"{f' [{signed(ci[0])}, {signed(ci[1])}]' if ci else ''} | {verdict(ci)} |")
    lines += ["", "差值单位是百分点。区间来自配对的聚类 bootstrap：两个运行的同一条提示词在每次重抽样里权重相同，"
              "所以题目本身难易带来的波动会抵消。区间不含 0 才算显著。", "", SANITY_NOTE]
    return "\n".join(lines) + "\n"
