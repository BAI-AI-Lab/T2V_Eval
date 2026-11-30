# 自定义题库

| 名字 | 文件 | 条数 | 用途 |
|---|---|---|---|
| `composite_v1` | `composite_v1.json` | 100 | 组合题：每条覆盖 7–13 个维度，用约 4% 的视频数覆盖全部 16 个 T2V 维度（#39） |
| `composite_v1_atomic` | `composite_v1_atomic.json` | 59 | 上面 20 条组合题（每类前 5 条）拆开后的单项题，用 VBench 原题的写法；试点时用来量出组合以后分数偏移多少 |
| `core_t2v_v1` | `core_t2v_v1.json` | 20 | 核心题库（文生视频）：每条带是/否检查表，judge 按 10 个维度打分，每条覆盖全部 10 个维度 |
| `core_i2v_v1` | `core_i2v_v1.json` | 20 | 核心题库（图生视频）：输入图取自 VBench-I2V 图片集的 11 个类别，每条覆盖 9–10 个维度 |
| `core_t2v_v2` | `core_t2v_v2.json` | 20 | `core_t2v_v1` 每条提示词末尾加 “One continuous shot, no cuts.”，检查表相同；新的运行用它 |
| `core_i2v_v2` | `core_i2v_v2.json` | 20 | `core_i2v_v1` 同样加这一句，检查表和输入图相同 |

## 核心题库 core_*_v1 / core_*_v2（judge 打分）
由 `make_core.py` 生成（`--check` 检查仓库里的文件是不是最新的）；v2 = v1 每条提示词末尾加 “One continuous shot, no cuts.”，judge 看到的仍是 v1 的提示词。**审题看 [`core_v1_review.md`](core_v1_review.md)**（两版共用），里面有维度定义、合并自哪些 VBench 维度、通用检查项，以及每道题的中英文提示词和检查项。

| 维度 | 合并自 | 适用 |
|---|---|---|
| 画面质量 | imaging_quality + aesthetic_quality | 共用 |
| 时序一致性 | subject_consistency + background_consistency + temporal_flickering | 共用 |
| 运动质量 | motion_smoothness + dynamic_degree | 共用 |
| 物理合理性 | 新增（VBench-2.0 Physics） | 共用 |
| 结构保真 | 新增（VBench-2.0 Human Anatomy，扩展到动物和物体） | 共用 |
| 动作与事件 | human_action，扩展到多步事件 | 共用 |
| 镜头与风格 | temporal_style + appearance_style（+ camera_motion） | 共用 |
| 内容完整 / 属性绑定 / 空间关系 | object_class + multiple_objects + scene / color / spatial_relationship | 只 T2V |
| 首帧主体保真 / 首帧背景保真 / 文本要求的变化 | i2v_subject / i2v_background / 新增 | 只 I2V |

规则：
- **一个事实只算一个维度。** 每个检查项只属于一个维度。事件是否发生只在「动作与事件」（I2V 新出现的东西在「文本要求的变化」）里问一次；跟它有关的物理项写成「当……时」的条件项，事件没发生就算通过，免得一个失败扣两个维度的分。
- **结构项问看得见的错误**（「没有多出、缺少或粘连的腿」），腿被水挡住不算错。
- **只放能检查的要求**：镜头只用 VBench 的 7 种（左右摇、上下摇、推、拉、固定），由工具测量；不放 judge 判断不了的要求（比如「慢动作」）。
- 镜头分布：T2V 固定 5 / 左摇 4 / 右摇 2 / 上摇 2 / 下摇 2 / 推 3 / 拉 2；I2V 固定 5 / 右摇 4 / 左摇 2 / 上摇 2 / 下摇 2 / 推 3 / 拉 2。T2V 有 5 条风格化（水彩、黏土、日式动画、油画、3D 卡通）。
- 提示词约 30–50 个英文词；视频文件按题号命名（`t01-0.mp4`），因为提示词太长不能当文件名。

用法：`t2v-batch run --model <模型> --suite t2v --prompts composite_v1 --samples 2`，或者在网页「批量评测」页选「题库」。两个文件都由 `make_composite.py` 生成：同一个种子生成的结果完全相同，CI 会检查仓库里的文件是不是最新的。

## 为什么要组合题
- **误差主要取决于每个维度有多少条题目，不取决于题目总数。**
  - VBench 原题 944 条，平均每条只算 1.4 个维度。只测 100 条的话，每个维度只有 6–9 条，「对/错」型维度的误差约 ±0.2。
  - 组合题每条同时算多个维度，100 条题能让多数维度有 50–100 条。
- **成本**：100 条 × 2 个视频 = 200 个视频，而标准 VBench 是 4720 个。

## 每个维度有多少条题（默认 40 / 30 / 20 / 10）
| 维度 | 条数 | | 维度 | 条数 |
|---|---|---|---|---|
| overall_consistency | 100 | | object_class | 80 |
| subject_consistency | 100 | | scene | 80 |
| background_consistency | 100 | | multiple_objects | 70 |
| aesthetic_quality | 100 | | spatial_relationship | 70 |
| imaging_quality | 100 | | color | 50 |
| temporal_style | 90 | | appearance_style | 30 |
| motion_smoothness | 90 | | human_action | 20 |
| dynamic_degree | 90 | | temporal_flickering | 10 |

四类的条数都是参数（`--color --style --action --static`）。比如更关心人物动作，可以把 `--action` 调大、把 `--style` 调小。

## 四类题目
| 类 | 例子 | 计入的维度 |
|---|---|---|
| 颜色（40） | a red teddy bear on the top of a couch in a nursery, tilt up | 物体类别、多物体、颜色、空间关系、场景、时间风格、整体一致性 + 6 个画面质量维度 |
| 风格（30） | a cat on the top of a chair in a basement, oil painting, zoom in | 同上，但没有颜色，多了画面风格 |
| 动作（20） | A person is flying a kite, featuring a steady and smooth perspective | 人物动作、时间风格、整体一致性 + 6 个画面质量维度 |
| 静态（10） | In a still frame, a green book in a classroom | 时间闪烁、物体类别、颜色、场景、整体一致性 + 4 个静态画面质量维度 |

6 个画面质量维度是：主体一致性、背景一致性、运动平滑度、动态程度、美学质量、成像质量。静态题不算运动平滑度和动态程度。

## 规则
- **标签只用 VBench 自己的类别：** 物体是 COCO 的 79 类，颜色 9 种，空间关系 4 种，场景 86 个，画面风格 9 种，时间风格是 10 种镜头运动，动作是 Kinetics 类别。这样 VBench 的检测和识别模型都认得。
- **标注直接写，不反推：** `auxiliary_info` 由生成题目用的结构化参数直接写出来，不从句子里反推。每条题还带一个 `spec`，以后做问答式打分、生成单项对照题都要用到。
- **保证题目合理：**
  - 物体和场景都在同一组里配对（街道 / 室内 / 厨房 / 农场），不会出现「谷仓里的船」。
  - 「在……上面」只用能放东西的物体（桌子、长椅、床……），「在……下面」只用能在底下藏东西的物体（桌子、椅子、长椅、床、伞）。前一个物体必须是小物体。
- **颜色和风格不放在同一条题里：** 非写实风格（黑白、像素画……）会让 GRiT 读不出颜色。
- **动作的写法：** 用通顺的英文，例如 "making the bed"；评分用的标签是标注里的原始类别名 "making bed"。
- **题目里不能有 `-`、`/`、`:`、`?` 等字符：** VBench 按 `<题目>-<编号>.mp4` 存视频，并且按 `-` 切分文件名。

## 必须打的 VBench 补丁（`vbench/PATCHES_COMPOSITE.diff`）
VBench 有两个打分器从句子里截取标签，换成组合题会悄悄算错：
- `color.py`：把题目里的 `a `、`an ` 和颜色词删掉，剩下的部分当作物体名。
- `human_action.py`：从文件名里截 `person is ` 后面的部分当作动作标签。

补丁让它们优先读 `auxiliary_info` 里的 `object` / `action`；没有这两个字段时，行为和原来完全一样。

**验证（2026-10-22，GPU 1）：** 用缓存的官方 ModelScope 视频（6 个颜色、3 个动作），改成组合题的文件名后再评：

| 打分方式 | 颜色 | 人物动作 |
|---|---|---|
| 原版打分器 + 原题名 | 0.9375 | 0.6667 |
| 打补丁后 + 组合题名 | 0.9375，逐个视频完全一致 | 0.6667，逐个视频完全一致 |
| 不打补丁 + 组合题名 | 直接崩溃（除零） | 0.0，3 个全判错 |

## 结果怎么看
- **不能和 VBench 排行榜、等级表比较。** 组合题比原题难，各维度之间也会互相牵连：
  - 物体 A 没生成出来，颜色和空间关系会一起失败。
  - 镜头运动本身会拉低背景一致性和主体一致性。
  - 报告里不给等级，并标明用的是自定义题库。
- **只在同一题库的运行之间比较**，最好用配对比较（`t2v-batch compare`）。
- **Evaluation Agent 不用这类运行：** agent 只在 VBench 原题上抽样，网页上不会出现 `run:<组合题运行>`。

## 试点（还没做，需要真实模型的视频）
1. 用一个真实模型生成 `composite_v1` 的前 20 条（每类 5 条）和 `composite_v1_atomic` 的 59 条，每条 2 个视频，一共约 160 个视频。
2. 人工抽查每个维度的打分对不对，特别是空间关系、颜色和场景在复杂画面里的检测。
3. 对比组合题和单项题的分数，看偏移有多大、各维度之间的相关有多强。偏移太大的维度（比如场景识别被物体干扰），下一版改写法或单独出题。
4. 定下各类的条数，生成 `composite_v2`。
