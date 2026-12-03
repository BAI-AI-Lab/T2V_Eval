# T2V_Eval 核心题库技术报告：Kling 4.0（2026-12-02）

评测对象：Kling 4.0（快手，官方 API `kling-4.0`），核心题库 `core_t2v` 与 `core_i2v`（各 20 题），每题 3 个视频，judge 为 DeepSeek Flash V4.1-1017（`deepseek-flash`）。论文：[main.pdf](main.pdf)。写法沿用 codingBench 技术报告（`BAI-AI-Lab/codingBench` 的 `reports/2026-11-03_ladder_technical_report/README.md`）。

| 题库 | 总分 ↑ [95% 区间] | 质量分 ↑ | 遵循分 ↑ |
|---|---|---|---|
| T2V | 92.2 [90.2, 94.1] | 92.3 | 92.0 |
| I2V | 86.9 [83.6, 90.0] | 89.7 | 84.2 |

↑ 越高越好。分数只能和同一题库、同一 judge 设置下的其他运行比较。

## 构建

```bash
bash build.sh      # (collect →) analysis → 图 → 表 → xelatex + bibtex，输出 main.pdf
```

| 文件 | 作用 |
|---|---|
| `server_collect.py` | 在评测机上运行：从合并后的运行目录汇总逐项判定、judge 用量、镜头测量和帧差检测，写成一个小的 gzip JSON（不含提示词、judge 的理由文字、路径和密钥） |
| `server_tasks.py` | 在评测机上运行：用免费的任务查询接口取 120 个视频的 Kling 任务记录（创建与完成时间、计费单位） |
| `server_reasons.py` | 在评测机上运行：取“每一帧都清晰”一项不通过时 judge 给出的理由（第 6.2 节按理由归类） |
| `server_strips.py` | 在评测机上运行：为被标出切镜的视频截取标出位置前后的帧，拼成 `figures/fig7_cuts.jpg`，用于逐帧查看（结论记在 `analysis.py` 的 `VISUAL_CUTS`） |
| `collect.py` | 把上面几份数据（放在 `data/`，不进 git）整理成 `paper_data.json`，只含编号、判定、用量与上述理由 |
| `analysis.py` | 计算全部统计量，生成 `analysis.json`；用仓库自己的 `batch/stats.py` 与 `batch/judge_report.py`，并检查与运行自带的 `report.json` 完全一致 |
| `make_figures.py` | 生成 `figures/fig1,3–6`（pdf + png）；`fig7_cuts.jpg` 来自 `server_strips.py` |
| `figures/fig2_pipeline.drawio` | 流程图源文件（draw.io），`build.sh` 在装有 `drawio` 时导出 pdf |
| `make_tables.py` | 生成 `tables/*.tex`，以及正文用到的全部数字 `tables/numbers.tex` |
| `main.tex`、`refs.bib` | 正文与参考文献（厂商页面与论文均于 2026-12-02 核实） |

提示词与检查项的文字在 `batch/datasets/core_*_v2.json`，这里不重复。

## 采样设计

每题 3 个视频：样本 0、1 用 v2 提示词（末尾有 “One continuous shot, no cuts.”），样本 2 是 v1 提示词的样本 0。Kling 4.0 默认开启智能分镜，接口没有开关；两版检查表相同，judge 看到的提示词也相同。第 6.4 节分开比较两版。

---

由 Albert Huang 创建于 2026-12-02
