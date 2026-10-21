# T2V_Eval

BAI AI Lab 的文生视频（T2V）/图生视频（I2V）模型评测服务，部署在实验室的 4×RTX 4090 服务器上：

- **VBench**（1.0 的 16 个维度）和 **VBench-I2V**（9 个维度）：全量评测。
- **Evaluation Agent / Open-EA**（VBench 团队，ACL 2025）：用一句英文提问，agent 自己挑维度和提示词、抽少量视频打分、写结论。全部在本机运行，不需要任何 API key。
- **网页界面**：在浏览器里启停服务、提问、看日志和历史结果（含视频动图预览）。
- **批量评测**（网页上的「批量评测」页，命令行是 `t2v-batch`）：在网页上添加被测模型的视频 API（base url、模型名、API key）后，按 VBench 全部题目批量生成视频，再在所有维度上评一遍、出报告。跑完的 T2V 运行可以当成 agent 的被评模型 `run:<运行名>`。见 [`batch/README.md`](batch/README.md)。

这个仓库只放**我们自己写的代码和对上游的补丁**。上游代码、Python 环境和模型权重都在服务器上，不在仓库里。

## Evaluation Agent 简介
[Evaluation Agent](https://github.com/Vchitect/Evaluation-Agent) 是 VBench 团队的评测 agent（ACL 2025）。VBench 全量评测要把每个维度的全部提示词各生成 5 个视频；agent 只抽少量视频，几十秒到几分钟就能给出一个初步判断。

**怎么工作：** 你用一句英文提问，例如 `How well does the model preserve subject consistency?`，agent 会：
1. 选一个 VBench 维度；
2. 从这个维度的官方提示词里挑 3–9 条；
3. 让被评模型生成这几条的视频（每条 1 个），用 VBench 打分；
4. 根据分数决定下一轮查什么，最后写一段结论。每一轮的维度、提示词、分数、等级和理由都会保存下来。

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
- 命令行：`/opt/Evaluation-Agent/open_ea.sh start | ask "<问题>" [被评模型] | stop | status`。两个语言模型服务在 GPU 0 上约占 19 GB 显存，打分在 GPU 1 上。用完一定要 `stop`。

**注意：** agent 每轮只看 3 个左右的视频，挑的多是常见物体，结论普遍偏乐观（实测中有的维度比论文全量分数高好几个等级）。规划模型写的理由也不一定和实际评的内容对得上。它适合快速摸底、找明显短板，**不能代替 VBench 全量评测**。打分代码已和官方 VBench 逐行核对过，差别来自抽样。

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
- **patches**：`scripts/check_patches.sh`。
- **secrets**：gitleaks。
- **batch**：用模拟 API 测试批量生成的安全规则（`batch/tests/test_generate_mock.py`，不需要 GPU）。

**下一步（CD）：** 合并到 `main` 后自动在服务器上运行 `deploy/install.sh`。这需要给 GitHub Actions 一个能登录服务器的方式（部署用的 SSH key 或 self-hosted runner），要先和管理员定好服务器的登录方式再加。
