# 批量评测（t2v-batch）

给定被测模型的视频生成 API，按 VBench 的全部题目批量生成视频，再用 VBench 把所有视频在所有维度上评一遍，最后出报告（每个维度的分数、等级、覆盖率，以及排行榜的总分）。

- **文生视频（T2V）**：944 条提示词 × 5 个 = 4720 个视频，16 个维度。VBench 的列表有 946 条，其中 2 条重复，各只生成一次。
- **图生视频（I2V）**：1118 组「图片 + 提示词」× 5 个 = 5590 个视频，9 个维度，输入图用 VBench-I2V 官方图片集。

装在服务器的 `/opt/t2v_batch`，命令是 `t2v-batch`。结果在 `/opt/t2v_runs/<运行名>/`。

## 1. 配置被测模型（一次）
**在网页上做**（`ea-webui`，打开方式见仓库 README）：「批量评测」页 →「被测模型」→「添加模型」，填：

| 字段 | 说明 |
|---|---|
| 名称 | 在网页和命令里用的名字 |
| 模型名、base url | 平台上的模型名，以及平台的地址，例如 `https://api.xxx.com/v1` |
| API key | 只保存在服务器的 `/etc/t2v_eval/secrets.env`（权限 600，不进 git 仓库），保存后网页上也看不到；编辑时留空表示不改 |
| 请求格式 | `multipart`（OpenAI 的格式）或 `json` |
| T2V / I2V 参数 | 每次请求都带的时长 `seconds`、分辨率 `size`，原样发给 API；I2V 的输入图用文件上传还是 base64 |
| 并发数 | 按平台的并发上限填 |
| 价格、每个视频的生成时间 | 只用来估算花费和时间 |
| 高级设置（JSON） | 平台和 OpenAI 不完全一样时再改：接口路径 `paths`，返回里任务 id、状态、视频链接所在的字段 `id_field` / `status_field` / `result_url_field`（可以写 `data.task_id` 这样的路径），`extra_fields`、`headers` 等 |

保存后点「检查连接」：它请求一次 `GET {base url}/models`，不产生费用，能看出服务器连不连得上、key 有没有被拒绝。有的平台没有这个接口，这时 key 对不对要试跑才知道。

不用网页也可以：把 [`models.example/openai_compatible.json`](models.example/openai_compatible.json) 复制成服务器上的 `/etc/t2v_eval/models/<名称>.json` 填好，key 以 `<api_key_env>=...` 写进 `secrets.env`。`t2v-batch models` 列出已有的配置。

请求体和 OpenAI 格式完全不同的平台，可以按类型（`t2v` / `i2v`）写 `path` 和 `body` 模板，模板里的 `"{prompt}"`、`"{image_base64}"`、`"{image_data_url}"` 会被替换，其余原样发送。`fatal_codes` 列出返回体 `code` 里表示“没余额、没权限”的错误码，遇到就整批停下，不会一直等。现成的例子是可灵官方 API：[`models.example/kling-4.0.json`](models.example/kling-4.0.json)（720p、10 秒，文生视频 16:9，图生视频用首帧图）。

## 2. 先估算，再小规模试跑
网页上：选模型 →「填入试跑设置」→「估算」→「开始」。命令行：
```bash
t2v-batch estimate --model <模型名> --suite t2v                 # 视频数、花费、时间，不发任何请求
t2v-batch run --model <模型名> --suite t2v --per-dim 1 --samples 1 --run <模型名>-t2v-试跑
```
**第一次接新 API 一定先试跑。** 试跑只有 11 个 T2V 视频（I2V 是 3 个），能尽早发现参数格式不对之类的问题，再花钱跑全量。

## 省钱：组合题题库
`--prompts composite_v1`（网页上选「题库」）用 100 条组合题代替 VBench 的 944 条：
- 每条题同时计入 7–13 个维度，16 个维度都能覆盖。
- 100 条 × 2 个视频只要 200 个视频，标准评测是 4720 个。
```bash
t2v-batch run --model <模型名> --suite t2v --prompts composite_v1 --samples 2 --run <模型名>-comp
```
- 分数不能和 VBench 排行榜比较，报告里也不给等级。只在同一题库的运行之间比较，比如用 `t2v-batch compare`。
- 需要 `vbench/PATCHES_COMPOSITE.diff`，`deploy/install.sh` 会自动打上。
- 设计、规则、验证结果和试点计划见 [`datasets/README.md`](datasets/README.md)。

## 核心题库 + judge 打分（T2V、I2V 各 20 条）
`--prompts core_t2v_v2` / `--prompts core_i2v_v2`（网页上选「题库」，再选 judge 模型）：
- 每套 20 条题，每条带一份是/否检查表，按 10 个维度打分（7 个两套共用，3 个各自独有；维度定义和每道题的检查项见 [`datasets/core_v1_review.md`](datasets/core_v1_review.md)，v1、v2 共用）。
- v2 和 v1 只差一句：每条提示词末尾加了 “One continuous shot, no cuts.”。原因是可灵 4.0 默认会自己切镜头，而检查表要求不切。judge 看到的仍是 v1 的提示词，免得这句话影响它判断有没有切镜。新的运行用 v2；v1 和 v2 的分数不能当作模型差距比较（`compare` 会提示）。
- 默认每条 4 个视频：每个模型 T2V、I2V 各 80 个视频。
- 不用 VBench 打分：镜头运动由工具测量（VBench-I2V 的 CoTracker 镜头分类 + RANSAC 全局运动拟合），其余检查项由 judge 模型回答，每个维度单独调用一次（`judge.py`）。事件顺序和数量让 judge 报帧号、报数字，由程序比较；只有画面、时序、运动三个维度的调用给 judge 看提示词。
- I2V 核心题库只能用 16-9 的输入图（检查项是按 16-9 裁剪写的）。
```bash
t2v-batch run --model <模型名> --suite t2v --prompts core_t2v_v2 --judge deepseek-flash --run <模型名>-core-t2v
t2v-batch run --model <模型名> --suite i2v --prompts core_i2v_v2 --judge deepseek-flash --run <模型名>-core-i2v
```
- judge 配置：把 [`judges.example/deepseek-flash.json`](judges.example/deepseek-flash.json) 复制成服务器上的 `/etc/t2v_eval/judges/deepseek-flash.json`；key 写进 `secrets.env`（`DEEPSEEK_API_KEY=...`），或者在网页上选了 judge 之后直接粘贴。
- 结果：`judge/<视频>.json`（每次调用的原始回答和 token 用量）、`judge/calls/<视频>.jsonl`（每次调用一返回就追加的原始回答，续跑用）、`judge/camera.json`、`judge/usage.jsonl`（每次调用的花费）、`judge_status.json`，报告是 `report.md` / `report.json`。
- 续跑：judge 中途停了（kill、崩溃、断网、余额不足），用同样的命令再跑一次，只补缺的调用，已经返回的回答不会再花钱。judge 设置、题目的检查项或视频文件本身变了，对应的视频会重评。结果文件是原子写入的；万一有文件损坏，会从保存的回答重新算这个视频，不会让整个运行停下。`judge_status.json` 里的调用次数和花费是所有续跑加起来的总数。
- 分数只能和同一题库、同一 judge 设置的运行比较（`t2v-batch compare` 会检查）。
- 实测花费（DeepSeek V4.1 Flash，16 帧，推理强度 low）：每个视频约 9–10 次调用，第一次之后帧都走缓存，约 0.003–0.01 美元一个视频。
- judge 的能力边界和这样用的原因见 `judge.py` 开头和 LOGBOOK 2026-11-25。

## 3. 全量
```bash
setsid nohup t2v-batch run --model <模型名> --suite t2v --yes > /tmp/<模型名>-t2v.log 2>&1 &
setsid nohup t2v-batch run --model <模型名> --suite i2v --ratio 16-9 --yes > /tmp/<模型名>-i2v.log 2>&1 &
```
- 超过 200 个新视频、或者预计花费超过 200（按配置里 `price_per_video` 的币种）时，必须加 `--yes`。
- `--ratio`：I2V 输入图的比例（`1-1 8-5 7-4 16-9 3-2`），选和模型输出最接近的。
- `run` 依次做三步：`generate`（生成）、`evaluate`（评测）、`report`（报告）。三步也可以分开运行。

## 网页界面
网页（`ea-webui`，打开方式见仓库 README）的「批量评测」页做的是同样的事：
- **新建**：选模型、类型和题目范围，点「估算」看视频数、花费和时间；超过 200 个新视频或预计花费超过 200 时要勾选确认才能开始；核心题库要先设置好 judge 的 key 才能开始（否则视频付了钱也打不了分）。
- **运行列表**：每个运行的生成和评测进度，可以「停止」或「继续」；「继续」会先估算剩下的部分。
- **详情**：总分、每个维度的分数 / 等级 / 覆盖率、失败原因、日志；可以下载 `report.md`，也可以删除整个运行（视频、结果和报告一起删）。

## 对比两个运行
```bash
t2v-batch compare --run <运行A> --vs <运行B>      # 加 --json 输出机器可读结果
```
- 逐维度和逐总分给出 B − A 和配对的 95% 区间：同一条提示词在两个运行里的权重相同，题目本身难易带来的波动会抵消。
- 结论分四种：「B 更高」「A 更高」「差别不显著」，以及共同提示词少于 10 条时的「题目太少」。
- 两个运行的提示词不完全相同时，只比较共同的提示词，表里的分数是共同提示词上的平均分，并会给出提示。
- 网页「批量评测」页的「对比两个运行」卡片做的是同样的事。

## 横评：同一道题的两个视频放在一起比（核心题库）
`compare` 比的是两个运行各自的检查表分数。检查表只问“有没有做到”，两个视频都做到了时分不出谁更好（2026-12-04：MAGI-2 的检查表分数比 Kling 4.0 高 4.2 分，看过视频的人却认为它并不更好）。`pairwise` 让 judge 同时看同一道题、同一样本序号的两个视频，按维度说哪个更好、为什么、在哪几帧看到的：
```bash
t2v-batch pairwise --run <运行A> --vs <运行B> --samples 0,1 --estimate   # 先看调用次数
t2v-batch pairwise --run <运行A> --vs <运行B> --samples 0,1 --yes        # 超过 200 次调用要加 --yes
t2v-batch pairwise-report --run <运行A> --vs <运行B>                    # 只重新生成报告
```
- 维度：核心题库的 10 个维度，加上检查表没有覆盖的“美感”和“真实感”，共 12 个。没有对应检查项的维度只在要求了的题目上问（例如没有要求风格的题目不问风格）。
- 盲评：两个视频叫“视频 1 / 视频 2”，缩放到同样大小（分辨率低的也放大到同样大小），按相同时刻取帧（两个模型的帧率可能不同）。两段视频时长不同时只比较共同的前一段，报告会标出。每个维度问两次，第二次交换左右；一次 A、一次平局算 A，一次 A、一次 B 算平局，并记为“左右翻转”。只有一种顺序有可用回答时不给结论（只有一种顺序会保留位置偏好），续跑时只补问缺的那一次。
- 运动维度用 4 段、每段 4 张连续帧（隔 2 帧），其余维度用平均取的 16 帧。
- 证据链：判某一方胜时必须引用两个视频各自的帧（一个好在哪、另一个差在哪），否则这次回答作废、重问一次；同一次调用里还要对两个视频分别回答这个维度的检查项。报告里每个结论都附有两种左右顺序下的理由、引用帧的截图、两个视频答案不同的检查项。
- 镜头运动不让 judge 判断：由工具测量（两个运行各自的 `judge/camera.json`）决定哪个视频做到了要求；judge 只在要求了风格时比较风格，两者相加。
- 结果：`$T2V_RUNS_DIR/pairwise/<A>__vs__<B>/`，里面有 `pairs/<题目-样本>.json`、`calls/*.jsonl`（续跑用）、`usage.jsonl`、`status.json`、`report.md` / `report.json`、`frames/`（引用帧截图）。中断后用同样的命令再跑，只补缺的调用；换了 `--dims`、补测了镜头（`camera.json`）也不会重问已经返回的调用。视频文件或检查项变了、judge 设置或提问的写法变了，才会重问。
- 停止：`touch <输出目录>/STOP`（正在判的几对会先做完）；下次运行 `pairwise` 时会自动删掉这个文件。
- 报告：每个维度的 A 胜 / 平 / B 胜、B 胜率（B 胜 = 1，平 = 0.5）和按题目重抽样的 95% 区间、按题目的符号检验、左右翻转率、与检查项矛盾的比例。共同题目少于 10 道时只给数字，不下结论。
- 校准：judge 的结论要先和人工判断对照。把人工标注写进输出目录的 `human.json`（`{"<题目-样本>": {"<维度>" 或 "overall": "A" | "B" | "tie"}}`），报告会给出每个维度与人工的一致率；没有 `human.json` 时报告标“未校准”，不宣布总体胜者。
- 人工盲评：`batch/vote/` 是给很多人同时打分的网页（服务器上运行）。评分人看到同一对视频，左右随机、不显示模型名，按整体、画面质量、运动与物理、提示词遵循四个方面选哪边更好；导出的 `human_<类型>.json` 就是这里的 `human.json`。用法见 [vote/README.md](vote/README.md)。
- 两个运行必须是同一题库、同一类型、检查项相同；只比较两边都有的题目和样本序号。
- 实测（DeepSeek V4.1 Flash）：每次调用约 0.004 美元、约 20 秒，每对视频 20–24 次调用。

## 让 agent 回答关于这个模型的问题
T2V 的运行只要覆盖了全部提示词（没有用 `--per-dim`），就可以当成 agent 的被评模型：在「Agent 问答」页把被评模型填成 `run:<运行名>`。
agent 会直接用这次已经生成的视频，不会再调用 API。

## 中断和续跑
- **随时可以停**：`t2v-batch stop --run <运行名>`、网页上点「停止」，或者直接 kill。停止后 `run` 不会接着去评测只生成了一半的视频。
- **用同样的命令再跑一次就会接着来**：
  - 已经生成好、能正常打开的视频不会再生成；
  - 已经提交的任务会接着查询，不会重新提交，不会重复付费；
  - 平台拒绝的提示词（比如内容审核不通过）只记一次，不会反复重试，报告里会列出来。要重试就加 `--retry-failed`。
- **付过钱的视频一定留住**：
  - 平台报告生成完成后，先把任务 ID 和视频链接写进 `manifest.jsonl`（`generated`），再下载。
  - 下载失败（链接过期、防盗链、传到一半断开）不算生成失败：记为 `download_error`，任务 ID 保留，下次运行重新向平台要链接再下载，不重新生成。`--retry-failed` 也不会重新生成它们。
  - 连续 3 个视频下载失败（`max_download_failures`）就整批停止，免得继续付钱生成下载不下来的视频。修好后再运行一次即可把它们下载下来。
  - 下载下来但打不开的文件不会扔掉，放在运行目录的 `unreadable/` 里（不放进 `videos/`，因为 VBench 会扫那里）。
  - 已完成的视频文件被删了，下次运行按任务 ID 重新下载，不重新生成。
  - 只有加 `--resubmit-lost` 才会重新生成（再付一次钱）那些平台已经不再提供下载的视频。它不会先试下载，所以先不加它跑一次（会重试下载），还下载不了的再用它。如果这次重新提交没成功（比如余额不足），下次不加它运行时会回到原来那个任务去下载，不会自动付钱。
  - 运行中途视频文件被删了，同一次运行里也会按任务 ID 重新下载；查询一个已有任务时出错（比如网关返回 4xx），记为 `error` 保留任务 ID，下次接着查；连续 3 次运行都这样才记为 `failed`，之后要不要用 `--retry-failed` 再付一次钱由你决定。
  - 平台后来把一个已经生成过的任务报告成失败（比如过期），仍记为 `download_error`，不会被 `--retry-failed` 重新生成。
- **提交的回答丢了也不重复付钱**：每次提交前先在 manifest 写 `submitting` 和一个随机键，键随请求发出（可灵是 `options.external_task_id`，OpenAI 格式是 `Idempotency-Key` 请求头）。提交超时、进程被杀、平台回了一个没有任务 ID 的答复时，重试和重跑先按键查任务（配置 `paths.lookup`，可灵是 `GET /tasks?external_task_ids=`），查不到才用同一个键再发；用同一个键再发被拒绝时记为 `error`（带键），下次再查，不记成失败。重新提交（被并发拒绝、`--retry-failed`）用新键。
  - 剩下的缺口：既不能按键查任务、也不认 `Idempotency-Key` 的平台，回答丢失时仍可能重复提交。
  - 只有平台明确回答「没有这个键的任务」才算没找到（可灵：HTTP 200、`code` 0、`data: []`，2026-11-30 用一个随机键实测，查询不收费）；查询出错或回答看不懂一律当作暂时失败，稍后再查，不会因此重发。用同一个键重发之前，先隔 `lookup_settle_s`（可灵 20 秒）再查 3 次，免得刚创建的任务还没出现在列表里。
  - 还没验证：可灵会不会拒绝重复的 `external_task_id`（要花钱才能试）。上面的等待和查询把风险压到很小，但不是零。
- **限流和并发**：遇到 429 会等待后重试，不计入重试次数。被平台以超并发为由判失败、但没开始也没扣费的任务（配置 `requeue_failures`，可灵是 `parallel task over resource pack limit`），会等一会儿用新键重新提交；同一个任务连续 50 次这样就先放下（记为 `error`），下次运行再试。
- **整批停止**：key 错误、余额不足、没有权限（401/402/403，或配置 `fatal_codes` 里的业务码，比如可灵用 HTTP 429 返回的「余额不足」1101/1102）时整批停止（退出码 3），不会把所有任务都标成失败。停止时正在等待限流的任务也不会再提交。
- **按轮次生成**：先生成每条提示词的第 1 个视频，再生成每条的第 2 个……中途停下时每条提示词都已经有视频。`generate --rounds K` 只生成到第 K 轮，之后不加 `--rounds` 再跑一次就补齐剩下的。
- **同一个运行同时只能有一个 `generate`**：第二个会以退出码 5 退出，什么都不写（两个同时跑会为同一个视频付两次钱）。

## 进度和结果
- `t2v-batch list`：所有运行。
- `t2v-batch status --run <运行名>`：生成进度、每个维度的评测状态。
- **评测**：每个维度一个进程，自动用空闲的 GPU（显存占用低于 1.5 GB 的卡），也可以 `--gpus 0,1` 指定。
  - 已经评完、而且视频没有变过的维度会跳过；之后又生成了新视频的维度会重新评。
  - 一个视频都没有的维度标为「跳过」。
- **报告**：`report.md`（中文，可直接看）和 `report.json`。
  - 每个维度和总分都有 95% 区间：按提示词做聚类 bootstrap，同一提示词的几个视频算一簇（`stats.py`）。区间只说明换一批同类题目时分数会变化多少；提示词少于 10 条时不给。
  - 近期模型上已饱和或接近随机的 4 个维度标为「仅作检查」，依据见仓库 README。
  - 总分需要全部维度都有分，缺任何一个就不算，不会当 0 处理。
  - 用了 `--per-dim`、`--samples` 不是 5，或者有视频缺失时，报告会标明「不是标准评测，不能直接和排行榜比较」。

运行目录里有：
- `run.json`：这次运行的设置，不含 key。
- `manifest.jsonl`：每个视频的提交、生成完成（含任务 ID 和链接）、下载完成、失败记录。
- `videos/`、`eval/<维度>/`、`logs/`；下载下来但打不开的文件在 `unreadable/`。
- `generate_status.json`、`evaluate_status.json`、`report.md`、`report.json`。

## 花费和时间（全量）
- **数量**：每个模型 T2V 4720 个 + I2V 5590 个视频。按每个视频几元算，一个模型就是上万元。
- **生成时间**：主要看平台的并发上限，并发 5、每个视频 2 分钟的话，T2V 大约要 30 小时。`estimate` 会按配置算。
- **评测时间**：本地 4 张 4090，每个维度一张卡。还没有用全量 4720 个视频测过；小规模试跑（每个维度 4–8 个视频）时每个维度 6–14 秒，主要是加载模型的时间。全量的实际用时会记在 `evaluate_status.json` 里。

## 测试（不花钱）
`mock_video_api.py` 是一个本地的模拟 API，格式和 OpenAI 的视频接口一样，可以模拟延迟、限流、拒绝、多种返回格式，以及下载故障（`GET /mock/fault?content=404|garbage|drop|ok[&n=N]`）：
```bash
python mock_video_api.py --port 18080 --key mock-key &
cp models.example/mock.json /etc/t2v_eval/models/mock.json   # key：MOCK_VIDEO_API_KEY=mock-key
t2v-batch run --model mock --suite t2v --per-dim 2 --samples 2
```
`python tests/test_generate_mock.py` 不需要 GPU，检查生成的安全规则（包括各种下载故障之后每个视频只付一次钱），CI 每次都会跑。
`python tests/test_kling_adapter.py` 离线检查可灵配置拼出的请求、查询结果的解析，以及哪些错误码会停下整批。
`python tests/test_judge.py` 用脚本化的假 judge 跑完核心题库的打分、报告和对比（不联网、不需要 GPU），也检查题库文件是不是 `make_core.py` 的最新输出，以及 judge 中途出错、余额不足、结果文件损坏、视频换了之后的续跑（只补缺的调用）。

## 已知限制
- 目前只有 OpenAI 格式的适配器，靠配置项覆盖各平台的差异。差异太大的平台可以写一个 Python 类，用 `"adapter": "python:模块.类名"` 接入。
- 「时间闪烁」维度按 VBench 的规则，只用 5 个视频都是静态的提示词。`--samples` 小于 5 时改为逐个视频过滤，报告会标明。
