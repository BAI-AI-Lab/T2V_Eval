# VBench 在本服务器上的用法

VBench 1.0 安装于 2026-10-13，I2V（图生视频）部分在 2026-10-14 加装。代码来自 Vchitect/VBench master `fd18b3d`（2026-08-21），包含 VBench 1.0 和 `vbench2_beta_i2v`（VBench++ 的 I2V 部分），没有 VBench-2.0。

## 位置
| 内容 | 路径 |
|---|---|
| 代码（以可编辑模式安装） | `/opt/VBench` |
| I2V 代码 | `/opt/VBench/vbench2_beta_i2v` |
| I2V 官方图片集 | `/opt/VBench/vbench2_beta_i2v/data`（`crop/` 是 4 种比例的裁剪图，`origin/` 是原图） |
| Python 环境（Python 3.10 + torch 2.4.1 cu121 + detectron2） | `/opt/venvs/vbench` |
| 预训练模型（1.0 的 16 个维度和 I2V 的 9 个维度要用的全部权重，已离线） | `/opt/vbench_cache` |
| 安装日志 | `/var/log/vbench/`、`/var/log/open-ea/` |
| Evaluation Agent（VBench 团队的评测 agent） | `/opt/Evaluation-Agent` |
| vLLM 环境（给 agent 提供本地语言模型接口） | `/opt/venvs/vllm` |
| agent 用的语言模型 | `/opt/models` |

## 每次使用前
```bash
source /opt/miniforge3/bin/activate /opt/venvs/vbench
```
激活后会自动设置 `VBENCH_CACHE_DIR=/opt/vbench_cache`，并让 Hugging Face 走离线模式。
不用时 `conda deactivate`。

## 必须加的参数
**每条 `vbench evaluate` 都要加 `--load_ckpt_from_local True`。**
不加的话，部分维度（主体一致性、美学质量等）会尝试联网下载模型，而这台服务器访问外网很慢。
这个参数按布尔值解析，写成 `False` 也会被当成真，所以不需要时直接不写。

## 用法一：标准评测（用 VBench 官方提示词生成的视频）
1. 用 `/opt/VBench/prompts/` 里的提示词生成视频。
2. 文件名必须是 `提示词-编号.mp4`，例如 `a red bicycle-0.mp4`（官方每个提示词生成 5 个，编号 0–4）。
3. 运行：
```bash
cd /opt/VBench
vbench evaluate --videos_path /path/to/videos --dimension subject_consistency --load_ckpt_from_local True --output_path ./evaluation_results/
```
- 多个维度要放在同一对引号里：`--dimension "subject_consistency motion_smoothness aesthetic_quality"`。`vbench` 命令只接受一个参数，引号里的内容会原样传给评测程序。
- 多卡：加 `--ngpus 4`
- 「时间闪烁」维度官方要求先过滤静态视频：`python static_filter.py --videos_path /path/to/videos`

全部 16 个维度：
`subject_consistency background_consistency temporal_flickering motion_smoothness dynamic_degree aesthetic_quality imaging_quality object_class multiple_objects human_action color spatial_relationship scene temporal_style appearance_style overall_consistency`

## 用法二：自定义视频（不是用官方提示词生成的）
只支持 6 个维度：`subject_consistency background_consistency motion_smoothness dynamic_degree aesthetic_quality imaging_quality`
```bash
vbench evaluate --videos_path /path/to/folder_or_video --dimension aesthetic_quality --mode=custom_input --load_ckpt_from_local True
```

## 用法三：I2V（图生视频）
用同一个环境，但脚本换成 `evaluate_i2v.py`，而且**要在 `/opt/VBench` 目录下运行**（标准模式按相对路径找官方图片）。同样**每次都要加 `--load_ckpt_from_local True`**。

共 9 个维度，和 VBench-I2V 排行榜一致：
- I2V 专属 3 个：`i2v_subject`（视频主体和输入图是否一致）、`i2v_background`（背景是否一致）、`camera_motion`（镜头运动是否符合提示词）
- 画质 6 个：`subject_consistency background_consistency motion_smoothness dynamic_degree aesthetic_quality imaging_quality`

`--dimension` 后面可以直接写多个维度，不用加引号（这一点和 `vbench evaluate` 不同）。

### 标准评测（用官方图片集和提示词）
1. 提示词和对应图片在 `vbench2_beta_i2v/vbench2_i2v_full_info.json`（共 1,118 条，每条有 `prompt_en` 和 `image_name`）。按模型的默认比例选图片目录：`vbench2_beta_i2v/data/crop/1-1`、`8-5`、`7-4`、`16-9` 或 `3-2`。其他比例可以用 `python vbench2_beta_i2v/crop_to_diff_ratio.py --target_ratio 5-4` 从原图裁。
2. 视频命名为 `提示词-编号.mp4`，编号 0–4，和 1.0 一样。
3. 运行：
```bash
cd /opt/VBench
python evaluate_i2v.py --videos_path /path/to/videos --dimension i2v_subject i2v_background camera_motion --ratio 16-9 --load_ckpt_from_local True --output_path ./evaluation_i2v_results/
```
`--ratio` 要和第 1 步选的图片目录一致。

### 自定义评测（用你自己的图片和视频）
9 个维度都支持。
- 图片和视频同名：图片 `提示词.jpg`（或 `.png`），视频 `提示词-0.mp4`。
- 评 `camera_motion` 时，每个视频的文件名里必须带下面 7 个说法之一，否则会报错：`camera pans left`、`camera pans right`、`camera tilts up`、`camera tilts down`、`camera zooms in`、`camera zooms out`、`camera static`。
```bash
cd /opt/VBench
python evaluate_i2v.py --videos_path /path/to/videos --custom_image_folder /path/to/images --mode custom_input --dimension i2v_subject i2v_background --load_ckpt_from_local True
```

### 排行榜总分
把结果 json 打包后运行 `python scripts/cal_i2v_final_score.py --zip_file 结果.zip --model_name 模型名`。

## 用法四：Evaluation Agent（用语言模型规划、只抽少量视频的评测）
VBench 团队的 [Evaluation Agent](https://github.com/Vchitect/Evaluation-Agent)（ACL 2025）。你用一句英文提问（例如「这个模型的主体一致性怎么样」），agent 会：
1. 选一个 VBench 维度；
2. 从该维度的官方提示词里挑 3–9 条；
3. 让被评模型生成这几条的视频，并用 VBench 打分；
4. 根据分数决定下一轮查什么，最后写一段结论。

代码在 `/opt/Evaluation-Agent`，固定在上游 commit `ff16975`（2026-08-11），没有拉子模块（LLaMA-Factory、Show-1 用不到）。

### 两个版本
| 版本 | 脚本 | 规划用的模型 | 状态 |
|---|---|---|---|
| 原版 | `eval_agent_for_vbench.py` | GPT-4o（OpenAI API） | 代码和环境已就绪，需要 `OPENAI_API_KEY`（服务器能直连 api.openai.com）。还没有用真实 key 跑过；代码里写死的模型是 `gpt-4o-2024-08-06` |
| Open-EA（全本地） | `eval_agent_for_vbench_open.py` | EA-3B（规划）+ Qwen2.5-3B-Instruct（挑提示词），用 vLLM 在本机提供接口 | 可用，不需要任何 key。用 `open_ea.sh` 启停（见下） |

### 被评模型：`--model modelscope-official`
- 它不现场生成视频，而是取 VBench 官方给 ModelScope（文生视频）生成好的视频。agent 只会从官方提示词里挑，每条都有官方视频，所以拿到的就是 ModelScope 对这条提示词的真实输出。
- 每条提示词取编号最小的那个官方视频（通常是 `-0`）。
- 视频按需从官方 Google Drive 压缩包里单个取出，每个约 3 秒，缓存在 `/opt/vbench_demo/t2v_replay`。
- 和 VBench 全量评测的区别：agent 每轮只看 3–9 条提示词、每条 1 个视频；VBench 是每个维度全部提示词、每条 5 个视频。

### 运行 Open-EA（全本地）
```bash
cd /opt/Evaluation-Agent
./open_ea.sh start    # 在 GPU 0 上起两个语言模型服务（约 19 GB 显存，首次约 3 分钟）
./open_ea.sh ask "How well does the model preserve subject consistency?"   # 在 GPU 1 上打分
./open_ea.sh stop     # 用完一定要停，释放 GPU 0
./open_ea.sh status
```
- 换被评模型：在问题后面再加一个参数，例如 `./open_ea.sh ask "..." latte1`。默认是 `modelscope-official`。
- 换卡：`LLM_GPU=2 ./open_ea.sh start`、`EVAL_GPU=3 ./open_ea.sh ask "..."`。
- 跑得久，建议后台运行：`setsid nohup ./open_ea.sh ask "..." > /var/log/open-ea/ask.log 2>&1 &`。
- 两个服务只监听 127.0.0.1，没有鉴权，不要改成对外监听。日志在 `/var/log/open-ea/vllm_planner.log`、`vllm_prompt.log`。

### 网页界面
在自己电脑的终端里运行下面这一行（输入服务器密码），它会在服务器上启动网页，同时把网页转发到本机：
```bash
ssh -t -L 7860:127.0.0.1:7860 <用户>@<服务器地址> -p <SSH端口> 'ea-webui start; exec bash -l'
```
`<用户>@<服务器地址> -p <SSH端口>` 就是你平时登录这台服务器用的那部分（问管理员）。登录后运行 `ea-webui start`，它会按 `/etc/t2v_eval.env` 打印出填好地址的完整命令。
然后用浏览器打开 http://localhost:7860 。这个终端窗口要一直开着，关掉它网页就打不开了（服务器上的网页和评测任务照常运行，下次重新连上就能看到）。本机 7860 端口被占用时，把第一个 7860 换成别的数字，浏览器地址也跟着换。

- 网页上可以：启动/停止两个语言模型服务（选 GPU）、提问（有示例问题）、看实时日志和报错、浏览历史结果。结果页每一轮都有维度、分数和等级；被评模型是 `modelscope-official` 时，还会并排显示论文全量分数。每个视频有动图预览和原视频下载。
- 从网页启动的语言模型服务，两个都就绪后空闲 30 分钟会自动停止（`EA_WEBUI_IDLE_STOP_MIN=0 ea-webui start` 可以关掉）。在终端用 `open_ea.sh start` 启动的不会被自动停。
- 网页只监听 127.0.0.1，没有登录，所以只能通过上面的 SSH 隧道访问，不要改成对外监听。
- 管理：`ea-webui start | stop | status`（`/usr/local/bin/ea-webui` 是指向 `/opt/Evaluation-Agent/ea_webui.sh` 的链接）。停网页不会停语言模型服务。
- 文件：`/opt/Evaluation-Agent/webui/`（`ea_webui.py` 是服务端，只用 Python 标准库加 vbench 环境里的 cv2/PIL；`index.html` 是页面）。日志 `/var/log/open-ea/webui.log`，每次评测的输出在 `/var/log/open-ea/webui_jobs/`，动图预览缓存在 `/var/cache/ea-webui/`。
- 官方视频的编码（MPEG-4 Part 2）浏览器放不了，所以网页上显示的是转换成的动图，原视频可以下载。
- Google Drive 配额用完时，`remote_zip.py` 会立刻报「quota exceeded」，不再重试约 2 分钟（改动前的文件备份在 `/opt/VBench/tools/.remote_zip.py.before_quota`）。

### 运行原版（GPT-4o，待测）
```bash
source /opt/miniforge3/bin/activate /opt/venvs/vbench
cd /opt/Evaluation-Agent/eval_agent
OPENAI_API_KEY=你的key CUDA_VISIBLE_DEVICES=1 python eval_agent_for_vbench.py --user_query "How well does the model preserve subject consistency?" --model modelscope-official
```
结果（每轮选的维度、提示词、分数和最后的结论）保存在 `eval_agent/eval_vbench_results/modelscope-official/<时间>-<问题>/eval_results.json`。

### 改进版 runner（`t2v_agent.py`，默认）
`open_ea.sh ask` 默认用 `eval_agent/t2v_agent.py`；`EA_RUNNER=upstream` 换回原版 `eval_agent_for_vbench_open.py`。两者用同一个规划模型 EA-3B、同样 15 个打分工具、同样的结果格式，网页都能显示。改进版的不同：

| 改了什么 | 怎么做 | 依据 |
|---|---|---|
| 谁来挑视频（#12、#14） | 代码从这个维度全部「提示词 × 5 个样本」里，按带种子的随机顺序不放回地抽；不再用 Qwen2.5-3B 挑题；同一维度的后续轮次接着抽，不会重复 | Kossen et al., Active Testing, ICML 2021：有选择地挑测试题会让估计有偏；tinyBenchmarks（ICML 2024）用均匀随机抽样作为无偏基线 |
| 区间和停止（#13） | 每批 8 个视频后，算对全量分数的 95% 置信序列（不放回抽样版本）；区间落进一个等级就停，每次最多 24 个视频 | Waudby-Smith & Ramdas, Confidence sequences for sampling without replacement, NeurIPS 2020；Estimating means of bounded random variables by betting, JRSS-B 2024。实现是 confseq（MIT）里 `betting_cs` 的精简版 `ea_harness/confseq_lite.py`，和原版逐点一致 |
| `run:` 运行（#15） | 这个维度已评测过时，直接读 `/opt/t2v_runs/<运行>/eval/<维度>/` 的逐视频结果，给出精确分数、最弱和最强的 5 条提示词 | — |
| 规划输出（#19） | vLLM structured outputs 约束 `<think>…</think><tool>…</tool>` 或 `<summary>…</summary>` 的标签结构 | XGrammar（MLSys 2025）是 vLLM 默认的约束解码后端 |

- **只约束标签结构，不约束维度名字：** 同一个空间关系问题各采样 30 次，EA-3B 选「空间关系 / 场景 / 无法识别」的次数分别是：不约束 25/3/2，只约束结构 25/3/2，名字白名单 19/11/0。白名单会把模型想写的非标准名字（例如 "Basic Spatial Relationships"）推到别的合法名字上，所以没有用。
- **vLLM 字段名：** vLLM 0.31 会执行 `structured_outputs: {"regex": ...}`，而旧字段名 `guided_regex` 被悄悄忽略、不报错，所以只用前者。
- **取不到视频时：**
  - 比如 Google Drive 配额用完。抽到的视频取不到就跳过，并记在 `harness.unavailable` 里；跳过和视频的分数无关，估计不会偏。
  - 一个维度一个视频都取不到时，整次评测停下（`stopped: videos_unavailable`，退出码 3），不让规划模型把「没有数据」写成「模型不行」。
- **`color` 维度：** 检测不到物体的视频不计入平均，事先不知道有多少个，所以改用放回抽样版本的区间，更保守。
- **结果文件：** 第一项多了 `harness`（种子、批大小等）；每轮多了 `harness`（估计、区间、等级范围、视频数、停止原因）；最后一步多了 `evidence`。`eval_results.score` 仍是 `[估计, 本轮的视频]`，旧的读取代码照常能用。
- **实测（2026-10-22，modelscope-official，GPU 1 打分）：**
  - 问空间关系：3 轮共 72 个视频，用时 7 分钟，估计 0.286，区间 [0.109, 0.380]，等级 Low–Very Low。论文分数 0.3368 在区间内。
  - 另一个问题被规划模型带到了「场景」：72 个视频，估计 0.352，区间 [0.251, 0.524]，论文 0.3926 也在区间内。
  - `run:` 查询（全量规模的模拟运行）：3 个维度用时 6 秒。
- **自检：** `python /opt/Evaluation-Agent/tests/test_harness.py`，不需要 GPU，CI 也会跑。
  - 和 confseq 的参考值一致。
  - 按停止规则中途停下时，模拟 300 次的覆盖率是 97.3%。
  - 同一种子抽样顺序相同，跨轮不重复。
  - 过去 15 条 EA-3B 的原始输出都符合约束格式。

### Agent 回归测试（`/opt/Evaluation-Agent/regress/`）
用来检查改了 agent（runner、规划模型、提示词）以后，是变好了还是变坏了。

**题目和标准答案：**
- 题目在 `regress/golden.jsonl`：17 个问题，每个维度至少一个，其中几个是原版实测时出过错的问法。
- 被评模型都是 `modelscope-official`，标准答案是 VBench 论文里 ModelScope 的全量分数（就是 agent 回放的那批官方视频）。
- `run:<运行名>` 的问题会用那次批量评测的报告作为标准答案。

**怎么跑：**
```bash
source /opt/miniforge3/bin/activate /opt/venvs/vbench
/opt/Evaluation-Agent/open_ea.sh start                      # 先启动语言模型服务
cd /opt/Evaluation-Agent/regress
EVAL_GPU=1 python regress.py run --trials 3                 # 两个版本 × 17 题 × 3 次；可以 --only spatial_1,color 只跑几题
python regress.py score                                     # 离线打分，写 report.md / report.json
/opt/Evaluation-Agent/open_ea.sh stop
```
- 结果在 `/var/log/open-ea/regress/<版本>/<题目>/t<次>/`。
- 已跑完的试跑会跳过，中断后用同样的命令接着跑。

**指标：**
- 按估计值得到的等级：完全对的比例、差一级以内的比例。
- 改进版专有：区间盖住全量分数的比例、区间平均跨几个等级、定到单一等级的比例。
- 是否看了问题相关的维度。
- pass^k：k 次全对的问题比例（τ-bench, arXiv 2406.12045）。
- 每次评测的视频数和秒数。

**排除基础设施故障：** 因为取不到视频（比如 Drive 配额）而停下或崩溃的试跑单独计数，不算进上面的指标。

**耗时和配额：**
- 改进版每题约 5–8 分钟、几十个视频，原版每题 1–2 分钟。
- 全套（17 题 × 3 次 × 2 个版本）预计 5–7 小时，要从 Google Drive 取几千个视频。
- Drive 配额一天大约只够几百个，全套要分几天跑。2026-10-22 第一次跑到一半就用完了配额。

### Open-EA 实测（2026-10-15，被评模型 modelscope-official）
两个问题都跑通，用时 20 秒和 95 秒。和 VBench 论文里 ModelScope 的全量分数比（等级按 agent 自带的 `vbench_dimension_scores.tsv` 划分）：

| 维度 | agent 打的分 | agent 给的等级 | 论文全量分数 | 论文分数对应的等级 |
|---|---|---|---|---|
| subject_consistency | 0.9401（第 1 轮） | Low | 0.8987 | Very Low |
| multiple_objects | 0.6458 | Very High | 0.3898 | Low |
| object_class | 1.0 | Very High | 0.8225 | Low |
| spatial_relationship | 0.6977 | Very High | 0.3368 | Very Low |
| color | 1.0 | Very High | 0.8172 | Low |

- 结论普遍偏乐观。每轮只看 3 个视频，挑的又多是常见物体（猫、狗、鸟），分数很容易偏高。
- 规划模型写的理由不一定和实际评的内容对得上。例如一轮说要看「水下场景」，挑出来的却是弹吉他和洗碗。
- 会重复挑同一条提示词。
- 适合快速摸底、找出明显的短板，不能代替全量评测。
- 打分代码不是原因：agent 自带的打分代码和官方 VBench 逐行比过，只去掉了多卡和大分辨率缩放（ModelScope 视频只有 256 像素，用不到），同一个视频两边分数相同。差别来自抽样：同一条提示词的 5 个官方视频分数可以差很多，例如「a bicycle on the left of a car」是 1.0、0、0.24、1.0、1.0。
- 拆分差距的脚本：`/opt/Evaluation-Agent/ea_sampling_check.py`。它把一个维度的全部提示词、全部 5 个视频都打分，再和 agent 挑的 3 条对比。要先激活环境（否则 GRiT 会联网找 BERT）：
  ```bash
  source /opt/miniforge3/bin/activate /opt/venvs/vbench
  cd /opt/Evaluation-Agent
  python ea_sampling_check.py fetch spatial_relationship 4
  CUDA_VISIBLE_DEVICES=1 python ea_sampling_check.py eval spatial_relationship
  ```
- **Google Drive 配额：** 官方压缩包在 Google Drive 上，有每日下载配额，所有下载这个文件的人共用。超了以后所有请求都返回「Quota exceeded」，一般 24 小时内恢复。这期间 `modelscope-official` 只能用 `/opt/vbench_demo/t2v_replay` 里已缓存的视频，新提示词会报错。Hugging Face 上有同样的视频（`Vchitect/VBench_sampled_video`），但需要登录账号并同意条款，而且服务器访问不了 huggingface.co。

### 安装和改动
- 运行环境沿用 `/opt/venvs/vbench`，加装了 `openai==1.109.1` 和 `levenshtein==0.27.4`。只新增了包，没有升级任何已有的包（前后的 `pip freeze` 在 `/var/log/open-ea/`）。
- 对官方代码的 3 处改动，差异见 `/opt/Evaluation-Agent/PATCHES_SERVER.diff`，原文件在 `.orig_upstream/`，`apply_patches.py` 可以重新打：
  1. `tools.py` 注册 `modelscope-official`（代码在 `eval_models/official_replay/`）；
  2. `aesthetic_quality` 读本地 CLIP 权重，原来会下载到 `~/.cache/clip`；
  3. `appearance_style` 同上。
- agent 自带一份 VBench 代码，其中主体一致性通过 torch.hub 找 DINO。为了不联网，在 `/opt/vbench_cache/torch/hub/` 下加了指向本地 DINO 代码的软链接。
- 自检：
  ```bash
  python /opt/Evaluation-Agent/ea_tools_check.py fetch   # 每个维度取 3 个官方视频
  python /opt/Evaluation-Agent/ea_tools_check.py eval    # 断网跑 agent 的 15 个打分工具
  ```
  安装时 15/15 通过。
- vLLM：`/opt/venvs/vllm`（vllm 0.31.0、torch 2.13.0），给 Open-EA 用。
- 语言模型（都在 `/opt/models`，全部按官方 sha256 校验过）：
  - `ea-3b-tab`：Hugging Face `open-ea/ea-3b-tab`，revision `2d78a1c`（见 `.hf_revision`）。服务器访问不了 huggingface.co，所以由 Mac 取 HF CDN 的临时下载链接，服务器直接从 CDN 下载。没下训练用的 `training_args.bin`、`trainer_state.json` 等文件。
  - `Qwen2.5-3B-Instruct`：ModelScope `Qwen/Qwen2.5-3B-Instruct`。
- 两个模型都只有 3B，`open_ea.sh` 把每个服务的显存比例设成 0.4（官方脚本默认 0.7），两个服务放在同一张卡上。

## 用法五：批量评测（调用被测模型的 API）
给定被测模型的视频生成 API（OpenAI 格式，可配置），按 VBench 全部题目批量生成视频，再在所有维度上评测，输出报告和排行榜总分：
```bash
t2v-batch estimate --model <模型名> --suite t2v      # 先看视频数、花费、时间
t2v-batch run --model <模型名> --suite t2v --per-dim 1 --samples 1    # 新 API 先试跑
t2v-batch run --model <模型名> --suite t2v --yes      # 全量（4720 个视频）
```
配置、续跑规则、输出目录见 `/opt/t2v_batch/README.md`。网页的「批量评测」页可以做同样的事。跑完的 T2V 运行可以在「Agent 问答」页当被评模型用：填 `run:<运行名>`。

## 结果
- 输出在 `--output_path` 目录下的 `results_<时间>_eval_results.json`。
- 每个维度给出整体分数和每个视频的分数。`camera_motion` 给的是 7 种镜头运动各自的准确率。

## 已知情况
- **color 维度：** 如果所有视频里都检测不到提示词里的物体，上游代码会报 `ZeroDivisionError`。这是 VBench 自身的行为，不是安装问题；用真实生成的视频就不会出现。
- **真实照片自检：** `python /opt/VBench/real_photo_check.py` 用 scikit-image 自带的猫和咖啡杯照片做成视频，跑 color 和 object_class。安装时的结果：object_class 识别出猫和杯子（都是 1.0），color 正常跑完、没有报错。
- **安装自检：** `python /opt/VBench/smoke_test.py /tmp/vbench_check` 会用合成视频把 16 个维度各跑一遍，大约几分钟。合成视频的分数没有意义，只用来确认模型都能加载、能运行。
- **I2V 自检：** `python /opt/VBench/i2v_smoke_test.py` 用 scikit-image 自带的照片做成已知镜头运动的视频，跑全部 9 个维度。其中一组故意配了另一张照片做输入图，`i2v_subject` 应该明显偏低。`python /opt/VBench/i2v_standard_check.py` 用几张官方图片走一遍标准模式；因为只做了几个视频，日志里大量「required video is not found」是正常的。
- **对官方代码的改动（I2V）：** 共 4 项，涉及 4 个文件，差异见 `/opt/VBench/PATCHES_I2V.diff`，原文件备份在 `/opt/VBench/.orig_upstream/`。
  1. 官方 bug：`evaluate_i2v.py` 解析了 `--load_ckpt_from_local` 但没有往下传，导致总是联网下载。已改为传下去。
  2. `camera_motion` 在本地模式下读本地的 co-tracker，不再访问 GitHub。
  3. `i2v_background` 的 DreamSim 权重放在 `/opt/vbench_cache/dreamsim_model`，原来会下载到当前目录下的 `./models`。
  4. DreamSim 会改掉全局的 torch.hub 目录且不改回来。一条命令里先跑 `i2v_background` 再跑 `camera_motion` 时，后者会找不到本地权重，去 Hugging Face 下载并失败。已改为调用后恢复。
  - 已在断网（代理指向无效地址）的情况下验证：一条命令按「背景 → 镜头 → 主体」顺序跑 3 个维度，全部离线完成。
- **真实视频演示：** `/opt/vbench_demo` 里有两个模型（CogVideoX1.5-5B-I2V、Wan2.2-TI2V-5B）各 13 个官方生成视频，都是用官方提示词生成的，取编号 0。
  - 评测脚本：`run_demo.py`，结果汇总在 `summary.json`。
  - 视频是用 `/opt/VBench/tools/remote_zip.py` 从官方 Google Drive 的分卷压缩包里按需取出的，不用下载整包。
  - 官方 CogVideoX1.5 的压缩包缺第 5、6 卷，约 30% 的视频取不到。
- **官方图片集：** `crop/` 里有 1-1、8-5、7-4、16-9、3-2 五种比例。用官方裁图脚本从原图生成的 16-9 图片和 `crop.zip` 里的官方文件逐字节相同（355/355），所以其他比例也可以放心用脚本裁。

## 安装方式（重装时参考）
- `setup_env_step1.sh`：miniforge（清华镜像）→ conda 环境（Python 3.10、CUDA 12.1 编译工具、gcc 11）→ torch 2.4.1 和 VBench 依赖（北外 PyPI 镜像）。
- `setup_env_step2.sh`：从官方源码编译 detectron2（记录了 commit），可编辑安装 VBench，设置激活变量。
- `download_models.py`：从 ModelScope 和官方地址下载全部权重，并和官方公布的 sha256 逐个比对。
- I2V 额外装了 `dreamsim==0.2.1 peft==0.11.1 accelerate==0.34.2 open-clip-torch==2.32.0`（版本固定，避免升级 timm 和 transformers）。
- `download_i2v.py`：
  - co-tracker 代码固定在 commit `9ed0531`（2024-06-28）。这是 VBench 自带那份 co-tracker 代码对应的版本，逐个文件比对过 git 哈希。
  - cotracker2 权重从 ModelScope 下载，sha256 和 Hugging Face 官方一致。
  - DreamSim ensemble 权重来自官方 GitHub release。
  - 官方图片集来自 Google Drive。
  - 后两项没有公布哈希，用 zip 自带的 CRC 校验。
