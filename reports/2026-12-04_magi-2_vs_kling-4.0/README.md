# 简要报告：MAGI-2 与 Kling 4.0 在 16 道核心题上的检查表对比（DeepSeek 与 Claude 评分，2026-12-04）

MAGI-2（Sand AI）第 1 轮已下载的 16 个视频（T2V t01–t10、I2V i01–i06，每题样本 0，v2 提示词）与 Kling 4.0 在同样 16 道题上的样本 0 对比。主要结果用 Kling 4.0 技术报告的同一个 judge（DeepSeek Flash V4.1-1017，设置相同）；Claude Opus 5.5 作为第二个 judge 各评两次。论文：[main.pdf](main.pdf)。

| 题库 | judge | MAGI-2 总分 ↑ | Kling 4.0 总分 ↑ | 差值（MAGI-2 − Kling 4.0） | 按题符号检验 |
|---|---|---|---|---|---|
| T2V（10 题） | DeepSeek | 97.2 [93.8, 99.6] | 93.0 [88.4, 96.8] | +4.2 [−1.5, 9.9] | 7 胜 1 负 2 平，p = 0.07 |
| T2V（10 题） | Claude（交叉分组） | 96.7 [92.1, 100.0] | 88.7 [83.3, 93.3] | +8.0 [1.3, 14.8] | 7 胜 2 负 1 平，p = 0.18 |
| I2V（6 题） | DeepSeek | 88.6 | 86.1 | +2.5（镜头项贡献约 +3.3） | 3 胜 3 负 |
| I2V（6 题） | Claude（交叉分组） | 88.0 | 83.1 | +4.9（镜头项贡献约 +3.3） | 4 胜 1 负 1 平，p = 0.38 |

↑ 越高越好；方括号内为按提示词聚类 bootstrap 的 95% 区间，I2V 题数不足 10，不给区间。**这些是检查表通过率，不是整体质量：** 检查表只问看得见的错误与提示词的完成情况，judge 只看 16 帧；作者看完 16 组视频后的印象是 MAGI-2 并不比 Kling 4.0 好。DeepSeek 下 T2V 的差值约三分之一来自画面质量（唯一区间不含 0 的维度），其余集中在 t07 等少数几道题；I2V 的微弱领先全部来自工具测量的镜头项，I2V 的画面质量反而是 Kling 更高。两个 judge 把差距放在不同的题上，也都有宽松的判定（例如 t01 MAGI-2 用勺子打蛋，“用叉子打蛋”仍被判为通过）。

## 怎么评的

0. DeepSeek：评测机上 `t2v_batch.py evaluate`（judge 配置与 Kling 4.0 的运行相同）给 MAGI-2 的两个运行评分，`server_collect_ds.py` 导出 `deepseek_verdicts.json`（只有 0/1 判定与 judge 状态）。Kling 4.0 的 DeepSeek 判定取自技术报告的 `paper_data.json`。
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
