"""LaTeX tables and number macros of the Kling 4.0 core report, from analysis.json and paper_data.json.

  python make_tables.py <paper dir>      -> <paper dir>/tables/*.tex (numbers.tex: every number the prose uses)

Item and prompt text comes from batch/datasets/core_*_v2.json (public).
"""
import json
import os
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, "..", ".."))
A = json.load(open(os.path.join(ROOT, "analysis.json")))
D = json.load(open(os.path.join(ROOT, "paper_data.json")))
OUT = os.path.join(ROOT, "tables")
os.makedirs(OUT, exist_ok=True)
SUITES = ["t2v", "i2v"]
SN = {"t2v": "T2V", "i2v": "I2V"}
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
WHAT = {"visual": "清晰度，水印与字幕，渲染瑕疵，光照与色彩",
        "temporal": "无跳变与切镜，主体与背景前后一致，无闪烁",
        "motion": "运动流畅、速度自然，运动幅度符合描述",
        "physics": "重力、碰撞、流体、倒影等（条件项）",
        "structure": "人、动物与物体无多出、缺少或粘连的部分",
        "action": "要求的事件发生（事件项）且先后顺序正确（顺序项）",
        "camera_style": "镜头运动（工具测量）与要求的画风",
        "content": "要求的主体与场景都出现，数量正确",
        "attribute": "颜色、材质、服装等属性落在正确的对象上",
        "spatial": "相对位置与运动方向",
        "subject_fidelity": "主体的外观与输入图一致",
        "background_fidelity": "首帧与背景和输入图一致",
        "text_change": "提示词要求的变化发生"}
TOT = [("total", "总分"), ("quality", "质量分"), ("adherence", "遵循分")]
KIND = [("judge", "是/否判断"), ("event", "事件（给出首次出现的帧）"), ("order", "顺序（由事件帧推出）"),
        ("count", "计数"), ("camera", "镜头运动（工具测量）")]
CAM = [("static", "固定"), ("pan", "左右摇"), ("tilt", "上下摇"), ("zoom", "推拉")]


def P(x, nd=1):
    return "--" if x is None else f"{100 * x:.{nd}f}"


def CI(c, nd=1):
    return "--" if not c else f"[{100 * c[0]:.{nd}f}, {100 * c[1]:.{nd}f}]"


def sgn(x, nd=1):
    if abs(100 * x) < 0.5 * 10 ** -nd:
        return f"{0:.{nd}f}"
    return f"{100 * x:+.{nd}f}".replace("-", "$-$")


def CIs(c, nd=1):
    return f"[{sgn(c[0], nd)}, {sgn(c[1], nd)}]"


def write(name, body):
    open(os.path.join(OUT, name), "w").write(body)


def entries(suite):
    return {e["id"]: e for e in json.load(open(os.path.join(REPO, "batch", "datasets", f"core_{suite}_v2.json"),
                                               encoding="utf-8"))}


def tex(s):
    return s.replace("%", r"\%").replace("&", r"\&").replace("_", r"\_").replace("#", r"\#")


# ---------------------------------------------------------------- composition
def composition():
    cnt = {s: {d: {"generic": 0, "prompt": 0, "tool": 0} for d in UNION} for s in SUITES}
    for s in SUITES:
        for p in D["suites"][s]["prompts"]:
            for it in p["items"]:
                cnt[s][it["dim"]][it["source"]] += 1
    rows = []
    for d in UNION:
        cells = []
        for s in SUITES:
            c = cnt[s][d]
            n = sum(c.values())
            cells += [str(c["generic"]) if n else "--", str(c["prompt"]) if n else "--", str(c["tool"]) if n else "--"]
        rows.append(f"{DIM_ZH[d]} & {WHAT[d]} & " + " & ".join(cells) + r" \\")
    tot = []
    for s in SUITES:
        for src in ("generic", "prompt", "tool"):
            tot.append(str(sum(cnt[s][d][src] for d in UNION)))
    body = r"""\begin{table}[!htbp]
\centering\small
\caption{\textbf{检查项构成。}每道题的检查表由通用项（每道题都有）、专项（按提示词写）和工具测量项（镜头运动）组成，每一项只属于一个维度。两套题库各 20 道题，T2V 共 %d 项，I2V 共 %d 项。数字为检查项条数，只表示规模，不分高低。}
\label{tab:composition}
\begin{tabular}{@{}l p{5.4cm} ccc ccc@{}}
\toprule
& & \multicolumn{3}{c}{T2V} & \multicolumn{3}{c}{I2V} \\
\cmidrule(lr){3-5}\cmidrule(l){6-8}
维度 & 检查内容 & 通用 & 专项 & 工具 & 通用 & 专项 & 工具 \\
\midrule
%s
\midrule
合计 & & %s \\
\bottomrule
\end{tabular}
\end{table}
""" % (A["suites"]["t2v"]["n_items"], A["suites"]["i2v"]["n_items"], "\n".join(rows), " & ".join(tot))
    write("composition.tex", body)


# ---------------------------------------------------------------- settings
def settings():
    body = r"""\begin{table}[!htbp]
\centering\small
\caption{\textbf{调用设置。}生成与评分的全部参数；接口中没有开关的默认行为（音频、智能分镜）单独列出。}
\label{tab:settings}
\begin{tabular}{@{}l l p{8.6cm}@{}}
\toprule
环节 & 项目 & 设置 \\
\midrule
\multirow{6}{*}{视频生成} & 模型 & Kling 4.0（API 模型名 \texttt{kling-4.0}），官方接口 \\
& 分辨率与时长 & 720p，10 s（\texttt{settings.resolution}、\texttt{settings.duration} 显式给出），24 fps，241 帧 \\
& 画幅 & T2V 为 16:9；I2V 接口无画幅参数，输出随输入图（16:9） \\
& 音频、智能分镜 & 接口默认开启，没有开关~\cite{klingguide} \\
& 每题视频数 & 3：2 个用 v2 提示词，1 个用 v1 提示词（第~\ref{sec:sampling} 节） \\
& 单价 & 720p 每秒 1.0 元，即每个视频 10 元~\cite{klingprice} \\
\midrule
\multirow{6}{*}{judge} & 模型 & \ds{}（官方版本名 DeepSeek-V4.1-Flash-1017，API 模型名 \texttt{deepseek-flash}）~\cite{deepseekapi} \\
& 推理与采样 & 推理强度 low，温度 0，最多输出 8000 token，每项 1 次判断 \\
& 输入帧 & 从首帧到末帧均匀取 16 帧，长边缩放到 768 像素，JPEG 质量 85；I2V 另附输入图 \\
& 调用方式 & 每个视频每个维度调用一次，只给本维度的检查项；画面质量、时序一致性与运动质量另附 v1 提示词；同一视频的各次调用前缀相同，可命中缓存 \\
& 输出格式 & JSON：每项 yes/no 与依据帧，事件项给首次出现的帧，计数项给数目 \\
& 计价 & 官方美元标价的闲时价（全部调用都在闲时段内）~\cite{deepseekapi} \\
\midrule
镜头测量 & 工具 & VBench-I2V 的 CoTracker 镜头分类~\cite{vbenchpp,cotracker} + RANSAC 全局运动拟合~\cite{ransac}；要求固定时以全局拟合为准 \\
\bottomrule
\end{tabular}
\end{table}
"""
    write("settings.tex", body)


# ---------------------------------------------------------------- main results
def main_table():
    lines = []
    for s in SUITES:
        m = A["suites"][s]["main"]
        pb = A["suites"][s]["pass_by"]
        n = len(TOT) + len(DIMS[s])
        first = True
        for k, name in TOT:
            v = m["totals"][k]
            lab = (r"\multirow{%d}{*}{%s}" % (n, SN[s])) if first else ""
            first = False
            lines.append(f"{lab} & \\textbf{{{name}}} & \\textbf{{{P(v['score'])}}} {CI(v['ci'])} & 20 & 60 & -- & -- \\\\")
        lines.append(r"\cmidrule(l){2-7}")
        for d in DIMS[s]:
            v = m["dims"][d]
            g = pb.get(f"dim_source:{d}|generic")
            sp = [pb.get(f"dim_source:{d}|prompt"), pb.get(f"dim_source:{d}|tool")]
            sp = [x for x in sp if x]
            spec = sum(x["pass"] * x["n"] for x in sp) / sum(x["n"] for x in sp) if sp else None
            lines.append(f" & {DIM_ZH[d]} & {P(v['score'])} {CI(v['ci'])} & {v['prompts']} & {v['videos']} & "
                         f"{P(g['pass']) if g else '--'} & {P(spec)} \\\\")
        if s == "t2v":
            lines.append(r"\midrule")
    body = r"""\begin{table}[!htbp]
\centering\small
\caption{\textbf{Kling 4.0 在核心题库上的得分。}得分为百分制（通过的检查项占比 $\times$ 100），方括号内为按提示词聚类 bootstrap 的 95\%% 区间（B = 2000）。质量分为前五个维度的平均，遵循分为后五个维度的平均，总分为十个维度的平均。通过率按检查项汇总：通用项为每道题都有的项，专项含工具测量的镜头项。题数与视频数只表示规模。T2V 与 I2V 的题目和维度不同，本文不直接比较两套的总分。$\uparrow$ 表示越高越好。}
\label{tab:main}
\begin{tabular}{@{}ll l cc cc@{}}
\toprule
题库 & 指标 & 得分 $\uparrow$ [95\%% 区间] & 题数 & 视频数 & 通用项通过率 $\uparrow$ & 专项通过率 $\uparrow$ \\
\midrule
%s
\bottomrule
\end{tabular}
\end{table}
""" % "\n".join(lines)
    write("main.tex", body)


# ---------------------------------------------------------------- prompt version
def version_table():
    lines = []
    for s in SUITES:
        vv = A["suites"][s]["version"]
        n = len(TOT) + len(DIMS[s])
        first = True
        rows = [(name, vv["v1"]["totals"][k]["score"], vv["v2"]["totals"][k]["score"], vv["paired"]["totals"][k], vv["sign_total"] if k == "total" else None, True)
                for k, name in TOT]
        rows += [(DIM_ZH[d], vv["v1"]["dims"][d]["score"], vv["v2"]["dims"][d]["score"], vv["paired"]["dims"][d], vv["sign_dims"][d], False)
                 for d in DIMS[s]]
        for i, (name, a, b, pr, sg, bold) in enumerate(rows):
            lab = (r"\multirow{%d}{*}{%s}" % (n, SN[s])) if first else ""
            first = False
            star = "$^{*}$" if pr["ci"] and (pr["ci"][0] > 0 or pr["ci"][1] < 0) else ""
            st = f"{sg['better']}/{sg['worse']}/{sg['ties']} & {sg['p']:.2f}" if sg else "-- & --"
            nm = f"\\textbf{{{name}}}" if bold else name
            lines.append(f"{lab} & {nm} & {P(a)} & {P(b)} & {sgn(pr['diff'])}{star} {CIs(pr['ci'])} & {st} \\\\")
            if i == len(TOT) - 1:
                lines.append(r"\cmidrule(l){2-7}")
        if s == "t2v":
            lines.append(r"\midrule")
    body = r"""\begin{table}[!htbp]
\centering\small
\caption{\textbf{两版提示词的配对比较。}v1 为每道题第 3 个视频（提示词不含 “One continuous shot, no cuts.”），v2 为前 2 个视频的平均。差值为 v2 $-$ v1（百分点），方括号内为按提示词配对的 bootstrap 95\%% 区间，$^{*}$ 表示区间不含 0。符号检验按题比较，列出 v2 更好/更差/持平（相差不到 0.05 分）的题数与精确双侧 $p$ 值；总分行按每道题的总分比较。$\uparrow$ 表示越高越好，差值为正表示 v2 更好。}
\label{tab:version}
\begin{tabular}{@{}ll cc l cc@{}}
\toprule
题库 & 指标 & v1 $\uparrow$ & v2 $\uparrow$ & 差值 $\uparrow$ [95\%% 区间] & 好/差/平 & $p$ \\
\midrule
%s
\bottomrule
\end{tabular}
\end{table}
""" % "\n".join(lines)
    write("version.tex", body)


# ---------------------------------------------------------------- item kinds and camera
def kind_table():
    lines = []
    for k, name in KIND:
        cells = []
        for s in SUITES:
            x = A["suites"][s]["pass_by"].get(f"kind:{k}")
            cells += [str(x["n"]) if x else "--", P(x["pass"]) if x else "--"]
        lines.append(f"{name} & " + " & ".join(cells) + r" \\")
    lines.append(r"\midrule")
    for f, name in CAM:
        cells = []
        for s in SUITES:
            x = A["suites"][s]["camera"]["pass_by_family"].get(f)
            cells += [str(x["n"]) if x else "--", P(x["pass"]) if x else "--"]
        lines.append(f"镜头要求：{name} & " + " & ".join(cells) + r" \\")
    body = r"""\begin{table}[!htbp]
\centering\small
\caption{\textbf{按检查项类型与镜头要求的通过率。}判定数 = 检查项 $\times$ 视频，只表示规模；通过率 $\uparrow$ 为通过的判定占比（\%%）。下半部分是镜头项按要求的运动类型分组的结果，每组的判定数等于该类题目的视频数。}
\label{tab:kind}
\begin{tabular}{@{}l cc cc@{}}
\toprule
& \multicolumn{2}{c}{T2V} & \multicolumn{2}{c}{I2V} \\
\cmidrule(lr){2-3}\cmidrule(l){4-5}
检查项类型 & 判定数 & 通过率 $\uparrow$ & 判定数 & 通过率 $\uparrow$ \\
\midrule
%s
\bottomrule
\end{tabular}
\end{table}
""" % "\n".join(lines)
    write("kind.tex", body)


# ---------------------------------------------------------------- cost
def cost_table():
    lines = []
    for s in SUITES + ["all"]:
        if s == "all":
            t = A["total"]
            secs = [v["kling"]["sec"] for x in D["suites"].values() for v in x["videos"]]
            import numpy as np
            med, q1, q3 = np.median(secs), np.quantile(secs, 0.25), np.quantile(secs, 0.75)
            jsec = [c[1] for x in D["suites"].values() for v in x["videos"] for c in v["calls"]]
            jmed = float(np.median(jsec))
            row = ["合计", str(t["videos"]), f"{med:.0f} [{q1:.0f}, {q3:.0f}]", f"{t['kling_cny']:,.0f}",
                   f"{t['judge_calls']:,}", f"{t['judge_prompt_tokens'] / 1e3:,.0f}",
                   f"{100 * t['judge_cache_hit'] / t['judge_prompt_tokens']:.1f}",
                   f"{t['judge_completion'] / 1e3:,.0f} ({t['judge_reasoning'] / 1e3:,.0f})", f"{jmed:.1f}",
                   f"{t['judge_cost']:.3f}"]
            lines.append(r"\midrule")
        else:
            k, j = A["suites"][s]["kling"], A["suites"][s]["judge"]
            row = [SN[s], str(k["videos"]), f"{k['sec']['median']:.0f} [{k['sec']['q1']:.0f}, {k['sec']['q3']:.0f}]",
                   f"{k['units'] * 1.0:,.0f}", f"{j['calls']:,}", f"{j['prompt_tokens'] / 1e3:,.0f}",
                   f"{100 * j['cache_hit'] / j['prompt_tokens']:.1f}",
                   f"{j['completion'] / 1e3:,.0f} ({j['reasoning'] / 1e3:,.0f})", f"{j['sec']['median']:.1f}",
                   f"{j['cost']:.3f}"]
        lines.append(" & ".join(row) + r" \\")
    body = r"""\begin{table}[!htbp]
\centering\small
\caption{\textbf{生成与评分的用量和费用。}生成时间取 Kling 任务记录中从创建到完成的时间（含平台排队），给出中位数与四分位区间。Kling 费用按官方单价（720p 每秒 1.0 积分，即 1.0 元）计；judge 费用按 DeepSeek 官方美元标价的闲时价计，按人民币标价折合 %.2f 元。输出 token 括号内为其中的推理 token。视频数、调用数与 token 数只表示规模；$\uparrow$ 表示越高越好，$\downarrow$ 表示越低越好。}
\label{tab:cost}
\setlength{\tabcolsep}{4pt}
\begin{tabular}{@{}l c c c c c c c c c@{}}
\toprule
& & \multicolumn{2}{c}{Kling 4.0 生成} & \multicolumn{6}{c}{judge 评分} \\
\cmidrule(lr){3-4}\cmidrule(l){5-10}
题库 & 视频 & \makecell{时间 $\downarrow$\\（s）} & \makecell{费用 $\downarrow$\\（元）} & 调用 & \makecell{输入\\（千 token）} & \makecell{缓存命中 $\uparrow$\\（\%%）} & \makecell{输出\\（千 token）} & \makecell{单次时间 $\downarrow$\\（s）} & \makecell{费用 $\downarrow$\\（USD）} \\
\midrule
%s
\bottomrule
\end{tabular}
\end{table}
""" % (A["total"]["judge_list_CNY"], "\n".join(lines))
    write("cost.tex", body)


# ---------------------------------------------------------------- appendix: items failed by all three videos
def allfail_table():
    kind_zh = {"judge": "是/否", "event": "事件", "order": "顺序", "count": "计数", "camera": "镜头"}
    lines = []
    for s in SUITES:
        E = entries(s)
        meta = {i["id"]: (e["id"], i) for e in E.values() for i in e["items"]}
        ids = A["suites"][s]["all_fail_items"]
        lines.append(r"\multicolumn{4}{@{}l}{\textbf{%s（%d 项）}} \\" % (SN[s], len(ids)))
        for iid in ids:
            p, it = meta[iid]
            lines.append(f"{p} & {DIM_ZH[it['dim']]} & {kind_zh[it['kind']]} & {tex(it['zh'])} \\\\")
        if s == "t2v":
            lines.append(r"\midrule")
    body = r"""\begin{longtable}{@{}l l l p{9.6cm}@{}}
\caption{\textbf{3 个视频都没有通过的检查项。}按题号排列；类型见表~\ref{tab:kind}。}\label{tab:allfail}\\
\toprule
题 & 维度 & 类型 & 检查项 \\
\midrule
\endfirsthead
\toprule
题 & 维度 & 类型 & 检查项 \\
\midrule
\endhead
%s
\bottomrule
\end{longtable}
""" % "\n".join(lines)
    write("allfail.tex", body)


# ---------------------------------------------------------------- appendix: prompts with per-video totals
def prompts_table():
    cam_zh = {"static": "固定", "pan_left": "左摇", "pan_right": "右摇", "tilt_up": "上摇", "tilt_down": "下摇",
              "zoom_in": "推近", "zoom_out": "拉远"}
    mot_zh = {"low": "低", "medium": "中", "high": "高"}
    for s in SUITES:
        E = entries(s)
        per = A["suites"][s]["spread"]["per_prompt"]
        vids = {v["v"]: v for v in D["suites"][s]["videos"]}
        lines = []
        for pid in sorted(E):
            e = E[pid]
            import numpy as np
            three = " / ".join(P(per[pid][i], 0) for i in range(3))
            lines.append(f"{pid} & {tex(e['prompt_zh'])} & {cam_zh[e['camera']]} & {mot_zh[e['motion_level']]} & "
                         f"{three} & {P(float(np.mean(per[pid])))} \\\\")
        body = r"""\begin{longtable}{@{}l p{8.0cm} c c c c@{}}
\caption{\textbf{%s 题目与逐题得分。}提示词为 v2 的中文版（生成用英文版；v1 没有最后一句“一镜到底，不切换镜头”）。镜头为要求的运动，运动为要求的运动幅度；三个总分依次为样本 0、1（v2）与样本 2（v1），平均 $\uparrow$ 为三者的平均。}\label{tab:prompts_%s}\\
\toprule
题 & 提示词 & 镜头 & 运动 & 三个视频总分 $\uparrow$ & 平均 $\uparrow$ \\
\midrule
\endfirsthead
\toprule
题 & 提示词 & 镜头 & 运动 & 三个视频总分 $\uparrow$ & 平均 $\uparrow$ \\
\midrule
\endhead
%s
\bottomrule
\end{longtable}
""" % ("T2V" if s == "t2v" else "I2V", s, "\n".join(lines))
        write(f"prompts_{s}.tex", body)


# ---------------------------------------------------------------- numbers used in the prose
def numbers():
    m = {}

    def put(k, v):
        m[k] = v

    for s in SUITES:
        S = s.upper().replace("2", "")  # TV / IV
        a = A["suites"][s]
        for k, _ in TOT:
            put(f"{S}{k}", P(a["main"]["totals"][k]["score"]))
            put(f"{S}{k}CI", CI(a["main"]["totals"][k]["ci"]).replace("[", "").replace("]", "").replace(", ", " 至 "))
        for d in DIMS[s]:
            nm = d.replace("_", "")
            put(f"{S}{nm}", P(a["main"]["dims"][d]["score"]))
            put(f"{S}{nm}CI", CI(a["main"]["dims"][d]["ci"]).replace("[", "").replace("]", "").replace(", ", " 至 "))
        vv = a["version"]
        for k, _ in TOT:
            put(f"{S}vone{k}", P(vv["v1"]["totals"][k]["score"]))
            put(f"{S}vtwo{k}", P(vv["v2"]["totals"][k]["score"]))
            pr = vv["paired"]["totals"][k]
            put(f"{S}diff{k}", sgn(pr["diff"]))
            put(f"{S}diff{k}CI", f"{sgn(pr['ci'][0])} 至 {sgn(pr['ci'][1])}")
        for d in DIMS[s]:
            pr = vv["paired"]["dims"][d]
            nm = d.replace("_", "")
            put(f"{S}diff{nm}", sgn(pr["diff"]))
            put(f"{S}diff{nm}CI", f"{sgn(pr['ci'][0])} 至 {sgn(pr['ci'][1])}")
        st = vv["sign_total"]
        put(f"{S}signbetter", str(st["better"]))
        put(f"{S}signworse", str(st["worse"]))
        put(f"{S}signties", str(st["ties"]))
        put(f"{S}signp", f"{st['p']:.2f}")
        c = a["cuts"]
        put(f"{S}cutvone", str(len(c["v1"]["judge_fail"])))
        put(f"{S}cutvtwo", str(len(c["v2"]["judge_fail"])))
        put(f"{S}detvone", str(len(c["v1"]["detector"])))
        put(f"{S}detvtwo", str(len(c["v2"]["detector"])))
        put(f"{S}nvone", str(c["v1"]["videos"]))
        put(f"{S}visvone", str(len(c["v1"]["visual"])))
        put(f"{S}visvtwo", str(len(c["v2"]["visual"])))
        ex = a["version_ci_excluding_zero"]
        put(f"{S}ciexcl", str(ex[0]))
        put(f"{S}cin", str(ex[1]))
        sr = a["sharp_reasons"]
        put(f"{S}sharpfail", str(sr["failed"]))
        put(f"{S}sharpblur", str(sr["motion_blur"]))
        put(f"{S}sharpcomp", str(sr["compression"]))
        put(f"{S}nvtwo", str(c["v2"]["videos"]))
        sp = a["spread"]
        put(f"{S}icc", f"{sp['icc1']:.2f}")
        put(f"{S}sdmed", P(sp["sd_median"]))
        put(f"{S}rangemed", P(sp["range_median"]))
        put(f"{S}rangemax", P(sp["range_max"]))
        put(f"{S}rangemaxp", sp["range_max_prompt"])
        put(f"{S}unanimous", P(sp["item_unanimous"]))
        put(f"{S}nitems", str(a["n_items"]))
        put(f"{S}allfail", str(len(a["all_fail_items"])))
        pb = a["pass_by"]
        for k in ("judge", "event", "order", "camera", "count"):
            if f"kind:{k}" in pb:
                put(f"{S}kind{k}", P(pb[f"kind:{k}"]["pass"]))
        for k in ("generic", "prompt", "tool"):
            put(f"{S}src{k}", P(pb[f"source:{k}"]["pass"]))
        for f, _ in CAM:
            put(f"{S}cam{f}", P(a["camera"]["pass_by_family"][f]["pass"]))
        for g, v in a["groups"].items():
            put(f"{S}grp" + g.split(":")[1].replace("-", ""), P(v["mean"]))
        put(f"{S}iccvtwo", f"{sp['icc1_v2']:.2f}")
        put(f"{S}agreevtwo", P(sp["item_agree_v2"]))
        put(f"{S}absdiffvtwo", P(sp["absdiff_v2_median"]))
        co = a["composition"]
        for f, n in co["camera"].items():
            put(f"{S}ncam{f}", str(n))
        for l, n in co["motion"].items():
            put(f"{S}nmot{l}", str(n))
        for key in ("styled", "ordered", "image_types", "count_items", "event_items"):
            put(f"{S}n{key}", str(co[key]))
        for g, v in a["generic_items"].items():
            put(f"{S}gen{g}", P(v["pass"]))
        for d, lv in a["by_motion_level"].items():
            for l, v in lv.items():
                put(f"{S}{d}lvl{l}", P(v["mean"]))
        k = a["kling"]
        put(f"{S}genmed", f"{k['sec']['median']:.0f}")
        put(f"{S}genqone", f"{k['sec']['q1']:.0f}")
        put(f"{S}genqthree", f"{k['sec']['q3']:.0f}")
        put(f"{S}genmax", f"{k['sec']['max']:.0f}")
        put(f"{S}mbmed", f"{k['mb']['median']:.1f}")
        j = a["judge"]
        put(f"{S}calls", f"{j['calls']:,}")
        put(f"{S}callsmean", f"{j['calls_per_video']['mean']:.2f}")
        put(f"{S}jcost", f"{j['cost']:.3f}")
        put(f"{S}jcostvideo", f"{j['cost_per_video']['mean']:.4f}")
        put(f"{S}jsec", f"{j['sec']['median']:.1f}")
        put(f"{S}hit", P(j["cache_hit"] / j["prompt_tokens"]))
        corr = a["correlations"]
        best = max(((abs(r), *k.split("|"), r) for k, r in corr.items() if r is not None), default=None)
        if best:
            put(f"{S}corrmax", f"{best[3]:+.2f}".replace("-", "$-$"))
            put(f"{S}corrmaxa", DIM_ZH[best[1]])
            put(f"{S}corrmaxb", DIM_ZH[best[2]])
    t = A["total"]
    put("videos", str(t["videos"]))
    put("klingcny", f"{t['kling_cny']:,.0f}")
    put("calls", f"{t['judge_calls']:,}")
    put("jcost", f"{t['judge_cost']:.2f}")
    put("jcostcny", f"{t['judge_list_CNY']:.2f}")
    put("jinput", f"{t['judge_prompt_tokens'] / 1e6:.2f}")
    put("jhit", P(t["judge_cache_hit"] / t["judge_prompt_tokens"]))
    put("joutput", f"{t['judge_completion'] / 1e6:.2f}")
    put("jreason", f"{t['judge_reasoning'] / 1e6:.2f}")
    put("jcostvideo", f"{t['judge_cost'] / t['videos']:.4f}")
    put("nitems", str(sum(A["suites"][s]["n_items"] for s in SUITES)))
    v0 = D["suites"]["t2v"]["videos"][0]
    put("framegap", f"{(v0['frames'] - 1) / (16 - 1) / v0['fps']:.2f}")
    put("ciexcl", str(sum(A["suites"][s]["version_ci_excluding_zero"][0] for s in SUITES)))
    put("cin", str(sum(A["suites"][s]["version_ci_excluding_zero"][1] for s in SUITES)))
    put("jshare", f"{100 * t['judge_list_CNY'] / t['kling_cny']:.1f}")
    put("klingvideo", f"{t['kling_cny'] / t['videos']:.0f}")
    out = ["% generated by make_tables.py from analysis.json; do not edit"]
    seen = set()
    for k, v in m.items():
        name = "N" + "".join(ch for ch in k if ch.isalpha())
        assert name not in seen, k
        seen.add(name)
        out.append("\\newcommand{\\%s}{%s}" % (name, v))
    write("numbers.tex", "\n".join(out) + "\n")
    return m


if __name__ == "__main__":
    composition()
    settings()
    main_table()
    version_table()
    kind_table()
    cost_table()
    allfail_table()
    prompts_table()
    numbers()
    print(OUT)
