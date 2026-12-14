"""Figures of the three-evaluator report, from analysis.json and paper_data.json.
  python make_figures.py <paper dir>  -> figures/fig*.pdf (+ png for checking)
Okabe-Ito colours. Outcome colours: MAGI-2 blue, tie grey, Kling 4.0 vermillion. Evaluator colours: human green,
Claude orange, Astra reddish purple. Figure 2 (pipeline) is drawn in draw.io (figures/fig2_pipeline.drawio)."""
import json, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.patches import Patch
from matplotlib.colors import ListedColormap, BoundaryNorm

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
A = json.load(open(os.path.join(ROOT, "analysis.json")))
OUT = os.path.join(ROOT, "figures"); os.makedirs(OUT, exist_ok=True)
MM = 1 / 25.4
SUITES = ["t2v", "i2v"]; SN = {"t2v": "文生视频（T2V）", "i2v": "图生视频（I2V）"}
OC = {"magi": "#0072B2", "tie": "#D9D9D9", "kling": "#D55E00"}
EC = {"human": "#009E73", "claude": "#E69F00", "astra": "#CC79A7"}
EN = {"human": "人工盲评", "claude": "Claude Opus 5.5", "astra": "GPT-6.3 Astra", "astra120": "GPT-6.3 Astra（120 对）"}

def style():
    have = {f.name for f in font_manager.fontManager.ttflist}
    latin = [f for f in ("Arial", "Helvetica") if f in have] or ["DejaVu Sans"]
    cjk = [f for f in ("STHeiti", "Heiti SC", "PingFang SC") if f in have]
    plt.rcParams.update({"font.family": latin[:1] + cjk[:1] + ["DejaVu Sans"], "font.size": 7, "axes.labelsize": 7,
        "axes.titlesize": 7.5, "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5, "axes.linewidth": 0.6,
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False, "axes.unicode_minus": False,
        "pdf.fonttype": 42, "savefig.dpi": 300, "savefig.bbox": "tight", "savefig.pad_inches": 0.02})
def save(fig, stem):
    fig.savefig(os.path.join(OUT, f"{stem}.pdf")); fig.savefig(os.path.join(OUT, f"{stem}.png")); plt.close(fig)
def panel(ax, k): ax.text(-0.02, 1.04, k, transform=ax.transAxes, fontweight="bold", fontsize=9, ha="right", va="bottom")

def fig1():
    """(a)(b) pair-level verdict shares per evaluator; MAGI-2 win rate with 95% CI on the right axis"""
    fig, axes = plt.subplots(1, 2, figsize=(170 * MM, 52 * MM), sharey=True)
    rows = ["human", "claude", "astra", "astra120"]
    for ax, s, k in zip(axes, SUITES, "ab"):
        L = A["suites"][s]["lean"]
        for i, ev in enumerate(rows):
            d = L[f"{ev}/overall"]; n = d["n"]; left = 0
            for o in ("magi", "tie", "kling"):
                w = d[o] / n; ax.barh(i, w, left=left, color=OC[o], height=0.62, edgecolor="white", linewidth=0.5)
                if d[o]: ax.text(left + w / 2, i, str(d[o]), ha="center", va="center", fontsize=6.3, color="white" if o != "tie" else "#333333")
                left += w
            lo, hi = d["ci"]; wr = d["magi_winrate"]
            ax.plot([lo, hi], [i - 0.42, i - 0.42], color="black", lw=0.8); ax.plot([wr], [i - 0.42], "o", color="black", ms=2.6)
        ax.axvline(0.5, color="#555555", lw=0.6, ls="--", zorder=0)
        ax.set_yticks(range(len(rows))); ax.set_yticklabels([EN[r] for r in rows])
        if k == "a": ax.invert_yaxis()
        ax.set_xlim(0, 1); ax.set_xticks([0, .25, .5, .75, 1]); ax.set_xticklabels(["0", "25%", "50%", "75%", "100%"])
        ax.set_xlabel("逐对判定的占比"); ax.set_title(SN[s]); panel(ax, k)
    fig.legend(handles=[Patch(color=OC["magi"], label="MAGI-2 更好"), Patch(color=OC["tie"], label="持平"), Patch(color=OC["kling"], label="Kling 4.0 更好")],
               loc="upper center", ncol=3, bbox_to_anchor=(0.55, 1.08))
    fig.tight_layout(); save(fig, "fig1_overview")

def fig3():
    """agreement on the overall lean (both evaluators decisive), with human-human and majority guess"""
    fig, axes = plt.subplots(1, 2, figsize=(170 * MM, 55 * MM), sharey=True)
    keys = [("claude~human", "Claude ~ 人工", EC["claude"]), ("astra~human", "Astra ~ 人工", EC["astra"]), ("claude~astra", "Claude ~ Astra", "#56B4E9")]
    for ax, s, k in zip(axes, SUITES, "ab"):
        S = A["suites"][s]
        for i, (key, lab, c) in enumerate(keys):
            d = S["agree"][key]; ax.bar(i, d["rate"], color=c, width=0.62)
            ax.errorbar(i, d["rate"], yerr=[[d["rate"] - d["ci"][0]], [d["ci"][1] - d["rate"]]], color="black", lw=0.8, capsize=2)
            ax.text(i, d["ci"][1] + 0.025, f"{d['agree']}/{d['n']}", ha="center", fontsize=6.2, color="black")
        hp = S["human_pairs"]; r = hp["h2h_agree"] / hp["h2h_n"]; lo, hi = hp["h2h_ci"]
        ax.bar(3, r, color="none", edgecolor=EC["human"], hatch="////", width=0.62, lw=0.8)
        ax.errorbar(3, r, yerr=[[r - lo], [hi - r]], color="black", lw=0.8, capsize=2)
        ax.text(3, hi + 0.025, f"{hp['h2h_agree']}/{hp['h2h_n']}", ha="center", fontsize=6.2)
        for i, (key, _, _) in enumerate(keys[:2]):   # always-guess-majority baseline on the same pairs as this bar
            d = S["agree"][key]; ax.plot([i - 0.36, i + 0.36], [d["baseline"] / d["n"]] * 2, color="black", lw=1.0, ls=(0, (2.5, 1.5)), zorder=5)
        ax.axhline(0.5, color="#888888", lw=0.5, ls=":")
        ax.set_xticks(range(4)); ax.set_xticklabels([x[1] for x in keys] + ["人工 ~ 人工"])
        ax.set_ylim(0, 1.02); ax.set_yticks([0, .25, .5, .75, 1]); ax.set_yticklabels(["0", "25%", "50%", "75%", "100%"])
        ax.set_title(SN[s]); panel(ax, k)
    axes[0].set_ylabel("整体倾向一致的比例 ↑")
    from matplotlib.lines import Line2D
    fig.legend(handles=[Line2D([], [], color="black", lw=1.0, ls=(0, (2.5, 1.5)), label="总猜人工多数（同一批对）"), Line2D([], [], color="#888888", lw=0.5, ls=":", label="50%")],
               loc="upper center", ncol=2, bbox_to_anchor=(0.53, 1.07))
    fig.tight_layout(); save(fig, "fig3_agreement")

def fig4():
    """prompt x evaluator: sum of pair leans over samples 0 and 1 (-2..2)"""
    P = json.load(open(os.path.join(ROOT, "paper_data.json")))["pairs"]
    sgn = lambda x: (x > 0) - (x < 0)
    def lean(p, ev):
        if ev == "human": return sgn(sum(r["s"][0] for r in p["human"]))
        if ev == "astra": return sgn(p["astra"]["s"][0])
        return sgn(sum(v["w"] or 0 for v in p["claude"].values()))
    cmap = ListedColormap(["#D55E00", "#F0B48C", "#F2F2F2", "#8CC0E0", "#0072B2"]); norm = BoundaryNorm([-2.5, -1.5, -.5, .5, 1.5, 2.5], 5)
    fig, axes = plt.subplots(2, 1, figsize=(170 * MM, 62 * MM))
    evs = ["human", "claude", "astra"]
    for ax, s, k in zip(axes, SUITES, "ab"):
        prompts = [f"{s[0]}{i:02d}" for i in range(1, 21)]
        M = np.array([[sum(lean(P[f"{s}/{pr}-{j}"], ev) for j in (0, 1)) for pr in prompts] for ev in evs])
        ax.imshow(M, cmap=cmap, norm=norm, aspect="auto")
        for (y, x), v in np.ndenumerate(M):
            ax.text(x, y, f"{v:+d}" if v else "0", ha="center", va="center", fontsize=5.8, color="white" if abs(v) == 2 else "#222222")
        ax.set_xticks(range(20)); ax.set_xticklabels(prompts, fontsize=6); ax.set_yticks(range(3)); ax.set_yticklabels([EN[e] for e in evs])
        for sp in ax.spines.values(): sp.set_visible(False)
        ax.tick_params(length=0); ax.set_title(SN[s], loc="left", pad=3); panel(ax, k)
    fig.tight_layout(h_pad=0.6); save(fig, "fig4_prompts")

def fig5():
    """MAGI-2 win rate per item (overall, quality, motion, prompt) per evaluator, 80 common pairs"""
    fig, axes = plt.subplots(1, 2, figsize=(170 * MM, 50 * MM), sharey=True)
    items = [("overall", "整体"), ("quality", "画面质量"), ("motion", "运动与物理"), ("prompt", "提示词遵循")]
    evs = ["human", "claude", "astra"]; w = 0.26
    for ax, s, k in zip(axes, SUITES, "ab"):
        L = A["suites"][s]["lean"]
        for j, ev in enumerate(evs):
            for i, (it, _) in enumerate(items):
                d = L[f"{ev}/{it}"]; x = i + (j - 1) * w
                ax.bar(x, d["magi_winrate"], width=w * 0.92, color=EC[ev])
                ax.errorbar(x, d["magi_winrate"], yerr=[[d["magi_winrate"] - d["ci"][0]], [d["ci"][1] - d["magi_winrate"]]], color="black", lw=0.6, capsize=1.5)
        ax.axhline(0.5, color="#555555", lw=0.6, ls="--")
        ax.set_xticks(range(4)); ax.set_xticklabels([x[1] for x in items]); ax.set_ylim(0, 1)
        ax.set_yticks([0, .25, .5, .75, 1]); ax.set_yticklabels(["0", "25%", "50%", "75%", "100%"]); ax.set_title(SN[s]); panel(ax, k)
    axes[0].set_ylabel("MAGI-2 胜率（平局计半）")
    fig.legend(handles=[Patch(color=EC[e], label=EN[e]) for e in evs], loc="upper center", ncol=3, bbox_to_anchor=(0.53, 1.07))
    fig.tight_layout(); save(fig, "fig5_items")

style(); fig1(); fig3(); fig4(); fig5()
print("ok")
