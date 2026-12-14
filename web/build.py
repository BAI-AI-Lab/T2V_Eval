"""Build the public results site of the video-generation evaluations (GitHub Pages, BAI-AI-Lab/video-eval):

    python web/build.py <out dir> [--theme apple|bai] [--shared ../] [--alt <path>]

--theme bai renders the same pages in the BAI Capital AI Lab portal style (navy-to-crimson gradient, red accents);
--shared ../ makes the pages use the videos, images, data/results.json and the report PDFs of the parent folder (the
site root) instead of their own, so a second theme can live in a subfolder without copying the media; --alt links the
other theme's index from the footer.

Every number comes from the report directory of each model (analysis.json, paper_data.json and tables/numbers.tex,
the files its main.pdf is built from); prompt and checklist text comes from batch/datasets/core_{t2v,i2v}_v{1,2}.json.
The videos are not in this repository: <out>/v/<model>/<suite>/<prompt>-<sample>.{mp4,jpg} (480p web copies and
posters) and <out>/img/<prompt>.jpg (the I2V input images) are made on the evaluation machine with web/site_media.sh
and copied into the site repository; this script checks that every one is there and leaves those folders alone.
Output is plain HTML with relative links, inline SVG and no external resources (CDNs are unreliable from China).

Add a model: run its report (same pipeline as reports/2026-12-02_kling-4.0_core_technical_report), add an entry to
MODELS, put its web videos under <out>/v/<id>/, and rebuild.
"""
import collections
import html
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "batch"))
import judge_report  # noqa: E402  (the scoring the evaluation tool itself uses)

import argparse  # noqa: E402

_ap = argparse.ArgumentParser(description="build the video-generation results site")
_ap.add_argument("out")
_ap.add_argument("--theme", choices=["apple", "bai"], default="apple")
_ap.add_argument("--shared", default="", help="relative path from <out> to the folder holding v/, img/, data/, PDFs")
_ap.add_argument("--alt", default="", help="relative path from <out> to the other theme's index.html")
ARGS = _ap.parse_args()
OUT = os.path.abspath(ARGS.out)
THEME, SHARED, ALT = ARGS.theme, ARGS.shared, ARGS.alt
assert SHARED in ("", "../"), "pages link media as <up><shared>v/...; only the site root or its parent is supported"
DATE = "2026-12-14"  # data as of (Kling 4.0 scored 2026-12-02; MAGI-2 videos to 2026-12-08; pairwise blind review 2026-12-13, 6 human raters; happywan-prime round 1 2026-12-14)
REPO_URL = "https://github.com/BAI-AI-Lab/T2V_Eval"

# One entry per evaluated model, in the order of evaluation.
MODELS = [{
    "id": "kling-4.0",
    "name": "Kling 4.0",
    "vendor": "快手可灵 AI",
    "api": "kling-4.0",
    "cls": "m1",
    "report": "reports/2026-12-02_kling-4.0_core_technical_report",
    "date": "2026-12-02",
    "settings": "720p，10 秒，24 fps；T2V 画幅 16:9，I2V 输出随输入图",
    "generated": "2026-11-30 至 12-01",
    "price": "720p 每秒 1.0 元，即每个视频 10 元（每个视频计 10 个计费单位）",
    "cny_per_unit": 1.0,
    "sampling": "样本 0、1 用 v2 提示词（末尾有 “One continuous shot, no cuts.”），样本 2 用 v1 提示词",
}]
for m in MODELS:
    m["dir"] = os.path.join(REPO, m["report"])
    m["A"] = json.load(open(os.path.join(m["dir"], "analysis.json")))
    m["D"] = json.load(open(os.path.join(m["dir"], "paper_data.json")))
    m["N"] = {k: v.replace("$-$", "−").replace(" 至 ", ", ") for k, v in re.findall(
        r"\\newcommand\{\\N(\w+)\}\{(.*)\}", open(os.path.join(m["dir"], "tables", "numbers.tex")).read())}
    m["pdf"] = f"report-{m['id']}-{m['date']}.pdf"
# Several models need comparison views on v2-only scores (Kling's sample 2 used the v1 prompt): add them together
# with the second model (web/README.md). Until then the pages are written for one model.
assert len(MODELS) == 1, "add v2-only comparison views before a second model"
K = MODELS[0]  # Kling 4.0: the model-specific findings below are about it
KN = K["N"]

# Pairwise blind comparison of MAGI-2 vs Kling 4.0 by three evaluators (human, Claude Opus 5.5, GPT-6.3 Astra), and the
# earlier 16-prompt checklist comparison; pairwise.html shows the first, both PDFs are listed under 报告 on the overview.
PW = {"dir": os.path.join(REPO, "reports/2026-12-13_magi-2_vs_kling-4.0_three_judges"), "date": "2026-12-13",
      "pdf": "report-magi-2-vs-kling-4.0-pairwise-2026-12-13.pdf"}
PW["A"] = json.load(open(os.path.join(PW["dir"], "analysis.json")))
PW["D"] = json.load(open(os.path.join(PW["dir"], "paper_data.json")))["pairs"]
PW["N"] = dict(re.findall(r"\\newcommand\{\\N(\w+)\}\{(.*)\}", open(os.path.join(PW["dir"], "tables", "numbers.tex")).read()))
EXTRA_PDFS = [  # (source report dir, site file name, title, date, one-line summary)
    ("reports/2026-12-13_magi-2_vs_kling-4.0_three_judges", PW["pdf"], "MAGI-2 与 Kling 4.0 的成对盲评：人工、Claude Opus 5.5 与 GPT-6.3 Astra",
     "2026-12-13", "同一批 80 对视频（Astra 另含样本 2，共 120 对）上三种评审的结论与一致性"),
    ("reports/2026-12-04_magi-2_vs_kling-4.0", "report-magi-2-vs-kling-4.0-checklist-2026-12-04.pdf", "MAGI-2 与 Kling 4.0 在 16 道核心题上的检查表对比",
     "2026-12-04", "DeepSeek 与 Claude 两个 judge 的检查表通过率；检查表得分不等于整体质量"),
]

# Models whose videos are on the site but not scored yet (no report directory): the prompt pages show their videos
# under the scored model's, the overview, the prompt list (pill; a filter while only some prompts have its videos), the
# method page's settings
# table and data/results.json list them; scores, checklists and the results page do not. Their videos are whatever
# files <prompt>-<sample>.mp4 are in <shared root>/v/<id>/<suite>/ (made with site_media.sh like the scored ones).
VIDEO_ONLY = [{
    "id": "magi-2",
    "name": "MAGI-2",
    "vendor": "Sand AI",
    "api": "magi-2",
    "cls": "m2",
    "settings": "1080p，10 秒，25 fps，画幅 16:9（T2V 与 I2V 都在请求中给出）；接口默认同时生成音频",
    "generated": "2026-12-03 至 12-08",
    "sampling": "每题 3 个视频（样本 0、1、2），都用 v2 提示词",
    "prompt_version": "v2",
    "short": "1080p · 10 秒",
}, {
    "id": "happywan-prime",
    "name": "HappyWan",
    "vendor": "千问 MaaS",
    "api": "happywan-prime",
    "cls": "m3",
    "settings": "720p，10 秒，24 fps，画幅 16:9（T2V 与 I2V 都在请求中给出）；开启音频",
    "generated": "2026-12-14",
    "sampling": None,  # filled in from the videos present: 每题 N 个视频（样本 …）
    "prompt_version": "v2",
    "short": "720p · 10 秒",
}]
# VIDEO_ONLY[0] (MAGI-2) is the model compared with Kling 4.0 in the blind review; later entries are new models whose
# videos are only shown (prompt pages "其他模型（尚未评分）", method settings table, results.json), not compared.
NEW = VIDEO_ONLY[1:]

SUITES = ["t2v", "i2v"]
SN = {"t2v": "T2V", "i2v": "I2V"}
SL = {"t2v": "文生视频（T2V）", "i2v": "图生视频（I2V）"}
NP = {"t2v": "TV", "i2v": "IV"}  # prefix of the numbers.tex macros
DIM_ZH = {"visual": "画面质量", "temporal": "时序一致性", "motion": "运动质量", "physics": "物理合理性",
          "structure": "结构保真", "action": "动作与事件", "camera_style": "镜头与风格", "content": "内容完整",
          "attribute": "属性绑定", "spatial": "空间关系", "subject_fidelity": "首帧主体保真",
          "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化"}
DIMS = {"t2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "content",
                "attribute", "spatial"],
        "i2v": ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style", "subject_fidelity",
                "background_fidelity", "text_change"]}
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
QUALITY = judge_report.QUALITY
TOT = [("total", "总分"), ("quality", "质量分"), ("adherence", "遵循分")]
KIND = [("judge", "是/否判断"), ("event", "事件（给出首次出现的帧）"), ("order", "顺序（由事件帧推出）"),
        ("count", "计数"), ("camera", "镜头运动（工具测量）")]
KIND_SHORT = {"judge": "判断", "event": "事件", "order": "顺序", "count": "计数", "camera": "镜头"}
SRC = {"generic": "通用", "prompt": "专项", "tool": "工具"}
CAMF = [("static", "固定"), ("pan", "左右摇"), ("tilt", "上下摇"), ("zoom", "推拉")]
CAM_ZH = {"static": "镜头固定", "pan_left": "镜头左摇", "pan_right": "镜头右摇", "tilt_up": "镜头上摇",
          "tilt_down": "镜头下摇", "zoom_in": "镜头推近", "zoom_out": "镜头拉远"}
MOT = [("low", "低"), ("medium", "中"), ("high", "高")]
MOT_ZH = dict(MOT)
STYLE_ZH = {"watercolor": "水彩", "claymation": "黏土动画", "anime": "日本动画", "oil painting": "油画",
            "oil_painting": "油画", "3d cartoon": "三维卡通", "3d_cartoon": "三维卡通"}
IMG_ZH = {"abstract": "抽象", "animal": "动物", "architecture": "建筑", "food": "食物", "indoor": "室内",
          "multiple-human": "多人", "other": "其他", "plant": "植物", "scenery": "风景", "single-human": "单人",
          "transportation": "交通工具"}
UP = " ↑"
LEGEND = "↑ 越高越好"
NO_CUTS = " One continuous shot, no cuts."


def esc(s):
    return html.escape(str(s), quote=True)


def p1(x, nd=1):
    return "—" if x is None else f"{100 * x:.{nd}f}"


def ci1(c, nd=1):
    return "—" if not c else f"[{100 * c[0]:.{nd}f}, {100 * c[1]:.{nd}f}]".replace("-", "−")


def sg(x, nd=1):
    v = 100 * x
    return f"{0:.{nd}f}" if abs(v) < 0.5 * 10 ** -nd else f"{v:+.{nd}f}".replace("-", "−")


def excl0(c):
    return bool(c) and (c[0] > 0 or c[1] < 0)


def dot(m):
    return f'<span class="dot {m["cls"]}"></span>'


# ---------------------------------------------------------------- prompts, checklists and videos
def load_entries(suite, ver):
    return {e["id"]: e for e in json.load(open(os.path.join(REPO, "batch", "datasets", f"core_{suite}_{ver}.json"),
                                               encoding="utf-8"))}


E2 = {s: load_entries(s, "v2") for s in SUITES}
E1 = {s: load_entries(s, "v1") for s in SUITES}
ORDER = [(s, pid) for s in SUITES for pid in sorted(E2[s])]
for s in SUITES:
    assert set(E1[s]) == set(E2[s]) and len(E2[s]) == 20, s
    for pid, e in E2[s].items():
        assert e["prompt_en"] == E1[s][pid]["prompt_en"] + NO_CUTS, pid  # v2 = v1 + the one sentence
        assert [i["id"] for i in e["items"]] == [i["id"] for i in E1[s][pid]["items"]], pid  # same checklist


def vscores(entry, v):
    return judge_report.video_dim_scores(entry, {"items": {k: {"pass": None if x is None else bool(x)}
                                                           for k, x in v["items"].items()}})


def videos_of(m, suite, pid):
    return sorted((v for v in m["D"]["suites"][suite]["videos"] if v["p"] == pid), key=lambda v: v["s"])


VID = {}  # (model id, suite, prompt) -> [{v, s, ver, items, dims, total, file}]
for m in MODELS:
    for s in SUITES:
        for pid in E2[s]:
            rows = []
            for v in videos_of(m, s, pid):
                d = vscores(E2[s][pid], v)
                rows.append({"v": v["v"], "s": v["s"], "ver": v["ver"], "items": v["items"], "dims": d,
                             "total": sum(d.values()) / len(d), "sec": (v.get("kling") or {}).get("sec")})
            VID[m["id"], s, pid] = rows
            sp = m["A"]["suites"][s]["spread"]["per_prompt"][pid]
            assert len(rows) == len(sp) == 3, (m["id"], pid)  # the pages assume 3 videos per prompt
            assert all(abs(a["total"] - b) < 1e-9 for a, b in zip(rows, sp)), (m["id"], pid)  # same as analysis.json


MACRO = {"camera_style": "camerastyle", "subject_fidelity": "subjectfidelity",
         "background_fidelity": "backgroundfidelity", "text_change": "textchange"}
for m in MODELS:  # the two number sources (numbers.tex for prose, analysis.json for tables) agree
    for s in SUITES:
        mn = m["A"]["suites"][s]["main"]
        for k, r in list(mn["totals"].items()) + list(mn["dims"].items()):
            assert m["N"][NP[s] + MACRO.get(k, k)] == f"{100 * r['score']:.1f}", (m["id"], s, k)
        for pp in m["A"]["suites"][s]["per_prompt"]:  # heatmap cells = the run's own per-prompt report
            for d, x in pp["dims"].items():
                acc = [v["dims"][d] for v in VID[m["id"], s, pp["id"]] if d in v["dims"]]
                assert abs(sum(acc) / len(acc) - x) < 1e-9, (m["id"], pp["id"], d)


def prompt_total(m, s, pid):
    acc = collections.defaultdict(list)
    for v in VID[m["id"], s, pid]:
        for d, x in v["dims"].items():
            acc[d].append(x)
    return sum(sum(x) / len(x) for x in acc.values()) / len(acc)


def prompt_dims(m, s, pid):
    acc = collections.defaultdict(list)
    for v in VID[m["id"], s, pid]:
        for d, x in v["dims"].items():
            acc[d].append(x)
    return {d: sum(x) / len(x) for d, x in acc.items()}


def media(m, s, name, ext):
    return f"v/{m['id']}/{s}/{name[:-4]}.{ext}"


MISSING = []


def need(path):
    """path relative to the folder of the shared files, checked to exist, returned relative to <out>."""
    if not os.path.exists(os.path.normpath(os.path.join(OUT, SHARED, path))):
        MISSING.append(path)
    return SHARED + path


VONLY = {}  # (model id, suite, prompt) -> [sample, ...] of the video-only models
for m in VIDEO_ONLY:
    for s_ in ("t2v", "i2v"):
        d_ = os.path.normpath(os.path.join(OUT, SHARED, "v", m["id"], s_))
        for f_ in sorted(os.listdir(d_)) if os.path.isdir(d_) else []:
            mm_ = re.fullmatch(s_[0] + r"(\d\d)-(\d+)\.mp4", f_)
            if mm_ and s_[0] + mm_.group(1) in E2[s_]:
                VONLY.setdefault((m["id"], s_, s_[0] + mm_.group(1)), []).append(int(mm_.group(2)))
    mine = {k: v for k, v in VONLY.items() if k[0] == m["id"]}
    m["n"] = {s_: sum(len(v) for k, v in mine.items() if k[1] == s_) for s_ in ("t2v", "i2v")}  # videos
    m["np"] = {s_: sum(1 for k in mine if k[1] == s_) for s_ in ("t2v", "i2v")}  # prompts with a video
    m["per"] = max((len(v) for v in mine.values()), default=0)
    m["per_min"] = min((len(v) for v in mine.values()), default=0)
    m["all"] = sum(m["np"].values()) == len(E2["t2v"]) + len(E2["i2v"])  # every prompt has its videos
    if m["sampling"] is None:
        ks = sorted({k for v in mine.values() for k in v})
        cnt = f"每题 {m['per']} 个视频" if m["per"] == m["per_min"] else f"每题 {m['per_min']}–{m['per']} 个视频"
        m["sampling"] = f"{cnt}（样本 {'、'.join(map(str, ks))}），用 {m['prompt_version']} 提示词；尚未评分"
    if not sum(m["n"].values()):
        MISSING.append(f"v/{m['id']}/")


def kick(en):
    """the small spaced kicker over a heading (BAI theme only)."""
    return f'<p class="kicker">{en}</p>' if THEME == "bai" else ""


def pdf(m):
    return SHARED + m["pdf"]  # checked in main(), after this build copies it (or found at the shared root)


def shared_link(path):
    """data/results.json and the like: written by this build at the root, so checked only when using another's."""
    if SHARED and not os.path.exists(os.path.normpath(os.path.join(OUT, SHARED, path))):
        MISSING.append(path)
    return SHARED + path


def tags(s, e):
    out = [SN[s], CAM_ZH.get(e["camera"], e["camera"]), f"运动幅度{MOT_ZH[e['motion_level']]}"]
    if e.get("style"):
        out.append("画风：" + STYLE_ZH.get(e["style"].lower(), e["style"]))
    if e.get("events_ordered"):
        out.append("要求先后顺序")
    if e.get("image_type"):
        out.append("输入图：" + IMG_ZH.get(e["image_type"], e["image_type"]))
    return out


def cam_family(c):
    return c.split("_")[0] if c else ""


# ---------------------------------------------------------------- references (the report's refs.bib)
def bib():
    src = open(os.path.join(K["dir"], "refs.bib"), encoding="utf-8").read()
    out = {}
    for typ, key, body in re.findall(r"@(\w+)\{(\w+),(.*?)\n\}", src, re.S):
        fl = {k.lower(): v for k, v in re.findall(r"(\w+)\s*=\s*\{(.*?)\}\s*(?:,|$)", body, re.S)}

        def clean(x):
            x = x.replace("{\\'e}", "é").replace("--", "–").replace("\\&", "&").replace("``", "“").replace("''", "”")
            x = re.sub(r"\\url\{([^}]*)\}", r"\1", x)
            return re.sub(r"[{}]", "", x).strip()

        names = [clean(a) for a in re.split(r"\s+and\s+", fl.get("author", "")) if a.strip()]
        names = [" ".join(reversed([y.strip() for y in n.split(",", 1)])) if "," in n else n for n in names]
        authors = ", ".join(names[:3]) + (", et al." if len(names) > 3 else "")
        venue = ""
        if "journal" in fl:
            venue = clean(fl["journal"]) + (f", {fl['volume']}" if "volume" in fl else "") + \
                (f"({fl['number']})" if "number" in fl else "") + (f":{clean(fl['pages'])}" if "pages" in fl else "")
        elif "booktitle" in fl:
            venue = clean(fl["booktitle"])
        elif "eprint" in fl:
            venue = f"arXiv:{fl['eprint']}"
        link = fl.get("url") or (f"https://doi.org/{fl['doi']}" if "doi" in fl else None) \
            or (f"https://arxiv.org/abs/{fl['eprint']}" if "eprint" in fl else None)
        ttl = clean(fl.get("title", ""))
        text = f"{authors.rstrip('.')}. {ttl}{'' if ttl[-1:] in '?!.。' else '.'}" + (f" {venue}," if venue else "") \
            + f" {fl.get('year', '')}."
        out[key] = (text, link)
    return out


BIB = bib()
REF_ORDER = []  # numbered in order of first citation on the method page


def cite(*keys):
    for k in keys:
        assert k in BIB, k
        if k not in REF_ORDER:
            REF_ORDER.append(k)
    return '<span class="cite">[' + ", ".join(
        f'<a href="method.html#ref-{REF_ORDER.index(k) + 1}">{REF_ORDER.index(k) + 1}</a>' for k in keys) + "]</span>"


# ---------------------------------------------------------------- page frame
def report_href():
    return "index.html#pdfs"


NAV = [("index.html", "概览"), ("results.html", "结果"), ("prompts.html", "题目"), ("method.html", "原理"),
       (report_href(), "报告")]
# results.html is the MAGI-2 vs Kling 4.0 comparison (three blind evaluators); pairwise.html, its old address, redirects
# there; kling.html keeps the single-model checklist analysis of Kling 4.0 (linked from results and method, not the nav).


def page(path, title_, body, desc):
    up = "../" * path.count("/")
    cur = ' aria-current="page"'
    cta = ' class="cta"' if THEME == "bai" else ""
    links = "".join(f'<li><a href="{up}{h}"{cur if h == path else ""}{cta if t == "报告" else ""}>{t}</a></li>'
                    for h, t in NAV)
    alt = f'<p>另一种版式：<a href="{up}{ALT}">BAI 版式</a></p>' if ALT else ""  # the BAI footer has its own link
    if THEME == "bai":
        brand = ('<span class="mark">AI</span><span class="name">BAI AI Lab<em>视频生成评测 · VIDEO BENCH</em></span>')
        foot = f"""<footer class="ft"><div class="wrap">
<div class="ft-top">
<div class="ft-brand"><a class="brand" href="{up}index.html">{brand}</a>
<p class="ft-slogan">成对盲评对比 MAGI-2 与 Kling 4.0<br><i>Pairwise blind review · human, Claude, Astra</i></p></div>
<div class="ft-col"><h4>页面</h4>{''.join(f'<a href="{up}{h}">{t}</a>' for h, t in NAV)}</div>
<div class="ft-col"><h4>数据与代码</h4><a href="{up}{shared_link("data/results.json")}">data/results.json</a><a href="{REPO_URL}">T2V_Eval</a>{f'<a href="{up}{ALT}">Apple 风格版式</a>' if ALT else ''}</div>
</div>
<div class="ft-bottom">
<p>BAI AI Lab 视频生成评测 · 数据截至 {DATE}。视频由被测模型的官方 API 生成，本站播放的是 480p 压缩副本；I2V 输入图取自 VBench-I2V 图集（据其<a href="https://github.com/Vchitect/VBench/tree/master/vbench2_beta_i2v">说明</a>，原图来自 Pexels 与 Pixabay）。</p>
<p>如有任何问题，联系 <a href="https://alberthx86.github.io/" target="_blank" rel="noopener">Albert Huang</a>。</p>
</div>
</div></footer>"""
    else:
        brand = '<span class="hide-sm">BAI AI Lab </span>视频评测'
        foot = f"""<footer><div class="wrap">
<p>BAI AI Lab 视频生成评测 · 数据截至 {DATE}</p>
<p>题库、生成与评分用 <a href="{REPO_URL}">T2V_Eval</a>。视频由被测模型的官方 API 生成，本站播放的是 480p 压缩副本；I2V 输入图取自 VBench-I2V 图集（据其<a href="https://github.com/Vchitect/VBench/tree/master/vbench2_beta_i2v">说明</a>，原图来自 Pexels 与 Pixabay）。</p>
<p>全部数据：<a href="{up}{shared_link("data/results.json")}">data/results.json</a></p>
{alt}<p>如有任何问题，联系 <a href="https://alberthx86.github.io/" target="_blank" rel="noopener">Albert Huang</a>。</p>
</div></footer>"""
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title_)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="icon" href="{up}assets/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{up}assets/style.css">
</head>
<body>
<nav class="nav"><div class="nav-in"><a class="brand" href="{up}index.html">{brand}</a><ul>{links}</ul></div></nav>
<main>
{body}
</main>
{foot}
<script src="{up}assets/app.js"></script>
</body>
</html>
"""
    dst = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "w", encoding="utf-8").write(doc)


def table(head, rows, tid=None, cls=None):
    """head: [(html, css)]; rows: lists of (html, css), or (tr attributes, list)."""
    th = "".join(f'<th class="{c}">{t}</th>' if c else f"<th>{t}</th>" for t, c in head)
    trs = []
    for row in rows:
        attrs = ""
        if isinstance(row, tuple):
            attrs, row = row
        trs.append(f"<tr{attrs}>" + "".join(f'<td class="{c}">{t}</td>' if c else f"<td>{t}</td>" for t, c in row)
                   + "</tr>")
    idattr = f' id="{tid}"' if tid else ""
    clsattr = f' class="{cls}"' if cls else ""
    return f'<div class="tw"><table{idattr}{clsattr}><thead><tr>{th}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>'


def specs(items):
    return '<ul class="specs">' + "".join(f"<li><b>{v}</b><span>{lab}</span></li>" for v, lab in items) + "</ul>"


def video_tag(m, s, name, up="", autoplay=False):
    src, poster = need(media(m, s, name, "mp4")), need(media(m, s, name, "jpg"))
    attrs = 'autoplay muted loop playsinline preload="auto"' if autoplay else 'controls playsinline preload="none"'
    return f'<video {attrs} poster="{up}{poster}" src="{up}{src}"></video>'


# ---------------------------------------------------------------- facts used on several pages
def main_of(m, s):
    return m["A"]["suites"][s]["main"]


def cuts_line():
    return (f"不要求一镜到底时，{KN['TVvisvone']}/{KN['TVnvone']} 个 T2V 视频从全景切到特写；提示词末尾加上 "
            f"“One continuous shot, no cuts.” 后，{KN['TVnvtwo']} 个视频中没有切镜。")


# ---------------------------------------------------------------- 概览
def pw_wr(s, ev, part=""):
    """MAGI-2 win rate in % (ties count half) from numbers.tex, and Kling 4.0's as its complement (they sum to 100)"""
    m = int(PW["N"][f"{NP[s]}{ev}{part}wr"])
    return m, 100 - m


PWL = {"human": "H", "claude": "C", "astra": "A"}  # numbers.tex letters of the three evaluators


def compare_table():
    """win rates of both models per suite and evaluator (common 80 pairs, samples 0 and 1)"""
    M = VIDEO_ONLY[0]
    rows = []
    for ev, name in PWE:
        cells = []
        for s in SUITES:
            mg, kl = pw_wr(s, PWL[ev])
            lo, hi = PW["A"]["suites"][s]["lean"][f"{ev}/overall"]["ci"]
            sig = lo > 0.5 or hi < 0.5  # 95% interval excludes 50%
            cells += [(f"<b>{mg}%</b>" if sig and mg > kl else f"{mg}%", "n"), (f"<b>{kl}%</b>" if sig and kl > mg else f"{kl}%", "n")]
        rows.append([(name, "nw")] + cells)
    head = [("评审", "")] + [(f"{SN[s]} · {dot(m)} {esc(m['name'])}{UP}", "n") for s in SUITES for m in (M, K)]
    return table(head, rows)


def index():
    M = VIDEO_ONLY[0]
    show = [("t2v", "t01"), ("i2v", "i01")]
    gal = []
    for s, pid in show:
        for m, name in ((M, f"{pid}-0.mp4"), (K, VID[K["id"], s, pid][0]["v"])):
            gal.append(f'<a class="vcard" href="p/{pid}.html">{video_tag(m, s, name, autoplay=True)}'
                       f'<p class="vcap"><b>{pid} · {esc(m["name"])}</b> {esc(E2[s][pid]["prompt_zh"])}</p></a>')
    n_pairs = sum(PW["A"]["suites"][s]["n_pairs_common"] for s in SUITES)
    lead = (f"同一套 40 条提示词（20 条文生视频、20 条图生视频），两个模型各生成 3 个视频；同题同号的两个视频配成一对，"
            f"由人工、Claude Opus 5.5 与 GPT-6.3 Astra 三种评审分别盲评哪个更好（共同比较 {n_pairs} 对）。")
    if THEME == "bai":
        cells = [("40", "提示词 · Prompts"), (str(n_pairs), "成对比较 · Pairs"), ("03", "评审 · Evaluators"), ("02", "模型 · Models")]
        hero = f"""<section class="hero"><div class="wrap hero-inner">
<p class="eyebrow"><i></i>BAI AI Lab · Video Generation Bench · {DATE}</p>
<h1>视频生成模型评测</h1>
<p class="hsub">MAGI-2 vs Kling 4.0</p>
<p class="lead">{lead}</p>
<div class="ctas"><a class="btn" href="results.html">查看对比结果 →</a><a class="btn ghost" href="prompts.html">逐题看两个模型的视频</a></div>
</div>
<div class="hero-stats"><div class="wrap"><div class="hero-stats-inner">{''.join(f'<div class="cell"><div class="num">{v}</div><div class="lab">{t}</div></div>' for v, t in cells)}</div></div></div>
</section>"""
    else:
        hero = f"""<section class="hero"><div class="wrap">
<p class="eyebrow">T2V_Eval 核心题库 · {DATE}</p>
<h1>视频生成模型评测</h1>
<p class="hsub">MAGI-2 vs Kling 4.0</p>
<p class="lead">{lead}</p>
<div class="ctas"><a class="btn" href="results.html">查看对比结果</a><a class="more" href="prompts.html">逐题看两个模型的视频</a></div>
</div></section>"""
    body = f"""{hero}
<section class="section tight"><div class="wrap">
<div class="vgrid four">{''.join(gal)}</div>
<p class="note center">同一道题两个模型的样本 0（左 MAGI-2，右 Kling 4.0），点击查看该题全部视频与三种评审的判断。</p>
{''.join(f'<p class="note center">新加入：{esc(m["name"])}，每题 {m["per"]} 个视频，尚未评分，可在各题页面查看。</p>' for m in NEW if m["per"])}
</div></section>
<section class="section alt" id="compare"><div class="wrap">
{kick("Head to head · 对比")}<h2>胜率对比</h2>
<p class="sub">每对视频中被评审判为更好的一方得 1，持平各得 0.5；两个模型的胜率相加为 100%。比较集为三种评审都评过的 {n_pairs} 对（GPT-6.3 Astra 另外多评的 40 对见“结果”）。</p>
{compare_table()}
<p class="note">{LEGEND}；每格为该模型的胜率；粗体表示 95% 区间不含 50%，即这种评审下差别明显。胜率的 95% 区间与按题符号检验见<a href="results.html#who">结果</a>：文生视频上三种评审都偏向 MAGI-2，但在共同的 {n_pairs} 对上只有 Claude 的按题检验显著；图生视频上两者接近持平。</p>
<p class="note">三种评审的判断方法见<a href="method.html">原理</a>。</p>
</div></section>
{pw_findings()}
{pdf_list()}"""
    page("index.html", "视频生成模型评测 · MAGI-2 vs Kling 4.0 · BAI AI Lab", body,
         f"MAGI-2 与 Kling 4.0 在 T2V_Eval 核心题库（20 条 T2V 与 20 条 I2V 提示词）上的成对盲评对比：人工、Claude Opus 5.5 与 GPT-6.3 Astra")


# ---------------------------------------------------------------- 成对盲评 (MAGI-2 vs Kling 4.0, three evaluators)
PWE = [("human", "人工盲评"), ("claude", "Claude Opus 5.5"), ("astra", "GPT-6.3 Astra")]
PW_FIGS = ["fig1_overview.png", "fig2_pipeline.png", "fig3_agreement.png", "fig5_items.png"]


def pdf_list():
    rows = [(pdf(K), f"{K['name']} 核心题库技术报告", K["date"], "检查表评分：十个维度的得分、区间、一镜到底与同题差异")]
    rows += [(SHARED + f, t, d, x) for _, f, t, d, x in EXTRA_PDFS]
    items = "".join(f'<li><a href="{h}"><b>{esc(t)}</b></a><span class="sec"> · {d}</span><br><span class="sec">{esc(x)}</span></li>'
                    for h, t, d, x in rows)
    return f"""<section class="section" id="pdfs"><div class="wrap">
{kick("Reports · 报告")}<h2>技术报告</h2>
<p class="sub">全部报告的源码、数据与复现脚本在 <a href="{REPO_URL}/tree/main/reports">T2V_Eval/reports</a>。</p>
<ul class="rlist">{items}</ul>
</div></section>"""


def pw_pct(x):
    return f"{100 * x + 1e-9:.0f}"


def pw_ci(c):
    return f"[{pw_pct(c[0])}, {pw_pct(c[1])}]"


def pw_lean(p, ev):
    sgn = lambda x: (x > 0) - (x < 0)
    if ev == "human":
        return sgn(sum(r["s"][0] for r in p["human"]))
    if ev == "astra":
        return sgn(p["astra"]["s"][0])
    return sgn(sum(v["w"] or 0 for v in p["claude"].values()))


def pw_heat(s):
    col = {2: ("#0072B2", "#fff"), 1: ("#8CC0E0", "#111"), 0: ("#EEEEEE", "#111"), -1: ("#F0B48C", "#111"), -2: ("#D55E00", "#fff")}
    pids = [f"{s[0]}{i:02d}" for i in range(1, 21)]
    rows = []
    for ev, name in PWE:
        cells = []
        for pid in pids:
            v = sum(pw_lean(PW["D"][f"{s}/{pid}-{j}"], ev) for j in (0, 1))
            bg, fg = col[v]
            cells.append((f'<span class="hm" style="background:{bg};color:{fg}">{v:+d}</span>' if v else
                          f'<span class="hm" style="background:{bg};color:{fg}">0</span>', "c"))
        rows.append([(name, "nw")] + cells)
    head = [("评审", "")] + [(f'<a href="p/{pid}.html">{pid}</a>', "c") for pid in pids]
    return table(head, rows, cls="heat")


PW_QUALITY = {"aesthetics", "visual", "realism", "structure"}  # same grouping as the report's analysis.py
PW_MOTION = {"temporal", "motion", "physics"}
PW_COL = {2: ("#0072B2", "#fff"), 1: ("#8CC0E0", "#111"), 0: ("#EEEEEE", "#111"), -1: ("#F0B48C", "#111"), -2: ("#D55E00", "#fff")}
PW_TXT = {2: "M ≫", 1: "M ＞", 0: "＝", -1: "K ＞", -2: "K ≫"}


def pw_chip(v, txt=None, title=""):
    bg, fg = PW_COL[max(-2, min(2, v))]
    t = f' title="{esc(title)}"' if title else ""
    return f'<span class="hm" style="background:{bg};color:{fg}"{t}>{txt if txt is not None else PW_TXT[v]}</span>'


def pw_claude_items(p):
    sgn = lambda x: (x > 0) - (x < 0)
    dims = p["claude"]
    groups = [dims, {k: v for k, v in dims.items() if k in PW_QUALITY}, {k: v for k, v in dims.items() if k in PW_MOTION},
              {k: v for k, v in dims.items() if k not in PW_QUALITY | PW_MOTION}]
    out = []
    for g in groups:
        w = [v["w"] or 0 for v in g.values()]
        m, k = w.count(1), w.count(-1)
        out.append(pw_chip(sgn(m - k), f"{m} : {k}", f"{len(w)} 个维度：MAGI-2 更好 {m}，Kling 4.0 更好 {k}，持平 {len(w) - m - k}"))
    return out


def pw_prompt_lean(s, pid):
    """prompt-level lean of each evaluator (sum of the pair leans over samples 0 and 1), as on results.html"""
    return [sum(pw_lean(PW["D"][f"{s}/{pid}-{j}"], ev) for j in (0, 1)) for ev, _ in PWE]


def pw_verdict(lean):
    pos, neg = sum(v > 0 for v in lean), sum(v < 0 for v in lean)
    if pos and neg:
        return "评审之间有分歧"
    if pos or neg:
        n, who = (pos, "MAGI-2") if pos else (neg, "Kling 4.0")
        return f"三种评审都偏向 {who}" if n == 3 else f"{n} 种评审偏向 {who}，其余持平"
    return "三种评审都持平"


def pw_section(s, pid):
    rows = []
    for j in (0, 1, 2):
        p = PW["D"].get(f"{s}/{pid}-{j}")
        if not p:
            continue
        lab = f"样本 {j}" + ("<br><span class=\"sec\">Kling 用 v1 提示词</span>" if j == 2 else "")
        sub = []
        for r in p.get("human", []):
            sub.append([(f"人工 · 评审 {r['rater']}", "nw")] + [(pw_chip(v), "c") for v in r["s"]])
        if "claude" in p:
            sub.append([("Claude Opus 5.5", "nw")] + [(c, "c") for c in pw_claude_items(p)])
        if "astra" in p:
            sub.append([("GPT-6.3 Astra", "nw")] + [(pw_chip(v), "c") for v in p["astra"]["s"]])
        for k, row in enumerate(sub):
            rows.append((' class="grp"' if k == len(sub) - 1 else "", [(lab if k == 0 else "", "nw")] + row))
    if not rows:
        return ""
    lean = pw_prompt_lean(s, pid)
    word = lambda v: "偏向 MAGI-2" if v > 0 else "偏向 Kling 4.0" if v < 0 else "持平"
    summ = "；".join(f"{name}{word(v)}（{v:+d}）" if v else f"{name}持平（0）" for (_, name), v in zip(PWE, lean))
    t = table([("对", ""), ("评审", ""), ("整体", "c"), ("画面质量", "c"), ("运动与物理", "c"), ("提示词遵循", "c")], rows, cls="heat pwt")
    return f"""<h2 class="h2s" id="pairwise">成对盲评<span class="h3n">MAGI-2 vs Kling 4.0</span></h2>
<p class="note">同题同号的两个视频配成一对，三种评审独立判断哪个更好（方法与汇总见<a href="../results.html">结果</a>）。本题样本 0、1 两对的整体倾向之和：{summ}。</p>
{t}
<p class="note">人工与 GPT-6.3 Astra：M ≫ MAGI-2 明显更好，M ＞ 略好，＝ 差不多，K ＞ / K ≫ Kling 4.0 略好 / 明显更好。Claude Opus 5.5：每项为所含维度中判 MAGI-2 更好与判 Kling 4.0 更好的个数（整体为全部 12 个维度），颜色为多数一方；鼠标停留可看持平数。人工每对由三名评审评过；样本 2 只有 GPT-6.3 Astra 评过。</p>"""


PW_DIM_ZH = dict(DIM_ZH, aesthetics="美感", realism="真实感")
PW_DIM_ORDER = ["visual", "aesthetics", "realism", "structure", "temporal", "motion", "physics", "action", "camera_style",
                "content", "attribute", "spatial", "subject_fidelity", "background_fidelity", "text_change"]


def radar(axes, aria):
    """Paper-style radar (VBench / InternVL figures): circular light rings, both models overlaid with translucent
    fills, radial range 10-90% so differences are visible, value pair printed under each axis label.
    axes: [(label, MAGI-2 win rate 0..1)]; Kling 4.0's is the complement."""
    import math
    W, H, cx, cy, R, LO, HI = 560, 500, 280, 250, 165, 0.1, 0.9
    n = len(axes)
    ang = [-math.pi / 2 + 2 * math.pi * i / n for i in range(n)]
    rad = lambda v: R * (min(max(v, LO), HI) - LO) / (HI - LO)
    pt = lambda i, v: (cx + rad(v) * math.cos(ang[i]), cy + rad(v) * math.sin(ang[i]))
    M = VIDEO_ONLY[0]
    out = []
    for g in (0.3, 0.5, 0.7, 0.9):
        out.append(f'<circle class="{"rref" if g == 0.5 else "rring"}" cx="{cx}" cy="{cy}" r="{rad(g):.1f}"/>')
    for i in range(n):
        x, y = cx + R * math.cos(ang[i]), cy + R * math.sin(ang[i])
        out.append(f'<line class="rspoke" x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}"/>')
    for m, vals in ((K, [1 - v for _, v in axes]), (M, [v for _, v in axes])):
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in (pt(i, v) for i, v in enumerate(vals)))
        out.append(f'<polygon class="{m["cls"]} rpoly" points="{poly}"/>')
        for i, v in enumerate(vals):
            x, y = pt(i, v)
            out.append(f'<circle class="{m["cls"]} rdot" cx="{x:.1f}" cy="{y:.1f}" r="3.2"><title>{esc(axes[i][0])}：MAGI-2 {pw_pct(axes[i][1])}%，Kling 4.0 {100 - int(pw_pct(axes[i][1]))}%</title></circle>')
    for g in (0.3, 0.5, 0.7, 0.9):  # ring values along the first spoke's right side
        out.append(f'<text class="rtick" x="{cx + 4}" y="{cy - rad(g) + 11:.1f}">{int(g * 100)}%</text>')
    for i, (lab, v) in enumerate(axes):
        c, s_ = math.cos(ang[i]), math.sin(ang[i])
        lx, ly = cx + (R + 22) * c, cy + (R + 22) * s_
        anchor = "middle" if abs(c) < 0.25 else ("start" if c > 0 else "end")
        dy = -6 if s_ < -0.5 else (8 if s_ > 0.5 else 0)
        out.append(f'<text class="rlab" x="{lx:.1f}" y="{ly + dy:.1f}" text-anchor="{anchor}">{esc(lab)}'
                   f'<tspan x="{lx:.1f}" dy="16" class="rval"><tspan class="{M["cls"]}t">●</tspan> {pw_pct(v)}　'
                   f'<tspan class="{K["cls"]}t">●</tspan> {100 - int(pw_pct(v))}</tspan></text>')
    return f'<svg class="chart radar" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(aria)}">' + "".join(out) + "</svg>"


def radar_section():
    M = VIDEO_ONLY[0]
    legend = (f'<ul class="legend rlegend"><li><i class="{M["cls"]}-bg"></i>{esc(M["name"])}</li>'
              f'<li><i class="{K["cls"]}-bg"></i>{esc(K["name"])}</li><li><i class="rref-key"></i>50%：两者持平</li></ul>')
    figs = []
    for s in SUITES:
        dims = PW["A"]["suites"][s]["claude_dims"]
        axes = [(PW_DIM_ZH[d], (dims[d]["magi"] + dims[d]["tie"] / 2) / (dims[d]["magi"] + dims[d]["tie"] + dims[d]["kling"]))
                for d in PW_DIM_ORDER if d in dims]
        figs.append(f'<figure class="rfig"><figcaption>{SL[s]}</figcaption>{radar(axes, f"{SN[s]}：各维度上两个模型的胜率")}</figure>')
    return f"""<section class="section" id="radar"><div class="wrap">
{kick("By dimension · 按维度")}<h2>按维度看</h2>
<p class="sub">Claude Opus 5.5 在 12 个维度上逐一比较每对视频。每个顶点是该模型在这一维度上的胜率（判为更好的对数加一半持平，除以对数），两个模型相加为 100%；越靠外越好，虚线圆为 50%。维度名下方是两个模型的胜率。</p>
{legend}
<div class="radars">{''.join(figs)}</div>
<p class="note">共同的 80 对（样本 0、1）。半径从 10% 到 90%，不从 0 开始，便于看清差别。“镜头与风格”只在提示词要求镜头运动或画风时计入，对数较少。人工与 GPT-6.3 Astra 只评了整体、画面质量、运动与物理、提示词遵循四项，三种评审在这四项上的胜率与 95% 区间见下方<a href="#items">分项</a>。</p>
</div></section>"""


def pw_findings():
    N = PW["N"]
    return f"""<section class="section tight"><div class="wrap">
{kick("Key findings · 要点")}<h2>要点</h2>
<div class="tiles">
<div class="card"><p class="k">文生视频：三种评审都偏向 MAGI-2</p><p class="v">{N['TVHwr']} / {N['TVCwr']} / {N['TVAwr']}%</p>
<p>MAGI-2 胜率（平局计半），依次为人工、Claude、Astra。人工的区间 {N['TVHci']} 包含 50%；共同的 80 对上只有 Claude 的按题符号检验显著（p = {N['TVCpp']}），Astra 加上样本 2 后达到 p = {N['TVAApp']}。</p></div>
<div class="card"><p class="k">图生视频：接近持平</p><p class="v">{N['IVAwr']}–{N['IVCwr']}%</p>
<p>三种评审的 MAGI-2 胜率都在这个范围内，区间都包含 50%，按题检验都不显著。</p></div>
<div class="card"><p class="k">逐对一致率低，人工之间也一样</p><p class="v">{N['agCHr']} / {N['agAHr']} / {N['aghhr']}%</p>
<p>Claude 与人工、Astra 与人工、同一对人工评审两两之间的一致率。同一批对上“总猜人工多数”的命中率为 {N['blCHr']}% 与 {N['blAHr']}%：Claude 略高但区间 {N['agCHci']} 包含它，Astra 与它相当。</p></div>
<div class="card"><p class="k">分歧最大：文生视频的运动与物理</p><p class="v">{N['TVHMwr']} vs {N['TVCMwr']} / {N['TVAMwr']}%</p>
<p>人工的 MAGI-2 胜率 {N['TVHMci']} 点估计偏向 Kling（区间包含 50%）；两个 AI 评审都显著偏向 MAGI-2。AI 评审只看抽帧与短连拍，看不到连续播放的运动。</p></div>
<div class="card wide"><p class="k">结论</p>
<p>文生视频上三种评审方向一致，都偏向 MAGI-2，但只有 Claude 的按题检验在共同的 80 对上显著；图生视频上两者接近持平。逐对的判断三种评审都不可靠：AI 评审与人工的一致率不比“总猜人工多数”明显更高，而同一对的人工评审两两之间也只有约一半一致。比较水平接近的视频模型时，AI 评审能给出与人工方向相同的题库层面结论；运动相关的判断应以观看视频的人工结果为准。</p></div>
</div>
</div></section>"""


def pairwise():
    A, N = PW["A"], PW["N"]
    rows = []
    for s in SUITES:
        S = A["suites"][s]
        for ev, name in PWE + [("astra120", "GPT-6.3 Astra（含样本 2）")]:
            d = S["lean"][f"{ev}/overall"]; pr = S["prompt"][ev]
            p = pr["p_sign"]; ps = f"{p:.3f}" + (" *" if p < 0.05 else "")
            rows.append([(SN[s], "nw"), (name, "nw"), (str(d["n"]), "n"), (f'{d["magi"]} / {d["tie"]} / {d["kling"]}', "n"),
                         (f'<b>{pw_pct(d["magi_winrate"])}%</b> {pw_ci(d["ci"])}', "n"), (f'{pr["magi"]} / {pr["tie"]} / {pr["kling"]}', "n"), (ps, "n")])
    lean_t = table([("题库", ""), ("评审", ""), ("对数", "n"), ("MAGI-2 更好 / 持平 / Kling 更好", "n"), ("MAGI-2 胜率" + UP + " [95% 区间]", "n"),
                    ("按题 M / 平 / K", "n"), ("符号检验 p ↓", "n")], rows)
    P = A["pooled"]
    def ag(d, k="agree"): return f'{d[k]}/{d["n"]}（{pw_pct(d[k] / d["n"])}%）'
    arows = []
    for key, lab in (("claude~human", "Claude 与人工"), ("astra~human", "Astra 与人工"), ("claude~astra", "Claude 与 Astra")):
        t, i = A["suites"]["t2v"]["agree"][key], A["suites"]["i2v"]["agree"][key]
        arows.append([(lab, "nw"), (f"{ag(t)} {pw_ci(t['ci'])}", "n"), (f"{ag(i)} {pw_ci(i['ci'])}", "n"), (f"{ag(P[key])} {pw_ci(P[key]['ci'])}", "n")])
        if "baseline" in t:
            arows.append([("　总猜人工多数（同一批对）", "nw sec"), (ag(t, "baseline"), "n sec"), (ag(i, "baseline"), "n sec"), (ag(P[key], "baseline"), "n sec")])
    hh = [A["suites"][s]["human_pairs"] for s in SUITES]; H = P["human~human"]
    arows.append([("同一对人工评审两两", "nw"), *[(f'{h["h2h_agree"]}/{h["h2h_n"]}（{pw_pct(h["h2h_agree"] / h["h2h_n"])}%） {pw_ci(h["h2h_ci"])}', "n") for h in hh],
                  (f"{ag(H)} {pw_ci(H['ci'])}", "n")])
    agree_t = table([("比较", ""), ("T2V" + UP, "n"), ("I2V" + UP, "n"), ("合计" + UP, "n")], arows)
    fig = lambda f, cap: f'<figure class="inimg" style="max-width:100%"><img src="{SHARED}pw/{f}" alt="{esc(cap)}" loading="lazy"><figcaption>{cap}</figcaption></figure>'
    body = f"""<section class="hero small"><div class="wrap">
{kick("Results · 结果")}<h1>结果</h1>
<p class="lead">MAGI-2 与 Kling 4.0 的对比。同题同号的两个视频配成一对，由三种评审独立判断哪个更好：6 名人工评审在网页上并排观看（80 对，每对 3 人），Claude Opus 5.5 按 12 个维度、两种左右顺序逐一比较（同样 80 对），GPT-6.3 Astra 按与人工相同的四项盲评（120 对，含样本 2）。</p>
<div class="ctas"><a class="btn" href="{SHARED}{PW['pdf']}">技术报告（PDF）</a><a class="more" href="{REPO_URL}/tree/main/reports/2026-12-13_magi-2_vs_kling-4.0_three_judges">数据与代码</a></div>
</div></section>
{pw_findings()}
<section class="section alt"><div class="wrap">
{kick("Setup · 设置")}<h2>怎么评的</h2>
{fig("fig2_pipeline.png", "评测流程：实线框为两个模型共用的题库与视频，虚线框为三种相互独立的评审。Kling 4.0 的样本 2 生成时用 v1 提示词（没有一镜到底的要求），因此三种评审的共同比较集是样本 0、1 的 80 对。")}
</div></section>
{radar_section()}
<section class="section alt" id="who"><div class="wrap">
{kick("Who is better · 谁更好")}<h2>谁更好</h2>
<p class="sub">胜率 = MAGI-2 更好的比例 + 一半持平，大于 50% 表示偏向 MAGI-2；区间按提示词聚类 bootstrap（B = 2000）；p 为按题的精确双侧符号检验，* 表示 p &lt; 0.05。</p>
{lean_t}
{fig("fig1_overview.png", "三种评审的逐对判定；黑点与横线为 MAGI-2 胜率与 95% 区间，虚线为 50%。")}
</div></section>
<section class="section" id="prompts"><div class="wrap">
{kick("Per prompt · 逐题")}<h2>逐题倾向</h2>
<p class="sub">每格为一道题样本 0、1 两对视频的整体倾向之和：+2 两对都是 MAGI-2 更好，−2 两对都是 Kling 4.0 更好。点击题号查看该题两个模型的视频。</p>
<h3>{SL['t2v']}</h3>{pw_heat("t2v")}
<h3>{SL['i2v']}</h3>{pw_heat("i2v")}
</div></section>
<section class="section alt" id="agree"><div class="wrap">
{kick("Agreement · 一致性")}<h2>评审之间是否一致</h2>
<p class="sub">只计双方都判出胜负的对；方括号内为 95% 区间。每个 AI 评审与人工一行下方是基线：在同一批对上把每对都判给本套题库人工多数一方时的命中率。</p>
{agree_t}
{fig("fig3_agreement.png", "评审两两之间的一致率；柱上虚线段为同一批对的基线，斜线柱为同一对人工评审两两之间。")}
</div></section>
<section class="section" id="items"><div class="wrap">
{kick("Items · 分项")}<h2>分项</h2>
<p class="sub">Claude 的 12 个维度归入画面质量、运动与物理、提示词遵循三项后与人工、Astra 比较。文生视频的运动与物理是唯一一项两个 AI 评审的区间都不含 50%、而人工点估计在另一侧的项目。</p>
{fig("fig5_items.png", "各项的 MAGI-2 胜率（共同的 80 对），误差线为 95% 区间。")}
<p class="note">位置偏好：Claude 两种左右顺序给出相同判定的维度占 {N['cconsr']}%，判出相反胜负的占 {N['cflipr']}%。MAGI-2 放在不同位置时被选中的比例——Astra：T2V {N['TVapmt']} 与 {N['TVapmb']}（p = {N['TVapp']}），I2V {N['IVapmt']} 与 {N['IVapmb']}（p = {N['IVapp']}）；人工：T2V {N['TVhpmr']} 与 {N['TVhpml']}（p = {N['TVhpp']}），I2V {N['IVhpmr']} 与 {N['IVhpml']}（p = {N['IVhpp']}）。都不显著。</p>
</div></section>
<section class="section alt" id="single"><div class="wrap">
{kick("Single model · 单模型")}<h2>附：Kling 4.0 的单模型检查表</h2>
<p class="sub">成对盲评之前，Kling 4.0 先用逐项检查表单独评过分（DeepSeek judge，T2V {KN['TVtotal']}、I2V {KN['IVtotal']}）。这套分数只有 Kling 4.0 一个模型，不用于两模型对比；它指出了 Kling 4.0 做不到的具体要求，见<a href="kling.html">Kling 4.0 检查表</a>。</p>
</div></section>"""
    page("results.html", "结果 · MAGI-2 vs Kling 4.0 · BAI AI Lab", body,
         "MAGI-2 与 Kling 4.0 的成对盲评：人工、Claude Opus 5.5 与 GPT-6.3 Astra 三种评审的结论与一致性")


# ---------------------------------------------------------------- 题目
def composition():
    rows = []
    for s in SUITES:
        co = K["A"]["suites"][s]["composition"]
        cam = "、".join(f"{n} {co['camera'][f]}" for f, n in CAMF)
        mot = "、".join(f"{n} {co['motion'][k]}" for k, n in MOT)
        rows.append([(SN[s], "nw"), ("20", "n"), (KN[NP[s] + "nitems"], "n"), (cam, ""), (mot, ""),
                     (str(co["ordered"]), "n"), (str(co["styled"]) if s == "t2v" else "—", "n")])
    return table([("题库", ""), ("题数", "n"), ("检查项", "n"), ("镜头要求", ""), ("运动幅度", ""), ("要求先后顺序", "n"),
                  ("指定画风", "n")], rows)


def prompts():
    cards = []
    for s, pid in ORDER:
        e = E2[s][pid]
        v0 = VID[K["id"], s, pid][0]
        poster = need(media(K, s, v0["v"], "jpg"))
        has = [m for m in VIDEO_ONLY if (m["id"], s, pid) in VONLY]
        lean = pw_prompt_lean(s, pid)
        verdict = pw_verdict(lean)
        word = lambda v: "偏向 MAGI-2" if v > 0 else "偏向 Kling 4.0" if v < 0 else "持平"
        score = (f'<span class="pill"><b>{verdict}</b></span><span class="pwc">'
                 + "".join(pw_chip(v, name, f"{full}：{word(v)}（{v:+d}）")
                           for v, name, full in zip(lean, ("人工", "Claude", "Astra"), (n for _, n in PWE)))
                 + "</span>")
        extra = "".join(f' data-{m["id"].replace("-", "")}="{"yes" if m in has else "no"}"' for m in VIDEO_ONLY)
        cards.append(f"""<a class="pcard" href="p/{pid}.html" data-suite="{s}" data-cam="{cam_family(e['camera'])}" data-motion="{e['motion_level']}"{extra}>
<img src="{poster}" alt="" loading="lazy" width="640" height="360">
<div class="pbody"><p class="pid">{pid} <span>{' · '.join(esc(t) for t in tags(s, e)[1:3])}</span></p>
<p class="ptext">{esc(e['prompt_zh'])}</p>{score}</div></a>""")

    def seg(key, opts):
        b = "".join(f'<button type="button" data-value="{v}" aria-pressed="{str(i == 0).lower()}">{t}</button>'
                    for i, (v, t) in enumerate(opts))
        return f'<div class="seg" data-filter="{key}">{b}</div>'

    filters = (seg("suite", [("all", "全部"), ("t2v", "T2V"), ("i2v", "I2V")])
               + seg("cam", [("all", "全部镜头")] + CAMF)
               + seg("motion", [("all", "全部幅度")] + [(k, f"幅度{n}") for k, n in MOT])
               + "".join(seg(m["id"].replace("-", ""), [("all", "全部视频"), ("yes", f"有 {m['name']} 视频")])
                         for m in VIDEO_ONLY if not m["all"]))  # no filter once every prompt has its videos
    body = f"""<section class="hero small"><div class="wrap">
{kick("Prompts · 题目")}<h1>题目</h1>
<p class="lead">T2V_Eval 核心题库的 40 条提示词，每题 MAGI-2 与 Kling 4.0 各 3 个视频。卡片上是三种评审在这道题上偏向哪个模型；点开一道题，可以并排看两个模型的每对视频，以及每位评审在整体、画面质量、运动与物理、提示词遵循上的判断。</p>
</div></section>
<section class="section tight"><div class="wrap">
{composition()}
<p class="note">I2V 的输入图取自 VBench-I2V 图集，覆盖其中 {KN['IVnimagetypes']} 个类别，画幅均为 16:9。全部提示词与检查项也在仓库的 <a href="{REPO_URL}/tree/main/batch/datasets">batch/datasets/</a> 中。</p>
<div class="filters">{filters}</div>
<div class="pgrid" id="plist">{''.join(cards)}</div>
<p class="note">卡片上的结论按该题样本 0、1 两对视频计：每种评审把两对的整体判断相加（MAGI-2 更好 +1，Kling 4.0 更好 −1），大于 0 记为偏向 MAGI-2；三种评审都偏向同一方时写“都偏向”，一两种偏向一方、其余持平时写出偏向的评审数，有正有负时写“有分歧”。下方三个色块依次为人工、Claude、Astra：蓝色偏向 MAGI-2，橙色偏向 Kling 4.0，灰色持平，颜色越深两对越一致。方法见<a href="method.html">原理</a>，汇总见<a href="results.html">结果</a>。封面为 {esc(K["name"])} 样本 0 的第 1 秒。</p>
</div></section>"""
    page("prompts.html", "题目 · 视频生成评测", body, "T2V_Eval 核心题库的 20 条 T2V 与 20 条 I2V 提示词、检查表与生成的视频")


def mark(x):
    if x is None:
        return ('<span class="na" title="无判定">–</span>', "c")
    return ('<span class="ok" title="通过">✓</span>', "c") if x else ('<span class="bad" title="未通过">✗</span>', "c")


def prompt_page(i, s, pid):
    e, e1 = E2[s][pid], E1[s][pid]
    prev_ = ORDER[i - 1][1] if i > 0 else None
    next_ = ORDER[i + 1][1] if i + 1 < len(ORDER) else None
    img = ""
    if s == "i2v":
        img = f"""<figure class="inimg"><img src="../{need(f'img/{pid}.jpg')}" alt="输入图" width="960" height="540"><figcaption>输入图（第一帧）：VBench-I2V 图集，类别“{esc(IMG_ZH.get(e.get('image_type'), e.get('image_type')))}”</figcaption></figure>"""
    M = VIDEO_ONLY[0]
    kv = {v["s"]: v for v in VID[K["id"], s, pid]}
    heads = [(f"样本 {v['s']}", "c") for v in kv.values()]
    cols = list(kv.values())
    blocks = []
    for j in sorted(set(kv) | set(VONLY.get((M["id"], s, pid), []))):
        cards = []
        if j in VONLY.get((M["id"], s, pid), []):
            cards.append(f"""<div class="vcard">{video_tag(M, s, f"{pid}-{j}.mp4", up='../')}
<p class="vcap">{dot(M)} <b>{esc(M['name'])}</b> · 样本 {j} · v2 提示词</p></div>""")
        if j in kv:
            ver = "v2 提示词" if kv[j]["ver"] == "v2" else "v1 提示词（无“一镜到底”）"
            cards.append(f"""<div class="vcard">{video_tag(K, s, kv[j]['v'], up='../')}
<p class="vcap">{dot(K)} <b>{esc(K['name'])}</b> · 样本 {j} · {ver}</p></div>""")
        for m in NEW:
            if j in VONLY.get((m["id"], s, pid), []):
                cards.append(f"""<div class="vcard">{video_tag(m, s, f"{pid}-{j}.mp4", up='../')}
<p class="vcap">{dot(m)} <b>{esc(m['name'])}</b> · 样本 {j} · {m['prompt_version']} 提示词 · 尚未评分</p></div>""")
        q = PW["D"].get(f"{s}/{pid}-{j}")
        verd = []
        if q:
            verd += [(f"人工 · 评审 {r['rater']}", pw_chip(r['s'][0])) for r in q.get("human", [])]
            if "claude" in q:
                w = [v["w"] or 0 for v in q["claude"].values()]
                mm, kk = w.count(1), w.count(-1)
                verd.append(("Claude Opus 5.5", pw_chip((mm > kk) - (mm < kk), f"M {mm} : {kk} K",
                                                         f"{len(w)} 个维度：{M['name']} 更好 {mm}，{K['name']} 更好 {kk}，持平 {len(w) - mm - kk}")))
            if "astra" in q:
                verd.append(("GPT-6.3 Astra", pw_chip(q['astra']['s'][0])))
        nn = f"{esc(M['name'])} vs {esc(K['name'])} " if any(j in VONLY.get((m["id"], s, pid), []) for m in NEW) else ""
        vline = (f'<div class="pwv"><span class="pwv-k">{nn}整体判断</span>'
                 + "".join(f'<span class="pwv-i">{a}{b}</span>' for a, b in verd) + "</div>") if verd else ""
        blocks.append(f"""<h3>样本 {j}{'<span class="h3n">Kling 4.0 用 v1 提示词，只有 GPT-6.3 Astra 评过</span>' if j == 2 else ''}</h3>
<div class="vgrid{'' if len(cards) == 3 else ' two'}">{''.join(cards)}</div>
{vline}""")
    lean = pw_prompt_lean(s, pid)
    new_note = "".join(f"；第三列为 {esc(m['name'])}（每题 {m['per']} 个视频，尚未评分，不参与对比）" for m in NEW if VONLY.get((m["id"], s, pid)))
    head = f"""<h2 class="h2s">{'各模型' if new_note else '两个模型'}的视频<span class="h3n">{pw_verdict(lean)}</span></h2>
<p class="note">同号的两个视频为一对（左 {esc(M['name'])}，{'中' if new_note else '右'} {esc(K['name'])}）{new_note}。每对下方为三种评审的整体判断：M ≫ / M ＞ 表示 {esc(M['name'])} 明显 / 略好，K ＞ / K ≫ 表示 {esc(K['name'])} 略好 / 明显更好，＝ 差不多；Claude Opus 5.5 写成判 {esc(M['name'])} 更好与判 {esc(K['name'])} 更好的维度数。分项见下方的成对盲评表。</p>"""
    blocks.insert(0, head)
    rows = []
    items = e["items"]
    for d in DIMS[s]:
        its = [it for it in items if it["dim"] == d]
        if not its:
            continue
        for j, it in enumerate(its):
            label = (DIM_ZH[d] if j == 0 else "", "nw")
            txt = esc(it.get("zh") or it["q"])
            if it["kind"] == "count" and it.get("expected") is not None:
                txt += f'<span class="sec">（要求 {esc(it["expected"])}）</span>'
            rows.append((' class="grp"' if j == len(its) - 1 else "",
                         [label, (txt + f'<span class="en">{esc(it["q"])}</span>', ""),
                          (f'{KIND_SHORT[it["kind"]]} · {SRC[it["source"]]}', "nw sec ty")]
                         + [mark(v["items"].get(it["id"])) for v in cols]))
        rows.append((' class="dimrow"', [("", ""), (f"{DIM_ZH[d]} 得分", "sec"), ("", "ty")]
                     + [(p1(v["dims"].get(d)), "n sec") for v in cols]))
    rows.append((' class="totrow"', [("", ""), ("总分", ""), ("", "ty")] + [(p1(v["total"]), "n best") for v in cols]))
    checklist = table([("维度", ""), ("检查项", ""), ("类型", "ty")] + heads, rows, cls="checks")
    v1_note = ("v1 提示词为上文去掉末尾一句 “One continuous shot, no cuts.”；两版的题号、检查表"
               + ("与输入图" if s == "i2v" else "") + "都相同，judge 看到的提示词是 v1 的文字。")
    pager = (f'<a href="{prev_}.html">‹ {prev_}</a>' if prev_ else "<span></span>") + \
        (f'<a href="{next_}.html">{next_} ›</a>' if next_ else "<span></span>")
    body = f"""<section class="section tight"><div class="wrap">
{kick(f'Prompt <span class="id">{pid}</span> · {SL[s]}')}<p class="crumb"><a href="../prompts.html">题目</a> › {SL[s]} › {pid}</p>
<h1 class="ptitle">{pid}</h1>
<p class="meta">{' · '.join(esc(t) for t in tags(s, e))}</p>
<p class="summary">{esc(e['prompt_zh'])}</p>
<div class="prompt"><p class="k">英文提示词（生成用，v2）</p><p lang="en">{esc(e['prompt_en'])}</p></div>
<p class="note">{v1_note}</p>
{img}
{''.join(blocks)}
{pw_section(s, pid)}
<h2 class="h2s">附：Kling 4.0 单模型检查表</h2>
<p class="note">这是成对盲评之前只给 {esc(K['name'])} 做的逐项检查（DeepSeek judge），不参与两个模型的对比，列出来是为了看清这道题的具体要求。每一项只属于一个维度，“是”总表示通过；事件项由 judge 给出事件首次出现的帧，顺序项由各事件的首帧推出，镜头项由工具测量。✓ 通过，✗ 未通过，– 无判定。</p>
{checklist}
<div class="pager">{pager}</div>
</div></section>"""
    page(f"p/{pid}.html", f"{pid} · 题目 · 视频生成评测", body, f"{pid}：{e['prompt_zh']}")
    return {"id": pid, "suite": s, "prompt_en_v2": e["prompt_en"], "prompt_en_v1": e1["prompt_en"],
            "prompt_zh": e["prompt_zh"], "camera": e["camera"], "motion_level": e["motion_level"],
            "style": e.get("style"), "events_ordered": e.get("events_ordered"), "image_type": e.get("image_type"),
            "items": [{k: it[k] for k in ("id", "dim", "kind", "source", "q", "zh", "target", "expected", "camera")
                       if it.get(k) is not None} for it in items],
            "pairwise_magi2_vs_kling40": {  # +: MAGI-2 better; items = overall, quality, motion & physics, prompt adherence
                f"sample_{j}": {"human": [{"rater": r["rater"], "scores": r["s"]} for r in q.get("human", [])],
                                "claude_dims": {d: v["w"] for d, v in q["claude"].items()} if "claude" in q else None,
                                "astra": q["astra"]["s"] if "astra" in q else None}
                for j in (0, 1, 2) for q in [PW["D"].get(f"{s}/{pid}-{j}")] if q}}


# ---------------------------------------------------------------- 原理
def method():
    dim_rows = []
    for d in DIM_ZH:
        n = {s: sum(1 for e in E2[s].values() for it in e["items"] if it["dim"] == d) for s in SUITES}
        grp = "质量" if d in QUALITY else "遵循"
        dim_rows.append([(DIM_ZH[d], "nw"), (grp, "nw"), (WHAT[d], ""),
                         (str(n["t2v"]) if n["t2v"] else "—", "n"), (str(n["i2v"]) if n["i2v"] else "—", "n")])
    dims = table([("维度", ""), ("分组", ""), ("检查什么", ""), ("T2V 项数", "n"), ("I2V 项数", "n")], dim_rows)
    set_rows = []
    for m in MODELS:
        set_rows.append([(f"{dot(m)} {esc(m['name'])}", "nw"), (f'<span class="mono">{esc(m["api"])}</span>', "nw"),
                         (esc(m["settings"]), ""), (esc(m["sampling"]), ""), (esc(m["generated"]), "nw")])
    for m in VIDEO_ONLY:
        set_rows.append([(f"{dot(m)} {esc(m['name'])}", "nw"),
                         (f'<span class="mono">{esc(m["api"])}</span>', "nw"), (esc(m["settings"]), ""),
                         (esc(m["sampling"]), ""), (esc(m["generated"]), "nw")])
    sett = table([("模型", ""), ("API 模型名", ""), ("生成设置", ""), ("采样", ""), ("生成时间", "")], set_rows)
    body = f"""<section class="hero small"><div class="wrap">
{kick("Method · 原理")}<h1>原理</h1>
<p class="lead">两个模型用同一套题目各生成 3 个视频，同题同号的两个视频配成一对，由三种评审分别盲评；下半页是只用于 Kling 4.0 单模型评分的逐项检查表。</p>
</div></section>
<section class="section tight"><div class="wrap">
{kick("Pairwise · 成对盲评")}<h2>成对盲评</h2>
<figure class="inimg" style="max-width:100%"><img src="{SHARED}pw/fig2_pipeline.png" alt="评测流程" loading="lazy"><figcaption>实线框为两个模型共用的题库与视频，虚线框为三种相互独立的评审。</figcaption></figure>
<ul class="list">
<li><b>配对。</b>同一道题、同一样本号的 MAGI-2 视频与 Kling 4.0 视频为一对。Kling 4.0 的样本 2 生成时用 v1 提示词（没有“一镜到底”一句），因此三种评审的共同比较集是样本 0、1 的 {sum(PW["A"]["suites"][s]["n_pairs_common"] for s in SUITES)} 对；样本 2 的 40 对只有 GPT-6.3 Astra 评过，单独报告。</li>
<li><b>人工盲评。</b>6 名评审在网页上看两个视频并排播放，不知道哪个是哪个模型，左右随机；对整体、画面质量、运动与物理、提示词遵循四项各打五档（一方明显更好、略好、差不多、另一方略好、明显更好），评了样本 0、1 的 80 对，每对 3 人；每人另有 3 对重复出现，用来检查同一个人前后是否一致。</li>
<li><b>Claude Opus 5.5。</b>每对由一个独立的子代理判断，看不到模型名和人工评分。每段视频看 16 张静帧与 4 组连拍（I2V 另附输入图），在 12 个维度上逐一比较；每个维度两种左右顺序各问一次，同向或一方持平时取该方向，相反时记为持平。镜头运动由工具测量后计入“镜头与风格”。一对的整体倾向是 12 个维度判定之和的符号；分项时维度归入画面质量、运动与物理、提示词遵循三项。</li>
<li><b>GPT-6.3 Astra。</b>单名评审，每段视频看 8 帧，按与人工相同的四项五档打分，只评一种顺序；评了全部 120 对（含样本 2）。</li>
<li><b>胜率与统计。</b>胜率 = 判为更好的对数 + 一半持平，除以对数；两个模型的胜率相加为 100%。区间按提示词聚类 bootstrap（B = 2000），另按题做精确双侧符号检验。人工、Claude 与 Astra 之间的一致率只计双方都判出胜负的对，并与“总猜人工多数一方”的基线比较。</li>
</ul>
{kick("Setup · 设置")}<h2 class="mt">被测模型与设置</h2>
{sett}
</div></section>
<section class="section alt"><div class="wrap">
{kick("Checklist · 检查表")}<h2>附：逐项检查表（Kling 4.0 单模型评分）</h2>
<p class="sub">在成对盲评之前，Kling 4.0 先用下面的逐项检查表单独评过分，结果见<a href="kling.html">Kling 4.0 检查表</a>；两个模型的对比不使用这套分数。</p>
<h3>为什么要逐项检查</h3>
<p>现有的视频生成评测大多用专门模型逐维度打连续分 {cite("vbench", "vbenchpp", "evalcrafter")}，或给整段视频一个总分 {cite("videoscore", "uve")}。这样评测新模型至少有三个不足：</p>
<ul class="list">
<li><b>定位不到失败。</b>连续分或整段分数降低时，看不出是哪一条要求没做到：是事件没发生、顺序错了、镜头没按要求运动，还是手指多了一根。</li>
<li><b>一个失败重复扣分。</b>一个缺失的事件既让“动作”维度失分，又让与之相关的物理、交互维度失分；维度之间因此相关，总分把同一个错误计了几次。</li>
<li><b>没有区间。</b>同一条提示词多次生成的视频差别很大，只给点估计时，模型之间的差距和抽样波动混在一起 {cite("miller2024")}。</li>
</ul>

<h3>题库与检查表</h3>
<p class="sub">20 条 T2V 与 20 条 I2V 提示词，每条附一份逐项的检查表，共 {KN['nitems']} 项。</p>
<ul class="list">
<li><b>一项一事实，一项一维度。</b>每个检查项只陈述一件可以从画面判断的事，并只属于一个维度；一处错误（例如多出一根手指）只在一个维度扣分。</li>
<li><b>“是”总表示通过。</b>所有检查项都写成通过时为真的陈述；judge 只有在画面中清楚可见时才回答“是”，看不见或不确定时回答“否”。</li>
<li><b>条件式物理项。</b>与要求事件相关的物理项写成“当……时，……”（例如“球弹起时，每次弹起都比上一次低”），事件没有发生时判为通过；事件是否发生只在“动作与事件”（I2V 为“文本要求的变化”）中计分。</li>
<li><b>结构项只问看得见的错误。</b>例如“没有多出、缺少或粘连的腿”：被水面挡住的腿不算错误。</li>
<li><b>事件、顺序与计数。</b>事件项由 judge 给出事件首次出现的帧，未出现记为 −1；提示词要求先后顺序时，顺序项由各事件的首帧推出（全部出现且帧号不减），不再调用 judge。计数项由 judge 报出看到的数目，再与要求的数目比较。</li>
<li><b>镜头运动由工具测量。</b>judge 难以从抽出的帧中区分上下摇、推拉与左右摇，因此镜头项由 VBench-I2V 的 CoTracker 镜头分类 {cite("vbenchpp", "cotracker")} 与 RANSAC 全局运动拟合 {cite("ransac")} 判定；要求镜头固定时，以全局拟合为准。</li>
<li><b>通用项。</b>每道题都带同样的画面质量（4 项）、时序一致性（5 项）与运动质量（3 项）检查项，I2V 另有“第一帧与输入图一致”一项；运动幅度项按要求的运动幅度选用三种写法之一。</li>
</ul>
<h3>十三个维度</h3>
{dims}
<p class="note">T2V 与 I2V 各用其中十个维度。I2V 的输入图取自 VBench-I2V 图集 {cite("vbenchpp")}。v2 题库在 v1 每条提示词末尾加一句 “One continuous shot, no cuts.”，题号、检查表与输入图都不变。</p>

{kick("Scoring · 评分")}<h2 class="mt">评分</h2>
<div class="steps">
<div class="card"><h4>抽帧</h4><p>从首帧到末帧均匀抽取 16 帧，长边缩放到 768 像素，JPEG 质量 85。</p></div>
<div class="card"><h4>每个维度一次调用</h4><p>输入系统说明、I2V 的输入图、16 帧与本维度的检查项；画面质量、时序一致性与运动质量另附 v1 英文提示词。</p></div>
<div class="card"><h4>逐项回答</h4><p>judge 以 JSON 回答每一项的是/否与依据的帧，事件项给出首次出现的帧，计数项给出数目。</p></div>
<div class="card"><h4>工具与推导</h4><p>镜头项由 CoTracker 与 RANSAC 测量，顺序项由事件帧推出，都不调用 judge。</p></div>
<div class="card"><h4>计分</h4><p>视频在某维度的得分为通过占比；维度分对视频平均；总分对维度平均。</p></div>
</div>
<p class="note">其余维度不附提示词：它们的检查项已写明要检查的内容，避免 judge 按提示词去解读含糊的画面。同一视频各次调用的前缀相同，后几次调用的帧可以命中服务商的提示词缓存。只含工具项或顺序项的维度不调用 judge。</p>
<h3>计分</h3>
<p>一个视频在某维度的得分是它在该维度通过的检查项占比；维度分是该维度所有视频得分的平均；总分是全部维度分的平均，质量分是画面质量、时序一致性、运动质量、物理合理性与结构保真五个维度的平均，遵循分是其余五个维度的平均。所有分数按百分制报告。</p>
<h3>统计方法</h3>
<p>区间采用按提示词聚类的 Poisson bootstrap {cite("efron1979")}：每次重抽样给每条提示词一个 Poisson(1) 权重，按权重重算各维度的加权平均，共 B = 2000 次，随机种子固定为 0，取 2.5% 与 97.5% 分位数。权重只取决于提示词，同一提示词在各维度中权重相同，因此总分的区间计入了维度之间通过共享提示词产生的相关。比较两版提示词时，同一提示词在两组中使用同一组权重，得到配对差值的区间；另按题做精确双侧符号检验，相差不到 0.05 分记为持平。同一提示词几个视频之间的一致程度用单因素随机效应的组内相关系数 ICC(1) 衡量。</p>

<p class="note">检查表的 judge 为 DeepSeek Flash V4.1-1017（API 模型名 <span class="mono">deepseek-flash</span>）{cite("deepseekapi", "deepseekvision")}，评分的模型用同一组 judge 设置。{esc(K['name'])} 默认开启智能分镜，接口没有关闭的开关 {cite("klingguide")}；它的 T2V 与 I2V 接口也没有音频参数 {cite("klingapi")}；judge 只看画面。</p>

{kick("References · 参考文献")}<h2 class="mt">参考文献</h2>
<ol class="refs">{''.join(f'<li id="ref-{i + 1}">{esc(BIB[k][0])}' + (f' <a href="{esc(BIB[k][1])}">{esc(BIB[k][1])}</a>' if BIB[k][1] else '') + '</li>' for i, k in enumerate(REF_ORDER))}</ol>
</div></section>"""
    page("method.html", "原理 · 视频生成评测", body, "MAGI-2 与 Kling 4.0 成对盲评的方法（人工、Claude Opus 5.5、GPT-6.3 Astra），以及 Kling 4.0 单模型检查表的设计与计分")


# ---------------------------------------------------------------- 结果
def dim_chart(s):
    """Each model's dimension scores (dots) with the 95% intervals (whiskers), like Fig. 1b of the report."""
    labels = [("total", "总分"), ("quality", "质量分"), ("adherence", "遵循分")] + [(d, DIM_ZH[d]) for d in DIMS[s]]
    W, left, right, top, rh = 760, 112, 56, 8, 26
    H = top + rh * len(labels) + 30
    x0, x1, lo = left, W - right, 40  # axis from 40 to 100
    step = 8 if len(MODELS) > 1 else 0

    def sx(v):
        return x0 + (x1 - x0) * (100 * max(v, lo / 100) - lo) / (100 - lo)

    out = []
    for g in range(lo, 101, 10):
        x = x0 + (x1 - x0) * (g - lo) / (100 - lo)
        out.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{H - 24}"/>'
                   f'<text x="{x:.1f}" y="{H - 8}" text-anchor="middle">{g}</text>')
    for i, (k, lab) in enumerate(labels):
        y = top + rh * i
        if i == 3:
            out.append(f'<line class="ref" x1="0" x2="{W}" y1="{y - 1:.1f}" y2="{y - 1:.1f}"/>')
        out.append(f'<text class="cat{" b" if i < 3 else ""}" x="{left - 10}" y="{y + rh / 2 + 4:.1f}" text-anchor="end">{lab}</text>')
        for j, m in enumerate(MODELS):
            mm = main_of(m, s)
            r = mm["totals"][k] if k in mm["totals"] else mm["dims"].get(k)
            if not r:
                continue
            ym = y + rh / 2 + (j - (len(MODELS) - 1) / 2) * step
            if r.get("ci"):
                c0, c1 = r["ci"]
                out.append(f'<line class="whisker" x1="{sx(c0):.1f}" x2="{sx(c1):.1f}" y1="{ym:.1f}" y2="{ym:.1f}"/>')
            out.append(f'<circle class="{m["cls"]}" cx="{sx(r["score"]):.1f}" cy="{ym:.1f}" r="5"/>')
            if len(MODELS) == 1:
                out.append(f'<text class="val" x="{x1 + 6}" y="{ym + 4:.1f}">{p1(r["score"])}</text>')
    legend = "".join(f'<li><i class="{m["cls"]}-bg round"></i>{esc(m["name"])}（点为得分，线为 95% 区间）</li>' for m in MODELS)
    return (f'<div class="chartw"><svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{SN[s]} 各维度得分与 95% 区间">'
            + "".join(out) + f'</svg></div><ul class="legend">{legend}</ul>')


def main_table(s):
    rows = []
    for k, lab in TOT:
        rows.append([(f"<b>{lab}</b>", "nw")] + [(f'<b>{p1(main_of(m, s)["totals"][k]["score"])}</b> <span class="sec">{ci1(main_of(m, s)["totals"][k]["ci"])}</span>', "n") for m in MODELS] + [("", "n")])
    rows[-1] = (' class="grp"', rows[-1])
    for d in DIMS[s]:
        cells = []
        for m in MODELS:
            r = main_of(m, s)["dims"][d]
            cells.append((f'{p1(r["score"])} <span class="sec">{ci1(r["ci"])}</span>', "n"))
        r0 = main_of(K, s)["dims"][d]
        rows.append([(DIM_ZH[d], "nw")] + cells + [(f"{r0['prompts']} / {r0['videos']}", "n sec")])
    head = [("指标", "")] + [(f"{esc(m['name'])} 得分{UP} [95% 区间]", "n") for m in MODELS] + [("题数 / 视频数", "n")]
    return table(head, [r if isinstance(r, tuple) else ("", r) for r in rows])


def heat(s, m):
    head = [("题", "")] + [(DIM_ZH[d], "c rot") for d in DIMS[s]] + [("总分", "n")]
    rows = []
    for pid in sorted(E2[s]):
        pd = prompt_dims(m, s, pid)
        cells = []
        for d in DIMS[s]:
            x = pd.get(d)
            cells.append(("–", "c sec") if x is None else (f'<span class="hm" style="--x:{1 - x:.3f}">{100 * x:.0f}</span>', "c"))
        rows.append([(f'<a href="p/{pid}.html">{pid}</a>', "nw")] + cells + [(p1(prompt_total(m, s, pid)), "n best")])
    return table(head, rows, cls="heat")


def kind_table():
    rows = []
    for k, name in KIND:
        cells = []
        for s in SUITES:
            x = K["A"]["suites"][s]["pass_by"].get(f"kind:{k}")
            cells += [(str(x["n"]) if x else "—", "n sec"), (p1(x["pass"]) if x else "—", "n")]
        rows.append([(name, "nw")] + cells)
    rows[-1] = (' class="grp"', rows[-1])
    for f, name in CAMF:
        cells = []
        for s in SUITES:
            x = K["A"]["suites"][s]["camera"]["pass_by_family"].get(f)
            cells += [(str(x["n"]) if x else "—", "n sec"), (p1(x["pass"]) if x else "—", "n")]
        rows.append([(f"镜头要求：{name}", "nw")] + cells)
    return table([("检查项类型", ""), ("T2V 判定数", "n"), (f"T2V 通过率{UP}", "n"), ("I2V 判定数", "n"),
                  (f"I2V 通过率{UP}", "n")], rows)


def allfail():
    rows = []
    for s in SUITES:
        ids = K["A"]["suites"][s]["all_fail_items"]
        for n, iid in enumerate(ids):
            pid = iid.split(".")[0]
            it = next(i for i in E2[s][pid]["items"] if i["id"] == iid)
            rows.append((' class="grp"' if n == len(ids) - 1 else "",
                         [(SN[s] if n == 0 else "", "nw"), (f'<a href="p/{pid}.html">{pid}</a>', "nw"), (DIM_ZH[it["dim"]], "nw"),
                          (esc(it.get("zh") or it["q"]), ""), (KIND_SHORT[it["kind"]], "nw sec")]))
    return table([("题库", ""), ("题", ""), ("维度", ""), ("检查项", ""), ("类型", "")], rows)


def version_table():
    rows = []
    for s in SUITES:
        ver = K["A"]["suites"][s]["version"]
        keys = [(k, lab, "totals") for k, lab in TOT] + [(d, DIM_ZH[d], "dims") for d in DIMS[s]]
        for n, (k, lab, grp) in enumerate(keys):
            a, b = ver["v1"][grp][k], ver["v2"][grp][k]
            pr = ver["paired"][grp][k]
            hit = excl0(pr.get("ci"))
            rows.append((' class="grp"' if n == len(keys) - 1 else "",
                         [(SN[s] if n == 0 else "", "nw"), (f"<b>{lab}</b>" if grp == "totals" else lab, "nw"),
                          (p1(a["score"]), "n"), (p1(b["score"]), "n"),
                          (f'<span class="{"best" if hit else ""}">{sg(pr["diff"])}</span> <span class="sec">{ci1(pr.get("ci"))}</span>', "n")]))
    return table([("题库", ""), ("指标", ""), (f"v1{UP}", "n"), (f"v2{UP}", "n"), ("v2 − v1 [95% 区间]", "n")], rows)


def spread_chart(s):
    sp = K["A"]["suites"][s]["spread"]["per_prompt"]
    pids = sorted(sp, key=lambda p: sum(sp[p]) / 3)
    W, left, right, top, bottom = 760, 36, 8, 10, 200
    lo = 0.4
    sy = lambda v: bottom - (bottom - top) * (v - lo) / (1 - lo)
    gw = (W - left - right) / len(pids)
    out = []
    for g in (40, 50, 60, 70, 80, 90, 100):
        y = sy(g / 100)
        out.append(f'<line class="grid" x1="{left}" x2="{W - right}" y1="{y:.1f}" y2="{y:.1f}"/>'
                   f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{g}</text>')
    vers = {v["p"] + "-" + str(v["s"]): v["ver"] for v in K["D"]["suites"][s]["videos"]}
    for i, p in enumerate(pids):
        cx = left + gw * (i + 0.5)
        mean = sum(sp[p]) / 3
        out.append(f'<line class="whisker" x1="{cx - gw * 0.3:.1f}" x2="{cx + gw * 0.3:.1f}" y1="{sy(mean):.1f}" y2="{sy(mean):.1f}"/>')
        for j, v in enumerate(sp[p]):
            filled = vers[f"{p}-{j}"] == "v2"
            out.append(f'<circle class="{K["cls"]}{"" if filled else " hollow"}" cx="{cx + (j - 1) * 3:.1f}" cy="{sy(max(v, lo)):.1f}" r="3.6"/>')
        out.append(f'<a href="p/{p}.html"><text class="tick" x="{cx:.1f}" y="{bottom + 16}" text-anchor="middle">{p}</text></a>')
    return (f'<div class="chartw"><svg class="chart" viewBox="0 0 {W} {bottom + 24}" aria-label="{SN[s]} 每题 3 个视频的总分">'
            + "".join(out) + "</svg></div>")


def cost_table():
    rows = []
    for s in SUITES:
        a = K["A"]["suites"][s]
        k, j = a["kling"], a["judge"]
        rows.append([(SN[s], "nw"), (str(k["videos"]), "n"), (f"{k['units']:.0f}", "n"), (f"{k['units'] * K['cny_per_unit']:,.0f} 元", "n"),
                     (f"{k['sec']['median']:.0f} 秒 <span class='sec'>[{k['sec']['q1']:.0f}, {k['sec']['q3']:.0f}]</span>", "n"),
                     (f"{k['sec']['max']:.0f} 秒", "n"), (str(j["calls"]), "n"),
                     (f"{100 * j['cache_hit'] / j['prompt_tokens']:.1f}%", "n"), (f"${j['cost']:.3f}", "n"),
                     (f"{j['sec']['median']:.1f} 秒", "n")])
    return table([("题库", ""), ("视频数", "n"), ("计费单位", "n"), ("生成费用 ↓", "n"), ("生成时间中位数 ↓ [四分位]", "n"),
                  ("最长 ↓", "n"), ("judge 调用", "n"), (f"缓存命中{UP}", "n"), ("judge 费用 ↓", "n"), ("单次调用中位数 ↓", "n")], rows)


def results():
    claims = table([("厂商声称", ""), ("本站的对应观测", ""), ("判定", "")], [
        [("大幅度动态与复杂运镜稳定流畅，高速运动与大幅镜头运动中保持画面稳定", ""),
         (f"高运动幅度题目的运动质量为 {KN['TVmotionlvlhigh']}（T2V）与 {KN['IVmotionlvlhigh']}（I2V），时序一致性为 {KN['TVtemporallvlhigh']} 与 {KN['IVtemporallvlhigh']}，与全部题目的水平相当", ""), ("一致，可归因", "nw")],
        [("智能分镜默认开启，模型自行组织镜头", ""),
         (f"不要求一镜到底时，{KN['TVvisvone']}/{KN['TVnvone']} 个 T2V 视频出现了切镜；提示词要求一镜到底后为 {KN['TVvisvtwo']}/{KN['TVnvtwo']}", ""), ("一致，可归因", "nw")],
        [("对镜头运动与多镜头调度的理解进一步增强", ""),
         (f"相对上一代的改进；本站测得镜头项通过 {KN['TVkindcamera']}%（T2V）与 {KN['IVkindcamera']}%（I2V）", ""), ("无法检验", "nw")],
        [("提示词理解进阶", ""), (f"相对上一代的改进；T2V 遵循分 {KN['TVadherence']}、I2V 遵循分 {KN['IVadherence']}", ""), ("无法检验", "nw")],
        [("画面真实感与人物表现进一步提升", ""), ("相对上一代的改进", ""), ("无法检验", "nw")],
        [("30 秒原生直出；全能参考与多关键帧；音频与口型同步；4K 与 HDR；多语种文字生成", ""),
         ("只生成了 720p、10 秒、单张首帧的视频，judge 只看画面", ""), ("超出测量范围", "nw")],
        [("—", ""), (f"I2V 的文本要求的变化只有 {KN['IVtextchange']}，低运动幅度题的小幅运动项只通过 {KN['IVgensmall']}%；顺序项只通过 {KN['TVkindorder']}% 与 {KN['IVkindorder']}%", ""), ("无对应声称", "nw")],
    ])
    t02_v1 = next(v for v in VID[K["id"], "t2v", "t02"] if v["ver"] == "v1")
    t02_v2 = VID[K["id"], "t2v", "t02"][0]
    pair = f"""<div class="vgrid two">
<div class="vcard">{video_tag(K, "t2v", t02_v1["v"])}<p class="vcap"><b>t02 · v1 提示词</b> 从全景切到特写再切回</p></div>
<div class="vcard">{video_tag(K, "t2v", t02_v2["v"])}<p class="vcap"><b>t02 · v2 提示词</b> 末尾加上 “One continuous shot, no cuts.”，一镜到底</p></div>
</div>"""
    T, I = main_of(K, "t2v")["totals"], main_of(K, "i2v")["totals"]
    body = f"""<section class="hero small"><div class="wrap">
{kick("Single model · 单模型")}<h1>Kling 4.0 检查表</h1>
<p class="lead">{esc(K['name'])} 单独用逐项检查表评分的结果：得分、最常做不到的要求、镜头运动、“一镜到底”的影响、同一提示词视频之间的差别与评测成本。两个模型的对比见<a href="results.html">结果</a>。</p>
<div class="ctas"><a class="more" href="{pdf(K)}">技术报告（PDF）</a></div>
</div></section>
<section class="section tight" id="main"><div class="wrap">
{kick("Scores · 得分")}<h2>得分</h2>
<p class="sub">{esc(K['name'])} 的 T2V 总分为 {KN['TVtotal']}（95% 区间 [{KN['TVtotalCI']}]），I2V 为 {KN['IVtotal']}（[{KN['IVtotalCI']}]）。T2V 的质量分与遵循分接近，I2V 的遵循分低于质量分。</p>
<div class="tiles three">
<div class="card"><p class="k">T2V 总分</p><p class="v">{p1(T['total']['score'])}</p><p>质量分 {p1(T['quality']['score'])}，遵循分 {p1(T['adherence']['score'])}</p></div>
<div class="card"><p class="k">I2V 总分</p><p class="v">{p1(I['total']['score'])}</p><p>质量分 {p1(I['quality']['score'])}，遵循分 {p1(I['adherence']['score'])}</p></div>
<div class="card"><p class="k">最低的维度</p><p class="v">{KN['IVtextchange']}</p><p>I2V 的文本要求的变化，区间 [{KN['IVtextchangeCI']}]</p></div>
</div>
<h3>文生视频（T2V）</h3>
{dim_chart("t2v")}
{main_table("t2v")}
<h3>图生视频（I2V）</h3>
{dim_chart("i2v")}
{main_table("i2v")}
<p class="note">{LEGEND}。得分为百分制（通过的检查项占比 × 100），方括号内为按提示词聚类 bootstrap 的 95% 区间（B = 2000）。题数与视频数只表示规模。时序一致性在两套题库上都在 96 以上，T2V 的属性绑定为 {KN['TVattribute']}；动作与事件、镜头与风格以及 I2V 的文本要求的变化区间较宽，失分集中在少数题目上。</p>
</div></section>
<section class="section" id="prompts"><div class="wrap">
{kick("Per prompt · 逐题")}<h2>逐题得分</h2>
<p class="sub">每格为该题 3 个视频在该维度得分的平均（↑ 越高越好），颜色越深失分越多；“–”表示该题没有这个维度的检查项。点题号查看视频与逐项判定。</p>
<h3>文生视频（T2V）</h3>
{heat("t2v", K)}
<h3>图生视频（I2V）</h3>
{heat("i2v", K)}
</div></section>
<section class="section" id="kind"><div class="wrap">
{kick("Check items · 检查项")}<h2>哪些要求最常做不到</h2>
<p class="sub">按维度看，失分最多的是多步事件的完成与先后顺序，以及 I2V 中提示词要求的小幅变化；单项不通过次数最多的是通用项“每一帧都清晰”，主要来自运动模糊。</p>
{kind_table()}
<p class="note">判定数 = 检查项 × 视频，只表示规模；通过率为通过的判定占比（%）{UP}。下半部分是镜头项按要求的运动类型分组的结果。</p>
<div class="tiles">
<div class="card"><p class="k">顺序项</p><p class="v">{KN['TVkindorder']}% / {KN['IVkindorder']}%</p><p>T2V / I2V。事件项通过 {KN['TVkindevent']}% 与 {KN['IVkindevent']}%：事件本身常能出现，但多步事件的先后与完成度更难满足。</p></div>
<div class="card"><p class="k">I2V 的专项</p><p class="v">{KN['IVsrcprompt']}%</p><p>I2V 专项的通过率，通用项为 {KN['IVsrcgeneric']}%；T2V 两者接近（{KN['TVsrcprompt']}% 与 {KN['TVsrcgeneric']}%）。失分集中在提示词要求的小幅变化上；低运动幅度题的通用运动质量项“小幅运动看得见”也只通过 {KN['IVgensmall']}%。</p></div>
<div class="card"><p class="k">“每一帧都清晰”</p><p class="v">{KN['TVgensharp']}% / {KN['IVgensharp']}%</p><p>T2V / I2V 的通过率。judge 的不通过理由中，T2V 的 {KN['TVsharpfail']} 次全部、I2V 的 {KN['IVsharpfail']} 次中有 {KN['IVsharpblur']} 次提到运动模糊；这一项不区分拍摄中正常的运动模糊与生成缺陷。</p></div>
<div class="card"><p class="k">镜头运动</p><p class="v">{KN['TVkindcamera']}% / {KN['IVkindcamera']}%</p><p>T2V / I2V 的镜头项通过率。最弱的是 T2V 的左右摇（{KN['TVcampan']}%）与 I2V 的固定镜头（{KN['IVcamstatic']}%）。</p></div>
</div>
<h3>3 个视频都没有通过的检查项</h3>
{allfail()}
<p class="note">T2V 共 {KN['TVallfail']} 项（全部 {KN['TVnitems']} 项），I2V 共 {KN['IVallfail']} 项（全部 {KN['IVnitems']} 项）。</p>
</div></section>
<section class="section alt" id="cuts"><div class="wrap">
{kick("One continuous shot · 切镜")}<h2>“一镜到底”这句话改变了什么</h2>
<p class="sub">{esc(K['name'])} 默认开启智能分镜，接口没有开关。{cuts_line()}</p>
{pair}
<p>我们用三种方式检查切镜：检查表的时序项“相邻帧之间没有突然跳变、切镜或换场景”，帧差检测器，以及对任一方式标出的视频逐帧查看。逐帧查看确认 v1 的 T2V 视频中有 {KN['TVvisvone']} 个（t02、t10、t14）从全景切到特写再切回，其余被标出的视频都不是切镜。judge 没有判出任何 v2 视频；帧差检测器只标出 t12 的 1 个 v2 视频，逐帧查看为人物掠过镜头，不是切镜。</p>
<p><b>两版提示词的得分差大多在抽样波动的范围内。</b>v2 与 v1 的总分之差在 T2V 上为 {KN['TVdifftotal']}（[{KN['TVdifftotalCI']}]），在 I2V 上为 {KN['IVdifftotal']}（[{KN['IVdifftotalCI']}]），区间都包含 0。两套题库共 {KN['cin']} 个配对差值中，只有 T2V 的遵循分与镜头与风格这 {KN['ciexcl']} 个的区间不含 0（表中加粗）。按题的符号检验也不显著：T2V 有 {KN['TVsignbetter']} 题 v2 更好、{KN['TVsignworse']} 题更差、{KN['TVsignties']} 题持平（p = {KN['TVsignp']}），I2V 为 {KN['IVsignbetter']}、{KN['IVsignworse']}、{KN['IVsignties']}（p = {KN['IVsignp']}）。</p>
{version_table()}
<p class="note">v1 为每题的样本 2（20 个视频），v2 为样本 0 与 1（40 个视频）；两版使用同一份检查表，同一提示词在两组中使用同一组 bootstrap 权重。{LEGEND}。</p>
</div></section>
<section class="section" id="spread"><div class="wrap">
{kick("Spread · 同题差异")}<h2>同一提示词的三个视频差多少</h2>
<p class="sub">两个 v2 视频的总分相差中位数为 {KN['TVabsdiffvtwo']} 分（T2V）与 {KN['IVabsdiffvtwo']} 分（I2V）；只看这两个视频，组内相关系数为 {KN['TViccvtwo']} 与 {KN['IViccvtwo']}。T2V 的组内相关系数更低，是因为它的题目之间差别更小，而不是同一题目的视频差别更大。</p>
<h3>文生视频（T2V） · ICC(1) = {KN['TVicc']}</h3>
{spread_chart("t2v")}
<h3>图生视频（I2V） · ICC(1) = {KN['IVicc']}</h3>
{spread_chart("i2v")}
<ul class="legend"><li><i class="{K['cls']}-bg round"></i>v2 提示词的两个视频</li><li><i class="hollow-bg round"></i>v1 提示词的视频</li><li><i class="line"></i>3 个视频的平均</li></ul>
<p class="note">每列为一道题，按 3 个视频的平均排序。三个视频的极差中位数为 {KN['TVrangemed']} 与 {KN['IVrangemed']} 分，最大为 {KN['TVrangemax']} 分（{KN['TVrangemaxp']}）与 {KN['IVrangemax']} 分（{KN['IVrangemaxp']}）；{KN['TVunanimous']}% 与 {KN['IVunanimous']}% 的检查项在三个视频上结果相同。每个检查项只有一次 judge 判断，这里的差别既包含视频本身的不同，也包含 judge 对相近画面判断的不一致。维度之间按视频计算的相关绝对值最大为 {KN['TVcorrmax']}（T2V，{KN['TVcorrmaxa']}与{KN['TVcorrmaxb']}）与 {KN['IVcorrmax']}（I2V，{KN['IVcorrmaxa']}与{KN['IVcorrmaxb']}），都低于 0.8 的合并阈值。</p>
</div></section>
<section class="section alt" id="claims"><div class="wrap">
{kick("Vendor claims · 厂商声称")}<h2>厂商的声称与观测</h2>
<p class="sub">在能测量的范围内，{esc(K['name'])} 关于大幅运动稳定的声称与观测一致，默认智能分镜带来的切镜与其文档一致；多步事件的完成与先后顺序、I2V 中提示词要求的小幅变化是厂商没有提到的短板。</p>
{claims}
<p class="note">“一致，可归因”只表示观测上的一致，不是因果：无法确定某个结果来自哪一项技术改进。声称的出处见技术报告。</p>
</div></section>
<section class="section" id="cost"><div class="wrap">
{kick("Cost · 成本")}<h2>成本与效率</h2>
<p class="sub">评测的成本几乎全部在生成：{KN['videos']} 个视频按官方价计 {KN['klingcny']} 元，judge 评分约 {KN['jcostcny']} 元（${KN['jcost']}，{KN['calls']} 次调用）。</p>
{cost_table()}
<p class="note">↓ 越低越好。{esc(K['price'])}；生成时间为任务从创建到完成的时间，含平台排队。judge 费用按 DeepSeek 官方美元闲时价计算；同一视频的各次调用共享前缀，缓存命中使输入费用降到不命中时的一小部分。</p>
<h3>局限性</h3>
<ul class="list">
<li><b>judge 误差不在区间内。</b>所有分数来自一个 judge 模型的单次判断；区间只反映题目抽样带来的变化，也没有用人工标注对照 judge 的判断。</li>
<li><b>题目数量有限。</b>每套题库 20 道题，部分维度的区间宽于 20 个百分点。</li>
<li><b>两版提示词混合。</b>{esc(K['name'])} 每道题的第 3 个视频用 v1 提示词，主要结果合并了两版。</li>
<li><b>judge 只看 16 帧。</b>相邻两帧相隔约 {KN['framegap']} 秒，更短的事件与闪烁不在它的输入中。</li>
<li><b>设置范围。</b>只评测了 720p、10 秒、SDR 的视频；音频、更长时长、多参考生成与编辑不在范围内。</li>
</ul>
</div></section>"""
    page("kling.html", "Kling 4.0 检查表 · 视频生成评测", body,
         f"{K['name']} 在 T2V_Eval 核心题库上的得分（T2V {KN['TVtotal']}，I2V {KN['IVtotal']}）、逐题得分、检查项类型、一镜到底、同题差异与成本")


# ---------------------------------------------------------------- assets, data
ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#1d1d1f"/>'
        '<path d="M12.5 9.5v13l10.5-6.5z" fill="#f5f5f7" stroke="#f5f5f7" stroke-width="1.6" stroke-linejoin="round"/></svg>')


ICON_BAI = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="6" fill="#001e42"/>'
            '<path d="M12.5 8.5v12l9.5-6z" fill="#fff"/><rect x="6" y="25" width="20" height="2.5" fill="#e60028"/></svg>')


def assets():
    a = os.path.join(OUT, "assets")
    shutil.rmtree(a, ignore_errors=True)
    os.makedirs(a)
    shutil.copy(os.path.join(HERE, "assets", "bai.css" if THEME == "bai" else "style.css"), os.path.join(a, "style.css"))
    shutil.copy(os.path.join(HERE, "assets", "app.js"), a)
    open(os.path.join(a, "icon.svg"), "w").write(ICON_BAI if THEME == "bai" else ICON)


def data(prompt_rows):
    models = []
    for m in MODELS:
        models.append({
            "id": m["id"], "name": m["name"], "vendor": m["vendor"], "api_model": m["api"], "checklist_scored": True, "evaluated": m["date"],
            "settings": m["settings"], "sampling": m["sampling"], "report": m["pdf"],
            "scores": {s: {"totals": main_of(m, s)["totals"], "dims": main_of(m, s)["dims"]} for s in SUITES},
            "videos": [{"suite": s, "prompt": pid, "sample": v["s"], "prompt_version": v["ver"],
                        "file": media(m, s, v["v"], "mp4"), "total": v["total"], "dims": v["dims"], "items": v["items"]}
                       for s, pid in ORDER for v in VID[m["id"], s, pid]],
        })
    for m in VIDEO_ONLY:
        models.append({"id": m["id"], "name": m["name"], "vendor": m["vendor"], "api_model": m["api"], "checklist_scored": False,
                       "settings": m["settings"], "sampling": m["sampling"], "generated": m["generated"],
                       "videos": [{"suite": s, "prompt": pid, "sample": k, "prompt_version": m["prompt_version"],
                                   "file": media(m, s, f"{pid}-{k}.mp4", "mp4")}
                                  for s, pid in ORDER for k in VONLY.get((m["id"], s, pid), [])]})
    comparison = {s: {ev: {"pairs": d["n"], "magi2_better": d["magi"], "tie": d["tie"], "kling40_better": d["kling"],
                           "magi2_winrate": d["magi_winrate"], "kling40_winrate": round(1 - d["magi_winrate"], 6),
                           "magi2_winrate_ci95": d["ci"]}
                      for ev in ("human", "claude", "astra", "astra120") for d in [PW["A"]["suites"][s]["lean"][f"{ev}/overall"]]}
                  for s in SUITES}
    out = {"date": DATE, "benchmark": "T2V_Eval core suites: 20 T2V + 20 I2V prompts",
           "comparison": {"models": ["magi-2", "kling-4.0"],
                          "method": "pairwise blind review of same-prompt same-sample video pairs by human raters, Claude Opus 5.5 "
                                    "(12 dimensions, both orders) and GPT-6.3 Astra (4 items); win rate = (better + tie/2) / pairs; "
                                    "common set = samples 0 and 1 (80 pairs); astra120 adds sample 2 (Kling 4.0 on the v1 prompt); "
                                    "95% CI = prompt-clustered bootstrap, B=2000",
                          "overall": comparison, "report": PW["pdf"]},
           "kling40_checklist": {"note": "single-model checklist scores of Kling 4.0 only (models[0].scores); not used for the comparison",
                                 "judge": "DeepSeek Flash V4.1-1017 (deepseek-flash), 16 frames, one call per dimension; camera items by CoTracker + RANSAC",
                                 "scoring": "video dim score = share of passed items; dim score = mean over videos; total = mean over dims; 95% CI = prompt-clustered Poisson bootstrap, B=2000, seed 0"},
           "prompts": prompt_rows, "models": models}
    os.makedirs(os.path.join(OUT, "data"), exist_ok=True)
    json.dump(out, open(os.path.join(OUT, "data", "results.json"), "w"), ensure_ascii=False, indent=1)


def main():
    os.makedirs(OUT, exist_ok=True)
    if not SHARED:
        for m in MODELS:
            shutil.copy(os.path.join(m["dir"], "main.pdf"), os.path.join(OUT, m["pdf"]))
        for src, f, *_ in EXTRA_PDFS:
            shutil.copy(os.path.join(REPO, src, "main.pdf"), os.path.join(OUT, f))
        os.makedirs(os.path.join(OUT, "pw"), exist_ok=True)
        for f in PW_FIGS:
            shutil.copy(os.path.join(PW["dir"], "figures", f), os.path.join(OUT, "pw", f))
    for f in [x[1] for x in EXTRA_PDFS] + [f"pw/{x}" for x in PW_FIGS]:
        if not os.path.exists(os.path.normpath(os.path.join(OUT, SHARED, f))):
            MISSING.append(f)
    for m in MODELS:
        if not os.path.exists(os.path.normpath(os.path.join(OUT, SHARED, m["pdf"]))):
            MISSING.append(m["pdf"])
    if ALT and SHARED and not os.path.exists(os.path.normpath(os.path.join(OUT, ALT))):
        MISSING.append(ALT)
    for d in ("p",) if SHARED else ("p", "data"):
        shutil.rmtree(os.path.join(OUT, d), ignore_errors=True)
    assets()
    method()  # first: it numbers the references
    index()
    prompts()
    results()
    pairwise()
    open(os.path.join(OUT, "pairwise.html"), "w").write(  # old address of the comparison, linked from chats and the report
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>结果</title>'
        '<meta http-equiv="refresh" content="0; url=results.html"><link rel="canonical" href="results.html"></head>'
        '<body><p><a href="results.html">结果</a></p></body></html>\n')
    rows = [prompt_page(i, s, pid) for i, (s, pid) in enumerate(ORDER)]
    if not SHARED:  # a theme in a subfolder uses the root's data, PDFs and media
        data(rows)
        open(os.path.join(OUT, ".nojekyll"), "w").close()
    if MISSING:
        miss = list(dict.fromkeys(MISSING))
        print(f"missing files: {len(miss)}, e.g. {miss[:3]}", file=sys.stderr)
    print("pages:", 5 + len(rows), "->", OUT)
    return 1 if MISSING else 0


if __name__ == "__main__":
    sys.exit(main())
