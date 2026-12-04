# 简要报告：MAGI-2 与 Kling 4.0 在 T2V_Eval 核心题库上的对比（Claude Opus 5.5 评分，2026-12-04）

MAGI-2（Sand AI）第 1 轮已下载的 16 个视频（T2V t01–t10、I2V i01–i06，每题样本 0，v2 提示词）与 Kling 4.0 在同样 16 道题上的样本 0，由 Claude Opus 5.5 评分：输入与计分逻辑和 DeepSeek judge 相同，每个视频评两次。论文：[main.pdf](main.pdf)。

| 题库 | MAGI-2 总分 ↑ | Kling 4.0 总分 ↑ | 差值（MAGI-2 − Kling 4.0） | 按题符号检验 | 题数 |
|---|---|---|---|---|---|
| T2V | 96.7 [92.1, 100.0] | 88.7 [83.3, 93.3] | +8.0 [1.3, 14.8] | 7 胜 2 负 1 平，p = 0.18 | 10 |
| I2V | 88.0 | 83.1 | +4.9（约 3.3 来自工具测量的镜头项） | 4 胜 1 负 1 平，p = 0.38 | 6（不足 10 道，不给区间） |

表中为评分 B（交叉分组：每个 judge 子代理同时评两个模型），是主要结果；按模型分组的评分 A 给出 T2V +8.3、I2V +4.6。Claude 两次评分的逐项一致率为 93–98%。

↑ 越高越好；方括号内为按提示词聚类 bootstrap 的 95% 区间。分数只在本报告内比较：Kling 4.0 技术报告的分数来自 DeepSeek Flash V4.1-1017，每题 3 个视频，与这里不可直接比较。在同一批 Kling 4.0 视频上，Claude（评分 B）与 DeepSeek 的逐项一致率为 88.8%（T2V）与 86.7%（I2V），κ 为 0.37 与 0.24，Claude 判为不通过的更多。

## 怎么评的

1. `server_prep.py`（评测机）：用评测工具自己的 `judge.py` 为 32 个视频生成 judge 输入（16 帧、I2V 输入图、系统说明与逐维度问题，按是否附提示词分两份），并用 `judge_tools.camera` 测量 MAGI-2 的镜头运动；Kling 4.0 的镜头测量取自其技术报告的运行。
2. `blind.py`：把 32 个文件夹换成随机编号、去掉模型名并分组。评分 A（`blind.py <dir>`）每组只有一个模型；评分 B（`blind.py <dir> crossed`）每组 2 个 MAGI-2 与 2 个 Kling 4.0 视频，换新编号并去掉视频时长字段。两种分组中同一组的题目都互不相同。
3. 每次评分 8 个 Claude Opus 5.5 子代理（Claude Code 后台代理，不经 `judge.py` 的 API 客户端）按 `judge_instructions.md` 逐个视频、逐维度写出 JSON 回答，先答不附提示词的维度。
4. `server_finish.py`（评测机）：把回答交给 `judge.judge_video` 的同一套解析与计分逻辑（顺序项由事件帧推出，镜头项按测量），两次评分分别得到 `claude_verdicts.json` 里的 `A` 与 `B`（只有 0/1 判定，不含 judge 写的理由）。
5. `analysis.py` → `analysis.json`；`make_report.py` → 图、表与正文数字；`build.sh` 编译 PDF。

```bash
bash build.sh      # analysis → 图表 → xelatex，输出 main.pdf
```

评测机上实际运行时，`server_prep.py` 与 `server_finish.py` 的三个目录写在脚本里；仓库中的版本改为命令行参数（工作目录、MAGI-2 运行目录、Kling 运行目录），其余代码相同。

---

由 Albert Huang 创建于 2026-12-04
