"""Figures, tables and the numbers used in main.tex, from analysis.json.

  python make_report.py <report dir>  -> figures/fig*.pdf|png, tables/*.tex, tables/numbers.tex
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


# ---------------------------------------------------------------- figures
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
    r = A["suites"][s]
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
    ax.set_xlabel("得分（Claude 评分）")
    ax.set_title(f"({'ab'[SUITES.index(s)]}) {SL[s]}，{r['n']} 题" + ("，线为 95% 区间" if s == "t2v" else "，题数不足 10，无区间"),
                 loc="left", fontsize=7.5)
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
        a, b = r["per_prompt"]["kling-4.0"][p], r["per_prompt"]["magi-2"][p]
        ax.plot([i, i], [100 * a, 100 * b], color="#BBBBBB", lw=0.8, zorder=1)
        ax.plot(i, 100 * a, "o", ms=4, color=COL["kling-4.0"], zorder=2, label="Kling 4.0" if i == 0 else None)
        ax.plot(i, 100 * b, "s", ms=3.6, color=COL["magi-2"], zorder=2, label="MAGI-2" if i == 0 else None)
    ax.set_xticks(range(len(pids)), pids)
    ax.set_title(f"({'ab'[SUITES.index(s)]}) {SL[s]}", loc="left", fontsize=7.5)
    ax.grid(axis="y", color="#E4E4E4", lw=0.5)
    ax.set_axisbelow(True)
axes[0].set_ylabel("单个视频的总分（Claude 评分）")
axes[0].legend(loc="lower left", ncol=2)
fig.tight_layout(w_pad=1.5)
fig.savefig(os.path.join(ROOT, "figures", "fig2_prompts.pdf"))
fig.savefig(os.path.join(ROOT, "figures", "fig2_prompts.png"))

# ---------------------------------------------------------------- tables (whole tabulars: an \\input between rows breaks \\midrule)
TAB = {}
for s in SUITES:
    r = A["suites"][s]
    lines = []
    for k, lab in TOT + [(d, DIM_ZH[d]) for d in DIMS[s]]:
        mg, kl, ds = get(r["claude"]["magi-2"], k), get(r["claude"]["kling-4.0"], k), get(r["kling_deepseek"], k)
        pr = (r["paired"]["totals"] or {}).get(k) if k in dict(TOT) else r["paired"]["dims"].get(k)
        diff = "--" if not pr or pr.get("diff") is None else S(pr["diff"]) + CIs(pr.get("ci"))
        if pr and pr.get("ci") and (pr["ci"][0] > 0 or pr["ci"][1] < 0):
            diff = r"\textbf{" + diff + "}"
        cells = [P(mg["score"]) + CI(mg.get("ci")), P(kl["score"]) + CI(kl.get("ci")), diff, P(ds["score"])]
        lab = r"\textbf{" + lab + "}" if k in dict(TOT) else lab
        lines.append(f"{lab} & " + " & ".join(cells) + r" \\")
        if k == "adherence":
            lines.append(r"\midrule")
    TAB[s] = lines

head = {"t2v": f"文生视频（T2V），t01--t10，{A['suites']['t2v']['n']} 道题",
        "i2v": f"图生视频（I2V），i01--i06，{A['suites']['i2v']['n']} 道题（不足 10 道，不给区间）"}
body = [r"\begin{tabular}{@{}l cc c c@{}}", r"\toprule",
        r" & \magi{} $\uparrow$ & \kling{} $\uparrow$ & 差值（\magi{} $-$ \kling{}） & \kling{}，DeepSeek 评分 $\uparrow$ \\"]
for s in SUITES:
    body += [r"\midrule", r"\multicolumn{5}{@{}l}{\textbf{" + head[s] + r"}} \\", r"\midrule"] + TAB[s]
body += [r"\bottomrule", r"\end{tabular}"]
open(os.path.join(ROOT, "tables", "main.tex"), "w").write("\n".join(body) + "\n")
lines = []
for s in SUITES:
    g = A["suites"][s]["agreement"]
    bk = g["by_kind"]
    lines.append(f"{SN[s]} & {g['items']} & {P(g['agree'])} & {g['kappa']:.2f} & {P(g['claude_pass_rate'])} & "
                 f"{P(g['deepseek_pass_rate'])} & {g.get('claude_fail_deepseek_pass', 0)} & "
                 f"{g.get('claude_pass_deepseek_fail', 0)} \\\\")
open(os.path.join(ROOT, "tables", "agreement.tex"), "w").write("\n".join(
    [r"\begin{tabular}{@{}l c c c c c c c@{}}", r"\toprule",
     r"题库 & 检查项 & 一致率（\%） & $\kappa$ & Claude 通过率（\%） & DeepSeek 通过率（\%） & 仅 DeepSeek 通过 & 仅 Claude 通过 \\",
     r"\midrule"] + lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")

# ---------------------------------------------------------------- numbers
N = {}
for s in SUITES:
    r, p = A["suites"][s], NP[s]
    N[p + "n"] = str(r["n"])
    for m, mk in (("magi-2", "M"), ("kling-4.0", "K")):
        for k, _ in TOT:
            N[p + mk + k] = P(r["claude"][m]["totals"][k]["score"])
            c = r["claude"][m]["totals"][k]["ci"]
            N[p + mk + k + "CI"] = f"{100 * c[0]:.1f}, {100 * c[1]:.1f}" if c else "--"
        for d in DIMS[s]:
            N[p + mk + MAC.get(d, d)] = P(r["claude"][m]["dims"][d]["score"])
    for k, _ in TOT:
        N[p + "DS" + k] = P(r["kling_deepseek"]["totals"][k]["score"])
        t = r["paired"]["totals"][k]
        N[p + "diff" + k] = S(t["diff"])
        N[p + "diff" + k + "CI"] = CIs(t["ci"]).strip(" []") if t.get("ci") else "--"
        j = r["judges"]["totals"][k]
        N[p + "jdiff" + k] = S(j["diff"])
        N[p + "jdiff" + k + "CI"] = CIs(j["ci"]).strip(" []") if j.get("ci") else "--"
    sg = r["sign"]
    N[p + "signM"], N[p + "signK"], N[p + "signT"] = str(sg["magi_better"]), str(sg["kling_better"]), str(sg["ties"])
    N[p + "signp"] = f"{sg['p']:.2f}"
    g = r["agreement"]
    N[p + "agree"], N[p + "kappa"], N[p + "agreen"] = P(g["agree"]), f"{g['kappa']:.2f}", str(g["items"])
    N[p + "flipCF"], N[p + "flipCP"] = str(g.get("claude_fail_deepseek_pass", 0)), str(g.get("claude_pass_deepseek_fail", 0))
    top = [(k.split("|")[1], n) for k, n in g["flip_dims"].items() if k.startswith("fail|")][:2]
    N[p + "flipCFtop"] = "、".join(f"{DIM_ZH[d]} {n} 项" for d, n in top)
    for m, mk in (("magi-2", "M"), ("kling-4.0", "K")):
        for k, v in r["kinds"][m].items():
            N[p + mk + "kind" + k] = P(v["pass"])
    excl = sum(1 for d, x in r["paired"]["dims"].items() if x.get("ci") and (x["ci"][0] > 0 or x["ci"][1] < 0))
    N[p + "dimexcl"] = str(excl)
    N[p + "unscorable"] = str(sum(r["unscorable"].values()))
open(os.path.join(ROOT, "tables", "numbers.tex"), "w").write(
    "% generated by make_report.py from analysis.json; do not edit\n"
    + "".join(f"\\newcommand{{\\N{k}}}{{{v}}}\n" for k, v in sorted(N.items())))
print(os.path.join(ROOT, "tables", "numbers.tex"), len(N), "numbers")
