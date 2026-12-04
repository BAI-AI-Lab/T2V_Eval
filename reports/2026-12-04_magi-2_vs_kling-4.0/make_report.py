"""Figures, tables and the numbers used in main.tex, from analysis.json.

  python make_report.py <report dir>  -> figures/fig*.pdf|png, tables/*.tex, tables/numbers.tex

Pass B (crossed groups) is the main comparison; pass A (groups by model) is shown next to it.
"""
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
A = json.load(open(os.path.join(ROOT, "analysis.json")))
SUITES = ["t2v", "i2v"]
SN = {"t2v": "T2V", "i2v": "I2V"}
SL = {"t2v": "文生视频（T2V）", "i2v": "图生视频（I2V）"}
NP = {"t2v": "TV", "i2v": "IV"}
DIM_ZH = {"visual": "画面质量", "temporal": "时序一致性", "motion": "运动质量", "physics": "物理合理性",
          "structure": "结构保真", "action": "动作与事件", "camera_style": "镜头与风格", "content": "内容完整",
          "attribute": "属性绑定", "spatial": "空间关系", "subject_fidelity": "首帧主体保真",
          "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化"}
DIMS = {"t2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "content",
                "attribute", "spatial"],
        "i2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "subject_fidelity",
                "background_fidelity", "text_change"]}
TOT = [("total", "总分"), ("quality", "质量分"), ("adherence", "遵循分")]
COL = {"magi-2": "#D55E00", "kling-4.0": "#0072B2"}
NAME = {"magi-2": "MAGI-2", "kling-4.0": "Kling 4.0"}
MAC = {"camera_style": "camerastyle", "subject_fidelity": "subjectfidelity", "background_fidelity": "backgroundfidelity",
       "text_change": "textchange"}
os.makedirs(os.path.join(ROOT, "figures"), exist_ok=True)
os.makedirs(os.path.join(ROOT, "tables"), exist_ok=True)


def P(x):
    return "--" if x is None else f"{100 * x:.1f}"


def CI(c):
    return "" if not c else f" [{100 * c[0]:.1f}, {100 * c[1]:.1f}]"


def S(x):
    v = 100 * x
    return "0.0" if abs(v) < 0.05 else f"{v:+.1f}".replace("-", "$-$")


def CIs(c):
    return "" if not c else f" [{100 * c[0]:.1f}, {100 * c[1]:.1f}]".replace("-", "$-$")


def get(r, k):
    return r["totals"][k] if k in r["totals"] else r["dims"].get(k)


def pair(r, k):
    return (r["paired"]["totals"] or {}).get(k) if k in dict(TOT) else r["paired"]["dims"].get(k)


# ---------------------------------------------------------------- figures (pass B)
have = {f.name for f in font_manager.fontManager.ttflist}
latin = [f for f in ("Arial", "Helvetica", "Liberation Sans") if f in have] or ["DejaVu Sans"]
cjk = [f for f in ("STHeiti", "Heiti SC", "PingFang SC", "Noto Sans CJK SC") if f in have]
plt.rcParams.update({"font.family": latin[:1] + cjk[:1] + ["DejaVu Sans"], "font.size": 7, "axes.linewidth": 0.6,
                     "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5, "axes.spines.top": False,
                     "axes.spines.right": False, "legend.frameon": False, "axes.unicode_minus": False,
                     "pdf.fonttype": 42, "savefig.dpi": 300, "savefig.bbox": "tight", "savefig.pad_inches": 0.02})
MM = 1 / 25.4
fig, axes = plt.subplots(1, 2, figsize=(180 * MM, 78 * MM), sharex=True)
for ax, s in zip(axes, SUITES):
    r = {"claude": {"magi-2": A["suites"][s]["deepseek"]["magi"], "kling-4.0": A["suites"][s]["deepseek"]["kling"]}}
    keys = [k for k, _ in TOT] + DIMS[s]
    labels = [l for _, l in TOT] + [DIM_ZH[d] for d in DIMS[s]]
    for j, m in enumerate(["kling-4.0", "magi-2"]):
        for i, k in enumerate(keys):
            x = get(r["claude"][m], k)
            if not x:
                continue
            y = i + (j - 0.5) * 0.32
            if x.get("ci"):
                ax.plot([100 * x["ci"][0], 100 * x["ci"][1]], [y, y], color=COL[m], lw=0.9)
            ax.plot(100 * x["score"], y, "o", ms=3.6, color=COL[m], mec="white", mew=0.4,
                    label=NAME[m] if i == 0 else None)
    ax.axhline(2.5, color="#999999", lw=0.5, ls="--")
    ax.set_yticks(range(len(keys)), labels)
    ax.invert_yaxis()
    ax.set_xlim(40, 102)
    ax.set_xlabel("得分（DeepSeek 评分）")
    ax.set_title(f"({'ab'[SUITES.index(s)]}) {SL[s]}，{A['suites'][s]['n']} 题" +
                 ("，线为 95% 区间" if s == "t2v" else "，题数不足 10，无区间"), loc="left", fontsize=7.5)
    ax.grid(axis="x", color="#E4E4E4", lw=0.5)
    ax.set_axisbelow(True)
axes[0].legend(loc="lower left")
fig.tight_layout(w_pad=2)
fig.savefig(os.path.join(ROOT, "figures", "fig1_dims.pdf"))
fig.savefig(os.path.join(ROOT, "figures", "fig1_dims.png"))

fig, axes = plt.subplots(1, 2, figsize=(180 * MM, 52 * MM), gridspec_kw={"width_ratios": [10, 6]}, sharey=True)
for ax, s in zip(axes, SUITES):
    r = A["suites"][s]
    pids = r["prompts"]
    for i, p in enumerate(pids):
        dsv = {m: 100 * r["deepseek"]["per_prompt"][m][p] for m in ("kling-4.0", "magi-2")}
        clv = {m: 100 * r["by_pass"]["both"]["per_prompt"][m][p] for m in ("kling-4.0", "magi-2")}
        ax.plot([i, i], [dsv["kling-4.0"], dsv["magi-2"]], color="#BBBBBB", lw=0.8, zorder=1)
        for m, mk, off in (("kling-4.0", "o", -0.14), ("magi-2", "s", 0.14)):
            ax.plot(i + off, clv[m], mk, ms=3.2, mfc="white", mec=COL[m], mew=0.7, zorder=2,
                    label=f"{NAME[m]}（Claude）" if i == 0 else None)
            ax.plot(i + off, dsv[m], mk, ms=4, color=COL[m], zorder=3, label=f"{NAME[m]}（DeepSeek）" if i == 0 else None)
    ax.set_xticks(range(len(pids)), pids)
    ax.set_title(f"({'ab'[SUITES.index(s)]}) {SL[s]}", loc="left", fontsize=7.5)
    ax.grid(axis="y", color="#E4E4E4", lw=0.5)
    ax.set_axisbelow(True)
axes[0].set_ylabel("单个视频的总分")
axes[0].legend(loc="lower left", ncol=2, fontsize=6)
fig.tight_layout(w_pad=1.5)
fig.savefig(os.path.join(ROOT, "figures", "fig2_prompts.pdf"))
fig.savefig(os.path.join(ROOT, "figures", "fig2_prompts.png"))

# ---------------------------------------------------------------- tables (whole tabulars: an \input between rows breaks \midrule)
head = {"t2v": f"文生视频（T2V），t01--t10，{A['suites']['t2v']['n']} 道题",
        "i2v": f"图生视频（I2V），i01--i06，{A['suites']['i2v']['n']} 道题（不足 10 道，不给区间）"}
body = [r"\begin{tabular}{@{}l ccc ccc@{}}", r"\toprule",
        r" & \multicolumn{3}{c}{DeepSeek 评分（与技术报告同一 judge）} & \multicolumn{3}{c}{Claude 评分 B（交叉分组）} \\",
        r"\cmidrule(lr){2-4}\cmidrule(l){5-7}",
        r" & \magi{} $\uparrow$ & \kling{} $\uparrow$ & 差值 & \magi{} $\uparrow$ & \kling{} $\uparrow$ & 差值 \\"]


def cell(x):
    return f"{P(x['score'])}{CI(x.get('ci'))}"


def dcell(pr):
    if not pr or pr.get("diff") is None:
        return "--"
    t = S(pr["diff"]) + CIs(pr.get("ci"))
    return r"\textbf{" + t + "}" if pr.get("ci") and (pr["ci"][0] > 0 or pr["ci"][1] < 0) else t


for s in SUITES:
    r = A["suites"][s]
    d, b = r["deepseek"], r["by_pass"]["B"]
    body += [r"\midrule", r"\multicolumn{7}{@{}l}{\textbf{" + head[s] + r"}} \\", r"\midrule"]
    for k, lab in TOT + [(dd, DIM_ZH[dd]) for dd in DIMS[s]]:
        pd_ = (d["paired"]["totals"] or {}).get(k) if k in dict(TOT) else d["paired"]["dims"].get(k)
        lab = r"\textbf{" + lab + "}" if k in dict(TOT) else lab
        body.append(f"{lab} & {cell(get(d['magi'], k))} & {cell(get(d['kling'], k))} & {dcell(pd_)} & "
                    f"{cell(get(b['claude']['magi-2'], k))} & {cell(get(b['claude']['kling-4.0'], k))} & {dcell(pair(b, k))} \\\\")
        if k == "adherence":
            body.append(r"\cmidrule(l){2-7}")
body += [r"\bottomrule", r"\end{tabular}"]
open(os.path.join(ROOT, "tables", "main.tex"), "w").write("\n".join(body) + "\n")

rows = [r"\begin{tabular}{@{}l l c c c c c@{}}", r"\toprule",
        r"题库 & 比较 & 检查项 & 一致率（\%） & $\kappa$ & 前者通过率（\%） & 后者通过率（\%） \\", r"\midrule"]
for s in SUITES:
    r = A["suites"][s]
    items = [(f"Claude（评分 {k}）与 DeepSeek，\\kling{{}}", r["vs_deepseek"][k]) for k in A["passes"]]
    items += [(f"Claude（评分 {k}）与 DeepSeek，\\magi{{}}", r["claude_vs_deepseek_magi"][k]) for k in A["passes"]]
    items += [(f"Claude 评分 A 与评分 B，{NAME[m]}", r["self"][m]) for m in ("magi-2", "kling-4.0")]
    for i, (lab, g) in enumerate(items):
        rows.append(f"{SN[s] if i == 0 else ''} & {lab} & {g['items']} & {P(g['agree'])} & {g['kappa']:.2f} & "
                    f"{P(g['pass_a'])} & {P(g['pass_b'])} \\\\")
    if s == "t2v":
        rows.append(r"\midrule")
rows += [r"\bottomrule", r"\end{tabular}"]
open(os.path.join(ROOT, "tables", "agreement.tex"), "w").write("\n".join(rows) + "\n")

# ---------------------------------------------------------------- numbers
N = {}
for s in SUITES:
    r, p = A["suites"][s], NP[s]
    N[p + "n"] = str(r["n"])
    for k in A["passes"]:
        b = r["by_pass"][k]
        for m, mk in (("magi-2", "M"), ("kling-4.0", "K")):
            for t, _ in TOT:
                N[p + k + mk + t] = P(b["claude"][m]["totals"][t]["score"])
                c = b["claude"][m]["totals"][t]["ci"]
                N[p + k + mk + t + "CI"] = f"{100 * c[0]:.1f}, {100 * c[1]:.1f}" if c else "--"
            for d in DIMS[s]:
                N[p + k + mk + MAC.get(d, d)] = P(b["claude"][m]["dims"][d]["score"])
            for kd, x in b["kinds"][m].items():
                N[p + k + mk + "kind" + kd] = P(x["pass"])
        for t, _ in TOT:
            x = b["paired"]["totals"][t]
            N[p + k + "diff" + t] = S(x["diff"])
            N[p + k + "diff" + t + "CI"] = CIs(x["ci"]).strip(" []") if x.get("ci") else "--"
            j = b["judges"]["totals"][t]
            N[p + k + "jdiff" + t] = S(j["diff"])
            N[p + k + "jdiff" + t + "CI"] = CIs(j["ci"]).strip(" []") if j.get("ci") else "--"
        sg = b["sign"]
        N[p + k + "signM"], N[p + k + "signK"], N[p + k + "signT"] = (str(sg["magi_better"]), str(sg["kling_better"]),
                                                                    str(sg["ties"]))
        N[p + k + "signp"] = f"{sg['p']:.2f}"
        N[p + k + "dimexcl"] = str(sum(1 for d, x in b["paired"]["dims"].items()
                                       if x.get("ci") and (x["ci"][0] > 0 or x["ci"][1] < 0)))
        g = r["vs_deepseek"][k]
        N[p + k + "agree"], N[p + k + "kappa"] = P(g["agree"]), f"{g['kappa']:.2f}"
        N[p + k + "onlyDS"], N[p + k + "onlyCL"] = str(g["only_b_pass"]), str(g["only_a_pass"])
        N[p + k + "passCL"], N[p + k + "passDS"] = P(g["pass_a"]), P(g["pass_b"])
    for t, _ in TOT:
        N[p + "DS" + t] = P(r["kling_deepseek"]["totals"][t]["score"])
    d = r["deepseek"]
    for t, _ in TOT:
        N[p + "DSM" + t] = P(d["magi"]["totals"][t]["score"])
        c = d["magi"]["totals"][t]["ci"]
        N[p + "DSM" + t + "CI"] = f"{100 * c[0]:.1f}, {100 * c[1]:.1f}" if c else "--"
        c = d["kling"]["totals"][t]["ci"]
        N[p + "DSK" + t + "CI"] = f"{100 * c[0]:.1f}, {100 * c[1]:.1f}" if c else "--"
        x = d["paired"]["totals"][t]
        N[p + "DSdiff" + t] = S(x["diff"])
        N[p + "DSdiff" + t + "CI"] = CIs(x["ci"]).strip(" []") if x.get("ci") else "--"
        x = d["paired_s01"]["totals"][t]
        N[p + "DSdiffs" + t] = S(x["diff"])
        N[p + "DSdiffs" + t + "CI"] = CIs(x["ci"]).strip(" []") if x.get("ci") else "--"
        N[p + "DSKs" + t] = P(d["kling_s01"]["totals"][t]["score"])
    for dd in DIMS[s]:
        N[p + "DSM" + MAC.get(dd, dd)] = P(d["magi"]["dims"][dd]["score"])
        N[p + "DSK" + MAC.get(dd, dd)] = P(d["kling"]["dims"][dd]["score"])
    sg = d["sign"]
    N[p + "DSsignM"], N[p + "DSsignK"], N[p + "DSsignT"] = str(sg["magi_better"]), str(sg["kling_better"]), str(sg["ties"])
    N[p + "DSsignp"] = f"{sg['p']:.2f}"
    for m, mk in (("magi-2", "M"), ("kling-4.0", "K")):
        for kd, x in d["kinds"][m].items():
            N[p + "DS" + mk + "kind" + kd] = P(x["pass"])
    N[p + "DScost"] = f"{d['status']['cost']:.2f}"
    for k in A["passes"]:
        g = r["claude_vs_deepseek_magi"][k]
        N[p + k + "agreeM"], N[p + k + "kappaM"] = P(g["agree"]), f"{g['kappa']:.2f}"
    for m, mk in (("magi-2", "M"), ("kling-4.0", "K")):
        g = r["self"][m]
        N[p + "self" + mk], N[p + "selfkappa" + mk] = P(g["agree"]), f"{g['kappa']:.2f}"
    cm = r["camera"]
    N[p + "camM"], N[p + "camK"], N[p + "camn"] = str(cm["magi-2"]["pass"]), str(cm["kling-4.0"]["pass"]), str(cm["magi-2"]["n"])
open(os.path.join(ROOT, "tables", "numbers.tex"), "w").write(
    "% generated by make_report.py from analysis.json; do not edit\n"
    + "".join(f"\\newcommand{{\\N{k}}}{{{v}}}\n" for k, v in sorted(N.items())))
print(os.path.join(ROOT, "tables", "numbers.tex"), len(N), "numbers")
