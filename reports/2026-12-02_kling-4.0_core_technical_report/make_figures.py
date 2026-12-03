"""Figures of the Kling 4.0 core report, from analysis.json and paper_data.json (no prompt text).

  python make_figures.py <paper dir>      -> <paper dir>/figures/fig*.pdf (+ png for checking)

Okabe-Ito colours: T2V blue, I2V vermillion in every figure; the v1-prompt sample is the same colour, hollow or
hatched. Chinese labels in a CJK sans font next to Arial. Figure 2 (pipeline) is drawn in draw.io
(figures/fig2_pipeline.drawio), not here.
"""
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
A = json.load(open(os.path.join(ROOT, "analysis.json")))
D = json.load(open(os.path.join(ROOT, "paper_data.json")))
OUT = os.path.join(ROOT, "figures")
os.makedirs(OUT, exist_ok=True)
MM = 1 / 25.4
SUITES = ["t2v", "i2v"]
SN = {"t2v": "文生视频（T2V）", "i2v": "图生视频（I2V）"}
COLOR = {"t2v": "#0072B2", "i2v": "#D55E00"}
GREY, LIGHT, DARK = "#999999", "#E4E4E4", "#555555"
DIM_ZH = {"visual": "画面质量", "temporal": "时序一致性", "motion": "运动质量", "physics": "物理合理性",
          "structure": "结构保真", "action": "动作与事件", "camera_style": "镜头与风格", "content": "内容完整",
          "attribute": "属性绑定", "spatial": "空间关系", "subject_fidelity": "首帧主体保真",
          "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化"}
DIMS = {"t2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "content",
                "attribute", "spatial"],
        "i2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "subject_fidelity",
                "background_fidelity", "text_change"]}
UNION = ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "content", "attribute",
         "spatial", "subject_fidelity", "background_fidelity", "text_change"]
TOT = [("total", "总分"), ("quality", "质量分"), ("adherence", "遵循分")]


def style():
    have = {f.name for f in font_manager.fontManager.ttflist}
    latin = [f for f in ("Arial", "Helvetica", "Liberation Sans") if f in have] or ["DejaVu Sans"]
    cjk = [f for f in ("STHeiti", "Heiti SC", "PingFang SC", "Noto Sans CJK SC") if f in have]
    plt.rcParams.update({
        "font.family": latin[:1] + cjk[:1] + ["DejaVu Sans"], "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7.5,
        "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5, "axes.linewidth": 0.6,
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False, "axes.unicode_minus": False,
        "hatch.linewidth": 0.5, "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 300, "savefig.bbox": "tight",
        "savefig.pad_inches": 0.02})


def save(fig, stem):
    fig.savefig(os.path.join(OUT, f"{stem}.pdf"))
    fig.savefig(os.path.join(OUT, f"{stem}.png"))
    plt.close(fig)


def panel(ax, s, x=-0.1):
    ax.text(x, 1.04, s, transform=ax.transAxes, fontsize=8.5, fontweight="bold", va="bottom", ha="left")


def pct(x):
    return 100 * x


def fig1_overview():
    fig, (a, b) = plt.subplots(1, 2, figsize=(170 * MM, 72 * MM), gridspec_kw={"width_ratios": [1, 1.25], "wspace": 0.55})
    # (a) checklist items per dimension, by source, both suites
    rows = UNION
    y = np.arange(len(rows))[::-1]
    h = 0.38
    for k, s in enumerate(SUITES):
        cnt = {d: {"generic": 0, "prompt": 0, "tool": 0} for d in rows}
        for p in D["suites"][s]["prompts"]:
            for it in p["items"]:
                cnt[it["dim"]][it["source"]] += 1
        off = h / 2 if s == "t2v" else -h / 2
        left = np.zeros(len(rows))
        for src, fc, hatch in (("generic", LIGHT, None), ("prompt", COLOR[s], None), ("tool", "white", "/////")):
            w = np.array([cnt[d][src] for d in rows], float)
            a.barh(y + off, w, h * 0.95, left=left, color=fc, edgecolor=COLOR[s] if src != "generic" else GREY,
                   lw=0.5, hatch=hatch)
            left += w
        for yy, tot in zip(y + off, left):
            if tot:
                a.text(tot + 1.5, yy, f"{int(tot)}", va="center", fontsize=5.5, color=DARK)
    a.set_yticks(y)
    a.set_yticklabels([DIM_ZH[d] for d in rows])
    a.set_xlabel("检查项数")
    a.set_xlim(0, 115)
    hd = [Patch(facecolor=LIGHT, edgecolor=GREY, lw=0.5, label="通用项"),
          Patch(facecolor=COLOR["t2v"], edgecolor=COLOR["t2v"], lw=0.5, label="专项（T2V）"),
          Patch(facecolor=COLOR["i2v"], edgecolor=COLOR["i2v"], lw=0.5, label="专项（I2V）"),
          Patch(facecolor="white", edgecolor=DARK, hatch="/////", lw=0.5, label="工具测量项")]
    a.legend(handles=hd, loc="lower right", fontsize=6)
    panel(a, "a", -0.32)
    a.set_title("两套题库的检查项构成（上条 T2V，下条 I2V）", loc="left", fontsize=7)
    # (b) scores with 95% intervals
    labels = [t[1] for t in TOT] + [DIM_ZH[d] for d in UNION]
    y = np.arange(len(labels))[::-1]
    for s, off in (("t2v", 0.17), ("i2v", -0.17)):
        m = A["suites"][s]["main"]
        vals = [m["totals"][k] for k, _ in TOT] + [m["dims"].get(d) for d in UNION]
        for yy, v in zip(y, vals):
            if not v:
                continue
            lo, hi = pct(v["ci"][0]), pct(v["ci"][1])
            b.plot([lo, hi], [yy + off] * 2, color=COLOR[s], lw=1.0)
            b.plot(pct(v["score"]), yy + off, "o", ms=3.2, color=COLOR[s], mec="white", mew=0.4)
    b.axhline(y[2] - 0.5, color=GREY, lw=0.5, ls=(0, (2, 2)))
    b.set_yticks(y)
    b.set_yticklabels(labels)
    for t in b.get_yticklabels()[:3]:
        t.set_fontweight("bold")
    b.set_xlabel("得分 ↑（百分制，横线为 95% 区间）")
    b.set_xlim(45, 101)
    b.legend(handles=[Line2D([], [], color=COLOR[s], marker="o", ms=3.2, lw=1.0, label=SN[s]) for s in SUITES],
             loc="upper left", fontsize=6)
    panel(b, "b", -0.3)
    b.set_title("Kling 4.0 各维度得分", loc="left", fontsize=7)
    save(fig, "fig1_overview")


def fig3_heatmap():
    fig, axes = plt.subplots(1, 2, figsize=(170 * MM, 92 * MM), gridspec_kw={"wspace": 0.28})
    for ax, s, lab in zip(axes, SUITES, "ab"):
        cmap = plt.get_cmap("Blues" if s == "t2v" else "Oranges")
        pp = {p["id"]: p for p in A["suites"][s]["per_prompt"]}
        ids = sorted(pp)
        dims = DIMS[s]
        M = np.array([[pct(pp[i]["dims"][d]) if d in pp[i]["dims"] else np.nan for d in dims] for i in ids])
        ax.imshow(np.ma.masked_invalid(M), cmap=cmap, vmin=0, vmax=100, aspect="auto")
        for r in range(M.shape[0]):
            for c in range(M.shape[1]):
                v = M[r, c]
                txt = "–" if np.isnan(v) else f"{v:.0f}"
                ax.text(c, r, txt, ha="center", va="center", fontsize=5,
                        color="white" if (not np.isnan(v) and v > 70) else "black")
        ax.set_xticks(range(len(dims)))
        ax.set_xticklabels([DIM_ZH[d] for d in dims], rotation=55, ha="right", rotation_mode="anchor")
        ax.set_yticks(range(len(ids)))
        ax.set_yticklabels(ids)
        ax.tick_params(length=0)
        for sp in ax.spines.values():
            sp.set_visible(False)
        panel(ax, lab, -0.14)
        ax.set_title(SN[s] + "：逐题、逐维度得分（3 个视频的平均）", loc="left", fontsize=7)
    save(fig, "fig3_prompts")


def fig4_version():
    fig, (a, b) = plt.subplots(1, 2, figsize=(170 * MM, 74 * MM), gridspec_kw={"width_ratios": [1.45, 1], "wspace": 0.5})
    labels = [t[1] for t in TOT] + [DIM_ZH[d] for d in UNION]
    y = np.arange(len(labels))[::-1]
    for s, off in (("t2v", 0.17), ("i2v", -0.17)):
        pr = A["suites"][s]["version"]["paired"]
        vals = [pr["totals"][k] for k, _ in TOT] + [pr["dims"].get(d) for d in UNION]
        for yy, v in zip(y, vals):
            if not v or v.get("diff") is None:
                continue
            lo, hi = pct(v["ci"][0]), pct(v["ci"][1])
            sig = lo > 0 or hi < 0
            a.plot([lo, hi], [yy + off] * 2, color=COLOR[s], lw=1.0)
            a.plot(pct(v["diff"]), yy + off, "o", ms=3.2, color=COLOR[s] if sig else "white", mec=COLOR[s], mew=0.8)
    a.axvline(0, color=DARK, lw=0.6)
    a.axhline(y[2] - 0.5, color=GREY, lw=0.5, ls=(0, (2, 2)))
    a.set_yticks(y)
    a.set_yticklabels(labels)
    for t in a.get_yticklabels()[:3]:
        t.set_fontweight("bold")
    a.set_xlabel("v2 − v1 得分差（百分点，横线为配对 95% 区间）")
    hd = [Line2D([], [], color=COLOR[s], marker="o", ms=3.2, lw=1.0, label=SN[s]) for s in SUITES]
    hd += [Line2D([], [], color=DARK, marker="o", ms=3.2, lw=0, mfc="white", mec=DARK, label="区间含 0（空心）")]
    a.legend(handles=hd, loc="upper right", fontsize=6)
    panel(a, "a", -0.3)
    a.set_title("提示词末尾加“一镜到底”一句后的变化", loc="left", fontsize=7)
    # (b) videos with a cut: judge's temporal item and the frame-difference detector
    x = np.arange(2)
    w = 0.36
    for k, s in enumerate(SUITES):
        c = A["suites"][s]["cuts"]
        for j, ver in enumerate(("v1", "v2")):
            n = c[ver]["videos"]
            jf = 100 * len(c[ver]["judge_fail"]) / n
            de = 100 * len(c[ver]["detector"]) / n
            xx = x[k] + (j - 0.5) * w
            b.bar(xx, jf, w * 0.9, color=COLOR[s] if ver == "v2" else "white", edgecolor=COLOR[s], lw=0.7,
                  hatch=None if ver == "v2" else "/////")
            b.plot(xx, de, marker="D", ms=3.5, color=DARK, mfc="none", mew=0.8)
            vi = 100 * len(c[ver]["visual"]) / n
            b.plot(xx, vi, marker="x", ms=4.5, color=DARK, mew=1.0)
            b.text(xx, max(jf, de) + 1.2, f"{len(c[ver]['judge_fail'])}/{n}", ha="center", fontsize=5.8)
    b.set_xticks(x)
    b.set_xticklabels(["T2V", "I2V"])
    b.set_ylabel("含切镜的视频占比 ↓（%）")
    b.set_ylim(0, 26)
    hd = [Patch(facecolor="white", edgecolor=DARK, hatch="/////", lw=0.7, label="v1 提示词（judge 判定）"),
          Patch(facecolor=DARK, edgecolor=DARK, lw=0.7, label="v2 提示词（judge 判定）"),
          Line2D([], [], color=DARK, marker="D", ms=3.5, mfc="none", lw=0, label="帧差检测器"),
          Line2D([], [], color=DARK, marker="x", ms=4.5, mew=1.0, lw=0, label="逐帧查看确认")]
    b.legend(handles=hd, loc="upper right", fontsize=6)
    panel(b, "b", -0.22)
    b.set_title("切镜：三种检查方式", loc="left", fontsize=7)
    save(fig, "fig4_version")


def fig5_spread():
    fig, axes = plt.subplots(2, 1, figsize=(170 * MM, 92 * MM), gridspec_kw={"hspace": 0.55})
    for ax, s, lab in zip(axes, SUITES, "ab"):
        vids = D["suites"][s]["videos"]
        per = A["suites"][s]["spread"]["per_prompt"]  # prompt -> [totals in file order]
        order = sorted(per, key=lambda p: np.mean(per[p]))
        byp = {}
        for v in sorted(vids, key=lambda v: v["v"]):
            byp.setdefault(v["p"], []).append(v)
        for i, p in enumerate(order):
            vals = [pct(t) for t in per[p]]
            vs = byp[p]
            ax.plot([i, i], [min(vals), max(vals)], color=LIGHT, lw=2.2, solid_capstyle="round", zorder=1)
            for t, v in zip(vals, vs):
                ax.plot(i, t, "o", ms=3.0, zorder=3, color=COLOR[s] if v["ver"] == "v2" else "white", mec=COLOR[s], mew=0.8)
            ax.plot(i, np.mean(vals), "_", ms=7, color=DARK, mew=1.0, zorder=2)
        ax.set_xticks(range(len(order)))
        ax.set_xticklabels(order)
        ax.set_ylabel("单个视频总分 ↑")
        ax.set_xlim(-0.6, len(order) - 0.4)
        sp = A["suites"][s]["spread"]
        ax.set_title(f"{SN[s]}：同一提示词 3 个视频的总分（按均值排序；ICC = {sp['icc1']:.2f}）", loc="left", fontsize=7)
        panel(ax, lab, -0.07)
    hd = [Line2D([], [], color=DARK, marker="o", ms=3, lw=0, mfc=DARK, label="v2 提示词的视频"),
          Line2D([], [], color=DARK, marker="o", ms=3, lw=0, mfc="white", label="v1 提示词的视频"),
          Line2D([], [], color=DARK, marker="_", ms=7, lw=0, mew=1.0, label="3 个视频的平均")]
    fig.legend(handles=hd, loc="lower center", bbox_to_anchor=(0.5, -0.04), ncol=3, fontsize=6)
    save(fig, "fig5_spread")


def fig6_cost():
    fig, (a, b) = plt.subplots(1, 2, figsize=(170 * MM, 62 * MM), gridspec_kw={"width_ratios": [1, 1.15], "wspace": 0.4})
    rng = np.random.default_rng(0)
    for k, s in enumerate(SUITES):
        secs = np.array([v["kling"]["sec"] for v in D["suites"][s]["videos"]])
        a.boxplot(secs, positions=[k], widths=0.45, vert=True, showfliers=False, patch_artist=True,
                  boxprops={"facecolor": "white", "edgecolor": COLOR[s], "lw": 0.8},
                  medianprops={"color": COLOR[s], "lw": 1.2}, whiskerprops={"color": COLOR[s], "lw": 0.7},
                  capprops={"color": COLOR[s], "lw": 0.7})
        a.scatter(k + rng.uniform(-0.17, 0.17, len(secs)), secs, s=4, color=COLOR[s], alpha=0.55, lw=0, zorder=3)
        q = A["suites"][s]["kling"]["sec"]
        a.text(k + 0.3, q["median"], f"中位数 {q['median']:.0f} s", fontsize=5.8, va="center")
    a.set_xticks([0, 1])
    a.set_xticklabels(["T2V", "I2V"])
    a.set_xlim(-0.5, 1.9)
    a.set_ylabel("提交到生成完成的时间 ↓（s）")
    panel(a, "a", -0.2)
    a.set_title("Kling 4.0 生成时间（每个视频，720p、10 s）", loc="left", fontsize=7)
    # (b) judge tokens per video: cached input, uncached input, reasoning output, answer output
    parts = [("缓存命中的输入", "hit", LIGHT, None), ("未命中缓存的输入", "miss", GREY, None),
             ("推理输出", "reason", DARK, None), ("答案输出", "answer", "white", "/////")]
    y = np.arange(2)[::-1]
    for k, s in enumerate(SUITES):
        j = A["suites"][s]["judge"]
        nv = A["suites"][s]["kling"]["videos"]
        vals = {"hit": j["cache_hit"] / nv, "miss": (j["prompt_tokens"] - j["cache_hit"]) / nv,
                "reason": j["reasoning"] / nv, "answer": (j["completion"] - j["reasoning"]) / nv}
        left = 0
        for name, key, fc, hatch in parts:
            b.barh(y[k], vals[key] / 1000, 0.45, left=left, color=fc, edgecolor=COLOR[s], lw=0.6, hatch=hatch)
            left += vals[key] / 1000
        cv = A["suites"][s]["judge"]["cost_per_video"]["mean"]
        b.text(left + 0.6, y[k], f"每视频 ${cv:.4f}", va="center", fontsize=5.8)
    b.set_yticks(y)
    b.set_yticklabels(["T2V", "I2V"])
    b.set_xlabel("每个视频的 judge token 数 ↓（千）")
    b.set_xlim(0, 58)
    b.set_ylim(-0.5, 2.2)
    b.legend(handles=[Patch(facecolor=fc, edgecolor=DARK, hatch=h, lw=0.6, label=n) for n, _, fc, h in parts],
             loc="upper left", ncol=2, fontsize=6)
    panel(b, "b", -0.12)
    b.set_title("judge 用量（每个视频约 9 次调用）", loc="left", fontsize=7)
    save(fig, "fig6_cost")


if __name__ == "__main__":
    style()
    fig1_overview()
    fig3_heatmap()
    fig4_version()
    fig5_spread()
    fig6_cost()
    print(OUT)
