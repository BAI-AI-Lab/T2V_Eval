"""analysis.json -> tables/*.tex and tables/numbers.tex (every number in main.tex comes from here)."""
import json, os, sys
from decimal import Decimal, ROUND_HALF_UP
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
A = json.load(open(os.path.join(ROOT, "analysis.json")))
T = os.path.join(ROOT, "tables"); os.makedirs(T, exist_ok=True)
SU = {"t2v": "T2V", "i2v": "I2V"}; L = {"t2v": "TV", "i2v": "IV"}
EVN = {"human": "人工盲评", "claude": r"\cl{}", "astra": r"\astra{}", "astra120": r"\astra{}（120 对）"}
pct = lambda x: str(Decimal(repr(100 * x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
def ci(c): return f"[{pct(c[0])}, {pct(c[1])}]"
def pval(p): return f"{p:.3f}" if p >= 0.001 else "<0.001"
N = []
def mac(name, val): N.append(f"\\newcommand{{\\N{name}}}{{{val}}}")
alpha = {"human": "H", "claude": "C", "astra": "A", "astra120": "AA"}
# main table
rows = []
for s in ("t2v", "i2v"):
    S = A["suites"][s]
    for j, ev in enumerate(("human", "claude", "astra", "astra120")):
        d = S["lean"][f"{ev}/overall"]; pr = S["prompt"][ev]
        star = "$^{*}$" if pr["p_sign"] < 0.05 else ""
        lead = f"\\multirow{{4}}{{*}}{{{SU[s]}}}" if j == 0 else ""
        rows.append(f"{lead} & {EVN[ev]} & {d['n']} & {d['magi']} & {d['tie']} & {d['kling']} & {pct(d['magi_winrate'])} {ci(d['ci'])} & {pr['magi']} / {pr['tie']} / {pr['kling']} & {pval(pr['p_sign'])}{star} \\\\")
        p = L[s] + alpha[ev]
        mac(p + "n", d["n"]); mac(p + "m", d["magi"]); mac(p + "t", d["tie"]); mac(p + "k", d["kling"])
        mac(p + "wr", pct(d["magi_winrate"])); mac(p + "ci", ci(d["ci"]))
        mac(p + "pm", pr["magi"]); mac(p + "pt", pr["tie"]); mac(p + "pk", pr["kling"]); mac(p + "pp", pval(pr["p_sign"]))
        for it in ("quality", "motion", "prompt"):
            q = S["lean"].get(f"{ev}/{it}")
            if q: mac(p + {"quality": "Q", "motion": "M", "prompt": "P"}[it] + "wr", pct(q["magi_winrate"])); mac(p + {"quality": "Q", "motion": "M", "prompt": "P"}[it] + "ci", ci(q["ci"]))
    if s == "t2v": rows.append(r"\midrule")
open(os.path.join(T, "main.tex"), "w").write(
    "\\begin{tabular}{llrrrrlll}\n\\toprule\n题库 & 评审 & 对数 & M & 平 & K & \\magi{} 胜率 (\\%) [95\\% 区间] & 按题 M / 平 / K & 符号检验 $p$ $\\downarrow$ \\\\\n\\midrule\n"
    + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n")
# agreement table: each AI~human row followed by the always-guess-majority baseline on the same pairs
KEYS = [("claude~human", r"\cl{} 与人工"), ("astra~human", r"\astra{} 与人工"), ("claude~astra", r"\cl{} 与 \astra{}")]
def cell(d, k="agree"): return f"{d[k]}/{d['n']}（{pct(d[k] / d['n'])}）"
rows = []
for k, lab in KEYS:
    a, b = A["suites"]["t2v"]["agree"][k], A["suites"]["i2v"]["agree"][k]; P = A["pooled"][k]
    rows.append(f"{lab} & {cell(a)} {ci(a['ci'])} & {cell(b)} {ci(b['ci'])} & {cell(P)} {ci(P['ci'])} \\\\")
    nm = {"claude~human": "CH", "astra~human": "AH", "claude~astra": "CA"}[k]
    for s_, d in (("TV", a), ("IV", b)): mac(s_ + "ag" + nm, cell(d)); mac(s_ + "ag" + nm + "r", pct(d["agree"] / d["n"])); mac(s_ + "ag" + nm + "ci", ci(d["ci"]))
    mac("ag" + nm, cell(P)); mac("ag" + nm + "r", pct(P["rate"])); mac("ag" + nm + "ci", ci(P["ci"]))
    if "baseline" in P:
        rows.append(f"\\quad 总猜人工多数（同一批对） & {cell(a, 'baseline')} & {cell(b, 'baseline')} & {cell(P, 'baseline')} \\\\")
        mac("bl" + nm, cell(P, "baseline")); mac("bl" + nm + "r", pct(P["baseline"] / P["n"]))
        for s_, d in (("TV", a), ("IV", b)): mac(s_ + "bl" + nm, cell(d, "baseline"))
hh = [{"agree": A["suites"][s_]["human_pairs"]["h2h_agree"], "n": A["suites"][s_]["human_pairs"]["h2h_n"], "ci": A["suites"][s_]["human_pairs"]["h2h_ci"]} for s_ in ("t2v", "i2v")]
rows.append(r"\midrule")
H = A["pooled"]["human~human"]
rows.append(f"人工与人工（同一对两名评审） & {cell(hh[0])} {ci(hh[0]['ci'])} & {cell(hh[1])} {ci(hh[1]['ci'])} & {cell(H)} {ci(H['ci'])} \\\\")
open(os.path.join(T, "agreement.tex"), "w").write("\\begin{tabular}{llll}\n\\toprule\n比较 & T2V $\\uparrow$ & I2V $\\uparrow$ & 合计 $\\uparrow$ \\\\\n\\midrule\n" + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n")
mac("aghh", cell(H)); mac("aghhr", pct(H["rate"])); mac("aghhci", ci(H["ci"]))
for s_, d in (("TV", hh[0]), ("IV", hh[1])): mac(s_ + "aghh", cell(d))
bl = [A["suites"][s_]["baseline_majority"] for s_ in ("t2v", "i2v")]
for s_, d in (("TV", bl[0]), ("IV", bl[1])): mac(s_ + "agbl", cell(d)); mac(s_ + "agblr", pct(d["rate"]))
# item agreement table
rows = []
for it, lab in (("quality", "画面质量"), ("motion", "运动与物理"), ("prompt", "提示词遵循")):
    r = [lab]
    for k in ("claude~human", "astra~human"):
        for s in ("t2v", "i2v"):
            d = A["suites"][s]["agree_items"][f"{k}/{it}"]; r.append(cell(d))
            mac(L[s] + "it" + {"claude~human": "CH", "astra~human": "AH"}[k] + {"quality": "Q", "motion": "M", "prompt": "P"}[it], f"{d['agree']}/{d['n']}")
    rows.append(" & ".join(r) + " \\\\")
open(os.path.join(T, "items.tex"), "w").write("\\begin{tabular}{lllll}\n\\toprule\n& \\multicolumn{2}{c}{\\cl{} 与人工 $\\uparrow$} & \\multicolumn{2}{c}{\\astra{} 与人工 $\\uparrow$} \\\\\n\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}\n项目 & T2V & I2V & T2V & I2V \\\\\n\\midrule\n" + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n")
# Claude dimension table
DZ = {"visual": "画面质量", "aesthetics": "美感", "realism": "真实感", "temporal": "时序一致性", "motion": "运动质量", "physics": "物理合理性",
      "structure": "结构保真", "content": "内容完整", "attribute": "属性绑定", "spatial": "空间关系", "action": "动作与事件", "camera_style": "镜头与风格",
      "subject_fidelity": "首帧主体保真", "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化"}
GRP = {"visual": "质", "aesthetics": "质", "realism": "质", "structure": "质", "temporal": "动", "motion": "动", "physics": "动"}
order = list(DZ)
rows = []
for d in order:
    r = [f"{DZ[d]}（{GRP.get(d, '遵')}）"]
    for s in ("t2v", "i2v"):
        x = A["suites"][s]["claude_dims"].get(d)
        r += [str(x["magi"]), str(x["tie"]), str(x["kling"])] if x else ["--", "--", "--"]
    rows.append(" & ".join(r) + " \\\\")
open(os.path.join(T, "claude_dims.tex"), "w").write("\\begin{tabular}{lrrrrrr}\n\\toprule\n& \\multicolumn{3}{c}{T2V（40 对）} & \\multicolumn{3}{c}{I2V（40 对）} \\\\\n\\cmidrule(lr){2-4}\\cmidrule(lr){5-7}\n维度（归入的项目） & M & 平 & K & M & 平 & K \\\\\n\\midrule\n" + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n")
# misc numbers
P = A["pooled"]; cc = P["claude_consistent"]
mac("ccons", cc["consistent"]); mac("cn", cc["n"]); mac("cconsr", pct(cc["consistent"] / cc["n"])); mac("cflip", cc["flip"]); mac("cflipr", f"{100 * cc['flip'] / cc['n']:.1f}")
for s_ in ("t2v", "i2v"):
    ap = A["suites"][s_]["astra_position"]; hp_ = A["suites"][s_]["human_position"]
    mac(L[s_] + "apmt", f"{ap['picked_magi_when_top']}/{ap['magi_top'][0]}"); mac(L[s_] + "apmb", f"{ap['picked_magi_when_bottom']}/{ap['kling_top'][0]}")
    mac(L[s_] + "aptopr", pct(ap["top_rate_balanced"])); mac(L[s_] + "app", pval(ap["p"]))
    mac(L[s_] + "hpmr", f"{hp_['picked_magi_when_right']}/{hp_['magi_right'][0]}"); mac(L[s_] + "hpml", f"{hp_['picked_magi_when_left']}/{hp_['magi_left'][0]}")
    mac(L[s_] + "hprightr", pct(hp_["right_rate_balanced"])); mac(L[s_] + "hpp", pval(hp_["p"]))
hr_ = P["human_repeat"]; mac("hrep", hr_["agree"]); mac("hrepn", hr_["n"]); mac("hrepdec", hr_["agree"] - hr_["tie_tie"]); mac("hreptt", hr_["tie_tie"])
for s in ("t2v", "i2v"):
    S = A["suites"][s]; hp = S["human_pairs"]
    mac(L[s] + "two", hp["two_raters"]); mac(L[s] + "one", hp["one_rater"]); mac(L[s] + "three", hp["three_raters"])
    x = S["astra_sample2"]; mac(L[s] + "sm", x["magi"]); mac(L[s] + "st", x["tie"]); mac(L[s] + "sk", x["kling"])
    mac(L[s] + "blguess", "MAGI-2" if S["baseline_majority"]["guess"] == 1 else "Kling 4.0")
# per-prompt agreement lists (prompt-level lean: sum over samples 0,1 of pair leans)
PD = json.load(open(os.path.join(ROOT, "paper_data.json")))["pairs"]
sg = lambda x: (x > 0) - (x < 0)
def pl(p, ev):
    if ev == "human": return sg(sum(r["s"][0] for r in p["human"]))
    if ev == "astra": return sg(p["astra"]["s"][0])
    return sg(sum(v["w"] or 0 for v in p["claude"].values()))
for s in ("t2v", "i2v"):
    allm, allk, conf = [], [], []
    for i in range(1, 21):
        pr = f"{s[0]}{i:02d}"; v = [sg(sum(pl(PD[f"{s}/{pr}-{j}"], ev) for j in (0, 1))) for ev in ("human", "claude", "astra")]
        if all(x == 1 for x in v): allm.append(pr)
        if all(x == -1 for x in v): allk.append(pr)
        if 1 in v and -1 in v: conf.append(pr)
    mac(L[s] + "allm", "、".join(allm) or "无"); mac(L[s] + "allmn", len(allm)); mac(L[s] + "allk", "、".join(allk) or "无"); mac(L[s] + "allkn", len(allk))
    mac(L[s] + "conf", "、".join(conf) or "无"); mac(L[s] + "confn", len(conf))
rates = [A["suites"][s]["agree_items"][k]["rate"] for s in ("t2v", "i2v") for k in A["suites"][s]["agree_items"]]
mac("itagmin", pct(min(rates))); mac("itagmax", pct(max(rates)))
iv = [A["suites"]["i2v"]["lean"][f"{e}/{it}"]["magi_winrate"] for e in ("human", "claude", "astra") for it in ("quality", "motion", "prompt")]
mac("IVitmin", pct(min(iv))); mac("IVitmax", pct(max(iv)))
mac("hhn", A["pooled"]["human~human"]["n"])
open(os.path.join(T, "numbers.tex"), "w").write("\n".join(N) + "\n")
print(len(N), "macros")
