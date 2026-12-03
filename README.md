# T2V_Eval

BAI AI Lab 的文生视频（T2V）/图生视频（I2V）模型评测服务，部署在实验室的 4×RTX 4090 服务器上：

- **VBench**（1.0 的 16 个维度）和 **VBench-I2V**（9 个维度）：全量评测。
- **Evaluation Agent / Open-EA**（VBench 团队，ACL 2025）：用一句英文提问，agent 自己挑维度和提示词、抽少量视频打分、写结论。全部在本机运行，不需要任何 API key。
- **网页界面**：在浏览器里启停服务、提问、看日志和历史结果（含视频动图预览）。
- **组合题题库 `composite_v1`**：100 条题，每条同时覆盖多个维度，用约 4% 的视频数评全部 16 个维度。分数只在同一题库之间比较。见 [`batch/datasets/README.md`](batch/datasets/README.md)。
- **批量评测**（网页上的「批量评测」页，命令行是 `t2v-batch`）：在网页上添加被测模型的视频 API（base url、模型名、API key）后，按 VBench 全部题目批量生成视频，再在所有维度上评一遍、出报告。跑完的 T2V 运行可以当成 agent 的被评模型 `run:<运行名>`。见 [`batch/README.md`](batch/README.md)。

改动记录见 [`LOGBOOK.md`](LOGBOOK.md)：每次改了什么、为什么改、怎么验证的。改进计划在 issue [#35](https://github.com/BAI-AI-Lab/T2V_Eval/issues/35)。

这个仓库只放**我们自己写的代码和对上游的补丁**。上游代码、Python 环境和模型权重都在服务器上，不在仓库里。

## 评测维度
每个维度单独打分，分数越高越好。下面「怎么算」一栏写的是 VBench 官方代码用的模型或方法。

### VBench（文生视频，16 个维度）
**视频质量**：不看提示词，只看视频本身。
| 维度 | 评什么 | 怎么算 |
|---|---|---|
| `subject_consistency` 主体一致性 | 主体（人、动物、物体）在整段视频里外观是否保持不变 | 相邻帧、首帧与各帧的 DINO 特征相似度 |
| `background_consistency` 背景一致性 | 背景是否保持稳定 | 帧间 CLIP 特征相似度 |
| `temporal_flickering` 时间闪烁 | 静态画面里有没有局部细节的闪烁 | 相邻帧像素的平均绝对差；只用静态视频，先过滤掉有运动的 |
| `motion_smoothness` 运动平滑度 | 运动是否连贯、符合物理 | 用 AMT 插帧模型补出中间帧，和真实帧比较 |
| `dynamic_degree` 动态程度 | 视频是否真的在动，而不是几乎静止 | RAFT 光流，算有明显运动的视频占比 |
| `aesthetic_quality` 美学质量 | 构图、色彩、光影等观感 | 逐帧用 LAION 美学评分模型（基于 CLIP） |
| `imaging_quality` 成像质量 | 过曝、噪声、模糊等失真 | 逐帧用 MUSIQ 画质模型 |

**与提示词的一致性**：每个维度有专门的提示词。
| 维度 | 评什么 | 怎么算 |
|---|---|---|
| `object_class` 物体类别 | 提示词要求的物体有没有生成出来 | GRiT 检测 |
| `multiple_objects` 多物体 | 提示词里的多个物体是否同时出现 | GRiT 检测 |
| `human_action` 人物动作 | 人物动作是否符合提示词 | UMT 动作识别（Kinetics 类别） |
| `color` 颜色 | 物体颜色是否符合提示词 | GRiT 检测并描述物体颜色 |
| `spatial_relationship` 空间关系 | 左右、上下等位置关系是否正确 | GRiT 检测框的相对位置 |
| `scene` 场景 | 场景是否符合提示词 | Tag2Text 生成描述，和提示词对比 |
| `appearance_style` 画面风格 | 油画、水彩等风格是否符合提示词 | 逐帧 CLIP 图文相似度 |
| `temporal_style` 时间风格 | 镜头运动、慢动作等时间上的风格是否符合提示词 | ViCLIP 视频-文本相似度 |
| `overall_consistency` 整体一致性 | 视频整体是否符合提示词的语义和风格 | ViCLIP 视频-文本相似度 |

不是用官方提示词生成的视频（自定义视频）只能评视频质量里除 `temporal_flickering` 以外的 6 个维度。

**哪些维度已经区分不出模型：**
- 在近期模型的视频上，`subject_consistency`、`motion_smoothness`、`overall_consistency` 判断视频好坏的准确率只有 54.0%、50.2%、54.4%，随机水平是 48.2%、46.2%、48.6%（UVE, arXiv 2503.09949 表 4）。
- `background_consistency` 多数模型都在 97% 以上（VideoScore, arXiv 2406.15252）。
- 批量评测报告把这 4 个维度标为「仅作检查」。它们仍然计入 VBench 总分，以便和排行榜比较，但不要用来区分模型。

### VBench-I2V（图生视频，9 个维度，和 VBench-I2V 排行榜一致）
**视频与输入图的一致性**（I2V 专属 3 个）：
| 维度 | 评什么 | 怎么算 |
|---|---|---|
| `i2v_subject` 主体一致性（对输入图） | 视频里的主体是否和输入图里的一致 | 输入图与各帧的 DINO 特征相似度 |
| `i2v_background` 背景一致性（对输入图） | 视频的背景是否和输入图一致 | 输入图与各帧的 DreamSim 相似度 |
| `camera_motion` 镜头运动 | 镜头是否按提示词运动（左右摇、上下摇、推拉、静止） | CoTracker 跟踪点的运动方向 |

**视频质量**（6 个）：`subject_consistency`、`background_consistency`、`motion_smoothness`、`dynamic_degree`、`aesthetic_quality`、`imaging_quality`，含义同上表。

I2V 官方提示词和图片共 1,118 条，图片有 1:1、8:5、7:4、16:9、3:2 五种裁剪比例，按被测模型的默认比例选。用法见 [`vbench/USAGE_SERVER.md`](vbench/USAGE_SERVER.md) 的「用法三」。

## Evaluation Agent 简介
[Evaluation Agent](https://github.com/Vchitect/Evaluation-Agent) 是 VBench 团队的评测 agent（ACL 2025）。VBench 全量评测要把每个维度的全部提示词各生成 5 个视频；agent 只抽少量视频，几十秒到几分钟就能给出一个初步判断。

**怎么工作（改进版，默认）：** 你用一句英文提问，例如 `How well does the model preserve subject consistency?`。
1. 规划模型 EA-3B 选一个 VBench 维度。
2. 由代码而不是语言模型抽视频：从这个维度的全部「提示词 × 5 个样本」里，按带随机种子的顺序不放回地随机抽，每批 8 个，用 VBench 打分。
3. 每批之后算出对全量分数的 95% 置信序列。这种区间每一步都成立，所以可以边看边决定什么时候停。
   - 区间落进一个等级，就停下并给出这个等级。
   - 评满 24 个视频还定不下来，就告诉规划模型「等级未定，区间跨 X 到 Y」。
   - 同一维度的下一轮接着原来的顺序抽，不会重复。
4. 规划模型决定下一轮查什么，最后写一段结论。结论下面附一张由代码生成的证据表，列出每个维度的估计、区间、等级范围和视频数。
5. 被评模型是 `run:<运行名>`、并且这次批量评测已经评过这个维度时，直接给出全部视频算出的精确分数，以及最弱和最强的提示词，几秒钟就出结果。

原版（`EA_RUNNER=upstream`，网页上选「原版」）由 Qwen2.5-3B 从官方提示词里挑 3–9 条，每条只生成 1 个视频，保留下来只用来对比。

agent 能评 VBench 16 个维度里除 `temporal_flickering` 以外的 15 个。

**两个版本：**
| 版本 | 规划用的模型 | 状态 |
|---|---|---|
| Open-EA（全本地，默认） | EA-3B（规划）+ Qwen2.5-3B-Instruct（挑提示词），用 vLLM 在本机跑 | 可用，不需要 API key |
| 原版 | GPT-4o（OpenAI API） | 代码和环境就绪，需要 `OPENAI_API_KEY`，还没用真实 key 跑过 |

**被评模型：**
- `modelscope-official`（默认）：不现场生成，直接取 VBench 官方为 ModelScope 生成好的视频。网页上会把 agent 的分数和论文全量分数并排显示。
- `run:<运行名>`：取一次跑完的批量评测（T2V、覆盖全部提示词）里已经生成的视频，不再调用模型 API。

**怎么用：**
- 网页（推荐）：按下面「快速开始」打开网页，进「Agent 问答」页，先启动语言模型服务（选 GPU），再提问。可以看实时日志、历史结果、每个视频的动图预览。网页启动的服务空闲 30 分钟后自动停止。
- 命令行：`/opt/Evaluation-Agent/open_ea.sh start | ask "<问题>" [被评模型] | stop | status`。
  - 两个语言模型服务在 GPU 0 上约占 19 GB 显存，打分在 GPU 1 上。用完一定要 `stop`。
  - `EA_RUNNER=upstream` 换成原版；`EA_SEED=<种子>` 可以复现一次抽样；`EA_MAX_VIDEOS` 和 `EA_BATCH` 分别是每次最多评的视频数（默认 24）和每批的视频数（默认 8）。

**注意：**
- **原版偏乐观，原因是挑题：**
  - 原版由语言模型挑题，挑的多是常见物体。空间关系实测给出 0.70、Very High，而论文全量分数是 0.34、Very Low。
  - 随机抽 9 个视频时，95% 上界只有 0.65，所以这个差距不只是样本少造成的。
- **改进版用同样的视频源实测：** 空间关系评了 72 个视频，估计 0.286，区间 [0.109, 0.380]，等级 Low 到 Very Low。论文分数在区间内。
- **改进版也常常定不了单一等级：** 按这张等级表，空间关系这类"对/错"型维度，模拟中 96 个视频只有 14% 的情况能把区间缩进一个等级，所以经常会给出「未定」。这是如实反映不确定性，不是出错。
- **结论段仍由规划模型自由撰写：** 措辞可能和证据表不一致，以证据表为准。
- 无论哪个版本，都**不能代替 VBench 全量评测**。打分代码已和官方 VBench 逐行核对过。

**回归测试：** `evaluation_agent/regress/` 用 17 个已知答案的问题，对比两个版本的等级准确率、区间覆盖率和 pass^k。改 agent 之前和之后各跑一次，见 USAGE_SERVER 的「Agent 回归测试」。

详细说明（实测对比、补丁、自检脚本）见 [`vbench/USAGE_SERVER.md`](vbench/USAGE_SERVER.md) 的「用法四」。

## 快速开始（网页）
在你自己电脑的终端里运行（`<用户>@<服务器地址> -p <SSH端口>` 是你平时登录服务器用的那部分）：
```bash
ssh -t -L 7860:127.0.0.1:7860 <用户>@<服务器地址> -p <SSH端口> 'ea-webui start; exec bash -l'
```
然后用浏览器打开 http://localhost:7860 。终端窗口要保持打开。

网页只监听服务器的 127.0.0.1、没有登录，只能通过 SSH 隧道访问，不要改成对外监听。

命令行用法、各维度说明、已知问题都在 [`vbench/USAGE_SERVER.md`](vbench/USAGE_SERVER.md)（服务器上是 `/opt/VBench/USAGE_SERVER.md`）。

## 目录
| 目录 | 装到服务器的位置 | 内容 |
|---|---|---|
| `vbench/` | `/opt/VBench` | 环境安装脚本、权重下载和校验、自检脚本、I2V 补丁、`tools/remote_zip.py`（从 Google Drive 压缩包里按需取单个文件）、使用说明 |
| `vbench_demo/` | `/opt/vbench_demo` | I2V 演示：两个模型的官方视频对比 |
| `evaluation_agent/` | `/opt/Evaluation-Agent` | `open_ea.sh`（启停语言模型服务、提问）、网页界面（`webui/`、`ea_webui.sh`）、`modelscope-official` 回放模型、补丁、自检和抽样分析脚本 |
| `models/` | `/opt/models` | 语言模型下载：ModelScope 下载器、EA-3B 的 HF CDN 下载器和链接刷新脚本 |
| `batch/` | `/opt/t2v_batch` | 批量评测：调用视频 API 生成、VBench 全维度评测、报告、模拟 API 和测试 |
| `deploy/` | — | `install.sh`：把仓库里的文件装到上面这些位置 |
| `scripts/` | — | `check_patches.sh`：检查补丁能否打到固定的上游版本上 |
| `reports/` | — | 评测技术报告（LaTeX 源、图表脚本与 PDF），如 [`2026-12-02_kling-4.0_core_technical_report`](reports/2026-12-02_kling-4.0_core_technical_report/README.md) |

上游版本固定在：Vchitect/VBench `fd18b3d`（见 `vbench/SOURCE_COMMIT.txt`），Vchitect/Evaluation-Agent `ff16975`（见 `evaluation_agent/UPSTREAM_COMMIT`）。补丁文件里含有上游代码片段，遵循上游各自的许可证。

## 部署
在服务器上：
```bash
git clone git@github.com:BAI-AI-Lab/T2V_Eval.git && cd T2V_Eval
sudo deploy/install.sh --check   # 先看会改哪些文件
sudo deploy/install.sh           # 安装；被替换的旧文件备份在 /var/backups/t2v_eval/<时间>/
```
- 只安装 git 里跟踪的文件。可以重复运行，没有改动时什么都不做。
- 会检查并补打两组上游补丁，并把 `ea-webui`、`t2v-batch` 链接到 `/usr/local/bin`。
- 改了网页的代码之后，要在没人用的时候运行 `ea-webui stop && ea-webui start` 才会生效。

## 升级上游版本
1. 改 `scripts/check_patches.sh` 里的 commit，以及 `vbench/SOURCE_COMMIT.txt` 或 `evaluation_agent/UPSTREAM_COMMIT`。
2. 运行 `scripts/check_patches.sh`。打不上就重新做补丁。
3. 在服务器上更新上游代码，再运行 `deploy/install.sh`。

## 不要提交的东西
- 密码、token、私钥，以及服务器地址和端口。
- 服务器专用的设置放在服务器的 `/etc/t2v_eval.env`，例如 `EA_SSH_LOGIN="<用户>@<地址> -p <端口>"`，`ea-webui` 会读它。
- 被测模型的配置放在 `/etc/t2v_eval/models/`，API key 放在 `/etc/t2v_eval/secrets.env`（权限 600）。
- CI 会用 gitleaks 扫描每个提交（规则在 `.gitleaks.toml`）。

## CI
每个 PR 和 `main` 上的每次 push 都会跑：
- **lint**：Python 语法检查、`bash -n`、ShellCheck（只报错误级别）。
- **patches**：`scripts/check_patches.sh`，检查 `vbench/PATCHES_*.diff` 和 Evaluation Agent 的补丁能不能打到固定的上游版本上。
- **secrets**：gitleaks。
- **batch**：
  - 用模拟 API 测试批量生成的安全规则（`batch/tests/test_generate_mock.py`）。
  - 在模拟的 benchmark 上检查报告区间的覆盖率和运行对比（`batch/tests/test_stats.py`）。
  - 两者都不需要 GPU。

**下一步（CD）：** 合并到 `main` 后自动在服务器上运行 `deploy/install.sh`。这需要给 GitHub Actions 一个能登录服务器的方式（部署用的 SSH key 或 self-hosted runner），要先和管理员定好服务器的登录方式再加。
