"""Report of a side-by-side comparison (pairwise.py): per dimension how often A wins, ties and B wins, B's win rate
with a 95% interval, how often the judge's verdict flipped with the position of the videos, how often the verdict
contradicts the checklist items it answered in the same call, and, for every pair and dimension, the evidence chain:
verdict -> reasons -> observations (video, frames, what is seen) -> checklist items where the two videos differ ->
tool measurements, with the cited frames saved next to the report so every link can be checked.

Win rate: a pair scores 1 when B wins, 0.5 for a tie, 0 when A wins; a dimension's win rate is the mean over its
pairs, with the cluster bootstrap over prompts of stats.py (the pairs of one prompt are one cluster). Quality /
prompt following / overall are plain means of the dimensions, as in judge_report.py. An interval that lies above
0.5 means B is better on that dimension, below 0.5 A is better.

Human calibration: <out>/human.json, {"<pair>": {"<dim>" or "overall": "A" | "B" | "tie"}}, gives the judge's
agreement with a person per dimension. Until that exists the report says the results are not calibrated and gives
no overall winner.
"""
import collections
import json
import math
import os

import judge
import pairwise
import stats

ARROWS = "↑ 越高越好，↓ 越低越好；没有箭头的列是计数。"
METHOD = ("方法：两个模型用同一提示词生成的视频组成一对，judge 同时看两段视频（匿名为「视频 1 / 视频 2」，缩放到同一尺寸，"
          "两段视频在相同时刻取帧），每个维度单独问一次，并且交换左右位置再问一次；两次结论合并（一次 A、一次平记 A；"
          "一次 A、一次 B 记平，并计为「左右翻转」）。运动自然度用 4 段、每段 4 帧的连续帧判断；时序一致性先看 16 张均匀抽取的画面（帧 0–15），再看这些连续帧（帧 16 起，标注为 burst）。每个结论必须引用两段视频"
          "各自的帧作为证据，并对两段视频分别回答本维度的检查项，否则这次回答作废、重问一次。镜头运动不问 judge：由跟踪工具测量"
          "哪段视频做到了要求；要求了风格时 judge 只比较风格，两者合并。")
CI_NOTE = ("B 胜率：B 胜记 1、平记 0.5、A 胜记 0，按提示词聚类 bootstrap（2000 次，固定种子）给 95% 区间；区间整体高于 50% "
           "才算 B 更好，整体低于 50% 才算 A 更好。区间只反映题目抽样的波动，不包含 judge 本身的误差。")


def load(out):
    meta = judge.read_json(os.path.join(out, "meta.json"))
    if not meta:
        raise SystemExit(f"no comparison in {out} (run `t2v-batch pairwise` first)")
    pairs = []
    pdir = os.path.join(out, "pairs")
    names, keys = meta.get("pairs"), meta.get("keys") or {}
    for f in sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []:
        if not f.endswith(".json"):  # e.g. a temporary file left by a kill during a write
            continue
        r = judge.read_json(os.path.join(pdir, f))
        if not isinstance(r, dict) or r.get("settings") != meta["settings"]:
            continue
        if names is not None and r.get("pair") not in names:  # outside this comparison's --samples / --only
            continue
        if r.get("pair") in keys and keys[r["pair"]] != r.get("key"):  # videos changed, not judged again yet
            continue
        pairs.append(r)
    return meta, pairs


def sign_test(wins_b, wins_a):
    """Two-sided exact binomial p for wins_b vs wins_a (ties left out)."""
    n = wins_a + wins_b
    if not n:
        return None
    k = min(wins_a, wins_b)
    p = 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, p)


def contradiction(d):
    """The verdict goes against the checklist items answered in the same calls (B wins but passes fewer items)."""
    items = [v for v in d.get("items", {}).values() if v.get("A") is not None and v.get("B") is not None]
    if not items or d.get("winner") in (None, "tie"):
        return False
    diff = sum(v["B"] for v in items) - sum(v["A"] for v in items)
    return (d["winner"] == "B" and diff < 0) or (d["winner"] == "A" and diff > 0)


def totals_fn(scores):
    q = [s for d, s in scores.items() if d in pairwise.QUALITY]
    a = [s for d, s in scores.items() if d not in pairwise.QUALITY]
    mean = lambda xs: sum(xs) / len(xs) if xs else None  # noqa: E731
    return {"overall": mean(list(scores.values())), "quality": mean(q), "adherence": mean(a)}


def build(out):
    meta, pairs = load(out)
    dims = meta["dims"]
    rows, per_dim = collections.defaultdict(list), {}
    human = judge.read_json(os.path.join(out, "human.json")) or {}
    for d in dims:
        c = collections.Counter()
        flips = consistent = contra = n_both = 0
        agree, n_human = 0, 0
        per_prompt = collections.defaultdict(list)
        for p in pairs:
            v = p["dims"].get(d)
            if not v or v.get("winner") is None:
                continue
            c[v["winner"]] += 1
            rows[d].append((p["prompt_id"], v["score"]))
            per_prompt[p["prompt_id"]].append(v["score"])
            if v.get("orderings") and all(v["orderings"]):
                n_both += 1
                flips += bool(v.get("flip"))
                consistent += bool(v.get("consistent"))
            contra += contradiction(v)
            h = (human.get(p["pair"]) or {}).get(d)
            if h in ("A", "B", "tie"):
                n_human += 1
                agree += h == v["winner"]
        pb = sum(sum(s) / len(s) > 0.5 for s in per_prompt.values())
        pa = sum(sum(s) / len(s) < 0.5 for s in per_prompt.values())
        n = sum(c.values())
        per_dim[d] = {"dimension": d, "name": pairwise.ZH.get(d, d), "pairs": n, "A": c["A"], "tie": c["tie"],
                      "B": c["B"], "prompts": len(per_prompt), "prompts_b": pb, "prompts_a": pa,
                      "sign_p": sign_test(pb, pa), "flip_rate": flips / n_both if n_both else None,
                      "consistent_rate": consistent / n_both if n_both else None,
                      "contradiction_rate": contra / n if n else None,
                      "human_agreement": agree / n_human if n_human else None, "human_pairs": n_human}
    cl = {d: stats.Clusters(v) for d, v in rows.items() if v}
    dim_ci, tot_ci = stats.bootstrap(cl, totals_fn)
    for d, r in per_dim.items():
        r["win_rate_b"] = cl[d].mean if d in cl else None
        r["ci"] = dim_ci.get(d)
        r["verdict"] = verdict(r["ci"], r["prompts"])
    scores = {d: cl[d].mean for d in cl}
    totals = totals_fn(scores) if scores and len(scores) == len(dims) else None
    calls = cost = 0
    for line in open(os.path.join(out, "usage.jsonl"), encoding="utf-8") if os.path.exists(os.path.join(out, "usage.jsonl")) else []:
        try:
            cost += json.loads(line).get("cost") or 0
            calls += 1
        except ValueError:
            continue
    uneven = []
    for p in pairs:
        du = ((p.get("frames") or {}).get("even") or {}).get("durations")
        if du and min(du.values()) < 0.9 * max(du.values()):
            uneven.append((p["pair"], du))
    return {"meta": meta, "pairs": len(pairs), "dims": [per_dim[d] for d in dims], "totals": totals, "uneven": uneven,
            "totals_ci": tot_ci if totals else None, "calibrated": bool(human),
            "calls": calls, "cost": round(cost, 4), "status": judge.read_json(os.path.join(out, "status.json")),
            "evidence": {p["pair"]: p for p in pairs}}


def verdict(ci, prompts):
    if not ci or prompts < stats.MIN_PROMPTS:
        return "题目太少，不下结论"
    if ci[0] > 0.5:
        return "B 更好"
    if ci[1] < 0.5:
        return "A 更好"
    return "差别不显著"


def pct(x):
    return "—" if x is None else f"{100 * x:.0f}%"


def pct_ci(x, ci):
    return pct(x) + (f" [{100 * ci[0]:.0f}, {100 * ci[1]:.0f}]" if ci and x is not None else "")


# ---------------------------------------------------------------- cited frames
def save_frames(out, r, meta):
    """Thumbnails of every frame an observation or a checklist answer cites: frames/<pair>/<A|B>_<sha1 prefix>_f<i>.jpg
    is frame i of that video file, so a thumbnail never goes stale when the frame times change (other video's length,
    frame count). Decoded with decord, the judge's decoder, at the judge's frame indices, and only from the file the
    judge saw (same hash): OpenCV's frame seeking returns frames near the start on some H.264 files (Kling 4.0's).
    Returns {(video, kind, k): path}; empty without decord (the report then cites frames without thumbnails)."""
    try:
        import decord
        from PIL import Image
    except ImportError:
        return {}
    want = set()
    for dim, v in r["dims"].items():
        kind = pairwise.frame_kind(dim)
        for o in v.get("orderings") or []:
            for ob in (o or {}).get("observations", []):
                want |= {(ob["video"], kind, k) for k in ob["frames"]}
        for it in (v.get("items") or {}).values():
            for side in ("A", "B"):
                want |= {(side, kind, k) for k in (it.get("frames") or {}).get(side, [])}
    paths = {}
    fdir = os.path.join(out, "frames", r["pair"])
    for side in ("A", "B"):
        video = os.path.join(meta["a" if side == "A" else "b"]["dir"], "videos", r[f"video_{side.lower()}"])
        sha = (r.get("sha1") or {}).get(side) or ""
        vr, checked = None, False
        for (s, kind, k) in sorted(x for x in want if x[0] == side):
            shown = pairwise.frames_of(r["frames"], kind)[0][side]
            if k >= len(shown):
                continue
            i = shown[k]
            rel = os.path.join("frames", r["pair"], f"{side}_{sha[:8]}_f{i}.jpg")
            path = os.path.join(out, rel)
            if not os.path.exists(path):
                if not checked:  # the file must still be the one the judge saw
                    checked = True
                    if sha and os.path.exists(video) and judge.file_hash(video) == sha:
                        try:
                            vr = decord.VideoReader(video)
                        except Exception:  # unreadable file: no thumbnails for this video
                            vr = None
                if vr is None:
                    continue
                img = Image.fromarray(vr[i].asnumpy())
                img = img.resize((320, round(320 * img.height / img.width)))
                os.makedirs(fdir, exist_ok=True)
                tmp = path + ".tmp"
                img.save(tmp, "JPEG", quality=80)
                os.replace(tmp, path)
            paths[(side, kind, k)] = rel
    return paths


def frame_ref(r, dim, side, k):
    labels = pairwise.frames_of(r["frames"], pairwise.frame_kind(dim))[1]
    return f"帧 {k}（{labels[k]}）" if k < len(labels) else f"帧 {k}"


def evidence_md(r, dim, paths):
    v = r["dims"][dim]
    name = {"A": "A", "B": "B", "tie": "平"}
    head = {"A": "A 更好", "B": "B 更好", "tie": "平"}.get(v["winner"], "无结论")
    tag = [] if v["winner"] in (None, "tie") else [("明显" if v.get("strength") == "clear" else "略")]
    if v.get("flip"):
        tag.append("左右交换后结论相反，记为平")
    elif v.get("consistent"):
        tag.append("两次一致")
    elif v.get("orderings") and all(v["orderings"]):
        tag.append("一次判平")
    if contradiction(v):
        tag.append("**与同一调用里的检查项答案矛盾**")
    lines = [f"<details><summary><b>{r['pair']}</b>：{head}" + (f"（{'，'.join(tag)}）" if tag else "") + "</summary>", ""]
    if "tool_winner" in v:
        tw = {"A": "A", "B": "B", "tie": "平", None: "没有测量"}
        cam = r.get("camera") or {}
        mark = {True: "✓", False: "✗"}
        meas = (f"（要求 {cam['requested']}；A 测得 {cam['measured']['A']} {mark.get(cam['pass']['A'], '—')}，"
                f"B 测得 {cam['measured']['B']} {mark.get(cam['pass']['B'], '—')}）") if cam.get("measured") else ""
        lines.append(f"- 镜头运动（跟踪工具测量，不问 judge）：{tw[v['tool_winner']]}{meas}"
                     + ("；没有要求特定风格，本维度只看镜头" if v.get("tool_only") else
                        "；风格（judge）：" + {"A": "A", "B": "B", "tie": "平"}.get(v.get("style_winner"), "没有可用的回答")
                        + "，两者合并"))
    for o, ordv in enumerate(v.get("orderings") or []):
        if v.get("tool_only"):
            break
        if not ordv:
            lines.append(f"- 顺序 {o + 1}（{'A' if o == 0 else 'B'} 在前）：没有可用的回答")
            continue
        lines.append(f"- 顺序 {o + 1}（{'A' if o == 0 else 'B'} 是视频 1）：判 {name[ordv['winner']]}"
                     f"（{'明显' if ordv['strength'] == 'clear' else '略'}）。理由：{ordv['reason']}")
        for ob in ordv["observations"]:
            refs = "、".join(frame_ref(r, dim, ob["video"], k) for k in ob["frames"])
            kind = pairwise.frame_kind(dim)
            imgs = " ".join(f"![{ob['video']}{k}]({paths[(ob['video'], kind, k)]})"
                            for k in ob["frames"][:3] if (ob["video"], kind, k) in paths)
            lines.append(f"  - 证据 {ob['video']} {refs}：{ob['note']}" + (f"<br>{imgs}" if imgs else ""))
    diffs = [(i, it) for i, it in (v.get("items") or {}).items() if it.get("A") != it.get("B")]
    if diffs:
        lines.append("- 检查项（两段视频答案不同的）：")
        for i, it in diffs:
            mark = lambda x: "—" if x is None else ("✓" if x else "✗")  # noqa: E731
            if it.get("tool"):
                lines.append(f"  - {i} 镜头（工具测量）：要求 {it['requested']}；A 测得 {it['measured']['A']} {mark(it['A'])}，"
                             f"B 测得 {it['measured']['B']} {mark(it['B'])}")
            else:
                fr = "；".join(f"{s} " + "、".join(frame_ref(r, dim, s, k) for k in it["frames"].get(s, []))
                              for s in ("A", "B") if it["frames"].get(s))
                lines.append(f"  - {i} {it.get('zh') or it['q']}：A {mark(it['A'])}，B {mark(it['B'])}"
                             + (f"（{fr}）" if fr else ""))
    lines += ["", "</details>", ""]
    return lines


def markdown(rep, out):
    m = rep["meta"]
    kind = "文生视频" if m["suite"] == "t2v" else "图生视频"
    lines = [f"# 横评：A = {m['a']['model']}，B = {m['b']['model']}（{kind}，{m['prompts']}）", "",
             f"- 运行：A `{m['a']['run']}`，B `{m['b']['run']}`；{rep['pairs']} 对视频（同一提示词、同一样本序号配对"
             + (f"，样本 {m['samples']}" if m.get("samples") is not None else "") + "）",
             f"- judge：{m['judge']}（{m['settings'].get('model')}，每段视频 {m['settings'].get('frames')} 帧 + "
             f"{pairwise.BURSTS}×{pairwise.BURST_LEN} 连续帧，推理强度 {m['settings'].get('reasoning_effort')}）；"
             f"这两个运行的横评累计 {rep['calls']} 次调用，花费 {rep['cost']:.4f}（按配置单价估算，含以前的设置和续跑）"]
    if rep.get("uneven"):
        ex = "、".join(f"{n}（A {d['A']:.1f} s，B {d['B']:.1f} s）" for n, d in rep["uneven"][:5])
        lines.append(f"- **时长不同**：{len(rep['uneven'])} 对视频长短相差超过 10%，只比较了两者共同的前一段（短的那段的长度），"
                     f"长视频后面的部分 judge 没有看到：{ex}" + ("等" if len(rep["uneven"]) > 5 else ""))
    if m.get("calib"):
        c = m["calib"]
        n_items = sum(len(v) for v in (c.get("items") or {}).values())
        parts = []
        if c["rules"]:
            parts.append("评分标准后加了人工评测总结的检查（" + "，".join(pairwise.ZH.get(d, d) for d in c["rules"]) + "）")
        if n_items:
            parts.append(f"{len(c['items'])} 道题加了共 {n_items} 个额外检查项")
        lines.append(f"- **人评规则** `{c['name']}`（{c['sha']}）：" + "，".join(parts)
                     + "；结果只和同一套规则的结果放在一起")
    if not rep["calibrated"]:
        lines.append("- **未校准**：judge 的结论还没有和人工判断对照（需要人工标注若干对，写进 human.json），"
                     "在校准之前不宣布总体胜者，下表只说明 judge 的倾向")
    lines += ["", "## 各维度", "",
              "| 维度 | A 胜 | 平 | B 胜 | B 胜率 ↑ [95% 区间] | 结论 | 按题 B:A（符号检验 p） | 左右翻转率 ↓ | 与检查项矛盾 ↓ |"
              + (" 与人工一致率 ↑ |" if rep["calibrated"] else ""),
              "|---|---|---|---|---|---|---|---|---|" + ("---|" if rep["calibrated"] else "")]
    for d in rep["dims"]:
        p = "—" if d["sign_p"] is None else f"{d['sign_p']:.2f}"
        lines.append(f"| {d['name']} `{d['dimension']}` | {d['A']} | {d['tie']} | {d['B']} | "
                     f"{pct_ci(d['win_rate_b'], d['ci'])} | {d['verdict']} | {d['prompts_b']}:{d['prompts_a']}（{p}） | "
                     f"{pct(d['flip_rate'])} | {pct(d['contradiction_rate'])} |"
                     + (f" {pct(d['human_agreement'])}（{d['human_pairs']} 对） |" if rep["calibrated"] else ""))
    if rep["totals"]:
        names = {"quality": "质量（7 个维度的平均）", "adherence": "提示词遵循（其余维度的平均）", "overall": "全部维度的平均"}
        lines += ["", "| 汇总 | B 胜率 ↑ [95% 区间] |", "|---|---|"]
        for k in ("quality", "adherence", "overall"):
            lines.append(f"| {names[k]} | {pct_ci(rep['totals'][k], (rep['totals_ci'] or {}).get(k))} |")
    lines += ["", ARROWS + " 左右翻转率 = 交换左右后结论从 A 变成 B（或反过来）的比例，越高说明 judge 越受位置影响；"
              "与检查项矛盾 = 判某一方胜，但同一次调用里该方通过的检查项反而更少。", "", METHOD, "", CI_NOTE, ""]
    lines += ["## 证据链", "", "每一对视频、每个维度：结论 → 两种左右顺序下的理由 → 引用的帧（视频、帧号、时刻、看到了什么，附截图）"
              "→ 两段视频答案不同的检查项 → 工具测量。检查项 ✓ / ✗ = 答“是 / 否”（两种顺序的答案一致），— = 两种顺序答案不一致；镜头项是工具的测量。"
              "截图是 judge 看到的同一帧（同一解码器、同一帧号），缩小到 320 像素宽。", ""]
    meta = rep["meta"]
    paths = {name: save_frames(out, r, meta) for name, r in rep["evidence"].items()}
    for d in meta["dims"]:
        lines += [f"### {pairwise.ZH.get(d, d)} `{d}`", ""]
        for name, r in sorted(rep["evidence"].items()):
            if d in r["dims"]:
                lines += evidence_md(r, d, paths[name])
    return "\n".join(lines) + "\n"


def write(out):
    rep = build(out)
    slim = {k: v for k, v in rep.items() if k != "evidence"}
    judge.write_json(os.path.join(out, "report.json"), slim)
    md = markdown(rep, out)
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write(md)
    return md
