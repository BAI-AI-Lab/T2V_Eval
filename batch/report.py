"""Report of a run: score, tier and coverage per dimension, plus VBench's overall scores (T2V: Total / Quality /
Semantic; I2V: Total / I2V / Quality), computed with VBench's own scripts/cal_*_final_score.py.
Overall scores need every dimension; with one missing they are left out rather than counted as 0."""
import collections
import json
import os
import sys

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
    for line in open(path, encoding="utf-8"):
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
    table = tiers() if suite == "t2v" else {}  # the tier table comes from the T2V leaderboard
    rows, scores = [], {}
    for d in suites.dims_of(suite):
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
    reasons = list(meta["nonstandard_reasons"])
    missing = [r["dimension"] for r in rows if r["score"] is None]
    short = [r["dimension"] for r in rows if r["videos_generated"] < r["videos_expected"]]
    if short:
        reasons.append(f"videos missing for {len(short)} dimension(s) (failed or not generated)")
    if meta["suite"] == "t2v" and meta["samples"] != suites.SAMPLES_STANDARD:
        reasons.append("temporal_flickering filtered video by video, not by VBench's all-5-static rule")
    totals = overall(suite, scores) if not missing else None
    return {"run": meta["run"], "model": meta["model"], "suite": suite, "samples": meta["samples"],
            "per_dim": meta["per_dim"], "ratio": meta.get("ratio"), "created": meta["created"],
            "standard": not reasons, "nonstandard_reasons": reasons, "missing_dimensions": missing,
            "overall": totals, "dimensions": rows, "generation": generation_summary(run_dir)}


def pct(x):
    return "—" if x is None else f"{100 * x:.2f}%"


def markdown(r):
    kind = "文生视频" if r["suite"] == "t2v" else "图生视频"
    prompts = "全套" if not r["per_dim"] else f"每个维度前 {r['per_dim']} 条"
    lines = [f"# 评测报告：{r['model']}（{kind}）", "",
             f"- 运行：`{r['run']}`，创建于 {r['created']}",
             f"- 题目：VBench {prompts}，每条 {r['samples']} 个视频" + (f"，输入图比例 {r['ratio']}" if r["ratio"] else "")]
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
                  "| " + " | ".join(pct(o[k]) for k, _ in keys) + " |", ""]
    else:
        lines += [f"总分算不出来：缺少维度 {', '.join(r['missing_dimensions'])}。", ""]
    lines += ["| 维度 | 分数 | 等级 | 视频（评测/生成/应有） | 用时 |", "|---|---|---|---|---|"]
    for d in r["dimensions"]:
        lines.append(f"| {d['name']} `{d['dimension']}` | {pct(d['score'])} | {d['tier'] or '—'} | "
                     f"{d['videos_evaluated'] if d['videos_evaluated'] is not None else '—'}/{d['videos_generated']}/"
                     f"{d['videos_expected']} | {d['eval_seconds'] or '—'}{'s' if d['eval_seconds'] else ''} |")
    g = r["generation"]
    if g:
        lines += ["", f"生成：{json.dumps(g['states'], ensure_ascii=False)}"]
        for reason, n in g["failure_reasons"]:
            lines.append(f"- 失败 {n} 个：{reason}")
    if r["suite"] == "t2v":
        lines += ["", "等级按 Evaluation Agent 的 `vbench_dimension_scores.tsv`（来自 T2V 排行榜）划分。"
                  "时间闪烁的「评测」数是静态视频过滤后留下的数量。"]
    return "\n".join(lines) + "\n"


def write(run_dir):
    r = build(run_dir)
    json.dump(r, open(os.path.join(run_dir, "report.json"), "w"), indent=1, ensure_ascii=False)
    md = markdown(r)
    open(os.path.join(run_dir, "report.md"), "w", encoding="utf-8").write(md)
    return md
