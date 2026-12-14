# 视频生成评测结果网站

公开网站 https://bai-ai-lab.github.io/video-eval/ （仓库 `BAI-AI-Lab/video-eval`）由这里生成，主页为 BAI Capital AI Lab 门户的版式；同样的内容另有与 `BAI-AI-Lab/coding-eval` 一致的 Apple 风格版式 https://bai-ai-lab.github.io/video-eval/classic/ （支持深色模式）。两种版式都适配手机。网站是 MAGI-2 与 Kling 4.0 两个模型的对比：两者都有的分数是成对盲评（人工、Claude Opus 5.5、GPT-6.3 Astra），各页都以它为主；Kling 4.0 单独的检查表评分放在 `kling.html`，只作单模型参考。

| 页面 | 内容 |
|---|---|
| 概览 `index.html` | 两个模型的胜率对比（三种评审 × T2V/I2V）、两个模型的生成设置、同题视频并排、要点与结论、报告列表 |
| 题目 `prompts.html`、`p/<题号>.html` | 40 条提示词（可按题库、镜头要求与运动幅度筛选），卡片标出三种评审在该题偏向哪个模型；每题页面把同号的 MAGI-2 与 Kling 4.0 视频并排，下面是每位评审的整体判断，再下面是四项的成对盲评表；最后附 Kling 4.0 的单模型检查表 |
| 原理 `method.html` | 检查表的设计、十三个维度、judge 调用、计分与统计方法、被测模型的设置、参考文献 |
| 结果 `results.html` | MAGI-2 与 Kling 4.0 的对比：胜率与区间、按题符号检验、逐题倾向热图、评审一致率、分项与位置偏好（数字来自 `reports/2026-12-13_magi-2_vs_kling-4.0_three_judges/`）；旧地址 `pairwise.html` 跳转到这里 |
| Kling 4.0 检查表 `kling.html`（不在导航） | Kling 4.0 单模型的检查表得分、逐题得分、检查项类型、一镜到底、同题差异与成本 |
| 报告 | 概览页“技术报告”一节：Kling 4.0 核心题库报告、成对盲评报告与 16 题检查表对比报告的 PDF |
| `data/results.json` | 网站用到的全部数据：提示词、检查项、每个视频的逐项判定与得分 |

## 生成

```bash
# 1. 在评测机上为模型的已评分运行做网页版视频（480p，约 0.6 MB 一个）、封面与 I2V 输入图
FFMPEG=<带 libx264 的 ffmpeg> web/site_media.sh kling-4.0 <T2V 运行目录> <I2V 运行目录> <输出目录>
# 2. 把输出目录里的 v/ 与 img/ 拷进网站仓库，再生成两种版式
python3 web/build.py <网站仓库目录> --theme bai --alt classic/index.html
python3 web/build.py <网站仓库目录>/classic --shared ../ --alt ../index.html
```

两种版式内容相同。主页是 BAI 版式（BAI Capital AI Lab 门户的藏青到绯红渐变、红色强调、编号卡片与深色页脚，`assets/bai.css`，只有浅色）；Apple 风格版式在 `classic/`（`assets/style.css`，与 coding-eval 一致，支持深色模式）。`--shared ../` 让 `classic/` 的页面直接用根目录的视频、图片、`data/results.json` 与报告 PDF，不再复制一份；`--alt` 在页脚互相链接。网站仓库的 `bai/index.html` 只是把旧地址转到主页。两种版式中，H1 下面的文字（含卡片上的装饰编号）在任何宽度下都小于 H1。

`build.py` 只读模型报告目录里的 `analysis.json`、`paper_data.json`、`tables/numbers.tex` 与 `main.pdf`（由该报告的 `build.sh` 生成，和 PDF 用同一份数字），以及 `batch/datasets/core_{t2v,i2v}_v{1,2}.json` 里的提示词与检查项；每个视频的维度分用 `batch/judge_report.py` 计算，并与 `analysis.json` 逐题核对。缺视频或封面时会列出并以退出码 1 结束。`v/` 与 `img/` 不在本仓库（`*.mp4` 被忽略），只在网站仓库里，生成时不会删除。

## 加一个模型

1. 按 Kling 4.0 报告（`reports/2026-12-02_kling-4.0_core_technical_report/`）的流程为新模型生成报告目录。
2. 在 `build.py` 的 `MODELS` 里加一项（名称、厂商、API 模型名、报告目录、生成设置、采样设计、每计费单位的价格），颜色按顺序取 `--m1`…`--m4`。
3. 用 `site_media.sh` 做它的网页版视频，拷到网站仓库的 `v/<模型 id>/`，重新生成。

**没有检查表评分的模型**（目前是 MAGI-2）放在 `build.py` 的 `VIDEO_ONLY` 里：它的视频按文件名 `<题号>-<样本>.mp4` 从网站仓库的 `v/<模型 id>/<t2v|i2v>/` 读取。各页的对比分数来自成对盲评报告（`PW`），与 `MODELS`/`VIDEO_ONLY` 无关；`VIDEO_ONLY` 只决定它不进入 Kling 4.0 那套检查表的计分与 `kling.html`，`data/results.json` 里记为 `checklist_scored: false`。

目前的页面按一个模型写，`build.py` 在 `MODELS` 多于一项时会停下：加第二个模型时要同时加上模型之间的比较。分数只与同一题库、同一 judge 设置下的其他运行比较；Kling 4.0 每题的第 3 个视频用 v1 提示词，其他模型若全部用 v2 提示词，比较时应只用 v2 视频（`analysis.json` 的 `version.v2`）。页面也假定每题 3 个视频（`build.py` 会检查）。

---

由 Albert Huang 创建于 2026-12-03
