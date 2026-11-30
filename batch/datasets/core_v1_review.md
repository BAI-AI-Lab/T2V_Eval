# 核心题库 v1 / v2：题目审阅表

v2 和 v1 只差一句：每条提示词末尾加上「一镜到底，不切换镜头。」（英文 “One continuous shot, no cuts.”），检查表完全相同。原因：可灵 4.0 默认智能分镜，会自己切到特写，而每道题的通用检查项都要求不切镜头（LOGBOOK 2026-11-30）。judge 看到的仍是 v1 的提示词（不含这一句），免得「不切镜头」影响它对切镜检查项的判断。v1 和 v2 的分数不能当作模型分数互相比较。

由 `make_core.py` 生成，不要手改。每道题都带一份是/否检查表，每一项只属于一个维度。「通用」项每道题都有，写在最前面一次，下面各题只列本题特有的项。「……时」开头的物理项是条件项：那个情况在视频里没出现就算通过（是否出现由动作与事件或文本要求的变化单独检查）。

## 维度

| 维度 | 合并自 | 适用 |
|---|---|---|
| 画面质量 `visual` | imaging_quality + aesthetic_quality | 两套共用 |
| 时序一致性 `temporal` | subject_consistency + background_consistency + temporal_flickering | 两套共用 |
| 运动质量 `motion` | motion_smoothness + dynamic_degree | 两套共用 |
| 物理合理性 `physics` | new (VBench-2.0 Physics / Commonsense) | 两套共用 |
| 结构保真 `structure` | new (VBench-2.0 Human Anatomy, extended to animals and objects) | 两套共用 |
| 动作与事件 `action` | human_action, extended to multi-step events | 两套共用 |
| 镜头与风格 `camera_style` | temporal_style + appearance_style (+ camera_motion) | 两套共用 |
| 内容完整 `content` | object_class + multiple_objects + scene | 只 T2V |
| 属性绑定 `attribute` | color, extended to material and clothing | 只 T2V |
| 空间关系 `spatial` | spatial_relationship, extended to direction of movement | 只 T2V |
| 首帧主体保真 `subject_fidelity` | i2v_subject | 只 I2V |
| 首帧背景保真 `background_fidelity` | i2v_background | 只 I2V |
| 文本要求的变化 `text_change` | new | 只 I2V |

## 通用检查项（每道题都有）

| 维度 | 检查项 |
|---|---|
| 画面质量 | 每一帧都清晰干净，没有明显模糊、噪点或压缩块 |
| 画面质量 | 画面上没有叠加水印、台标、字幕、乱码文字或黑边 |
| 画面质量 | 没有渲染瑕疵：纹理融化或涂抹、色块、表面扭曲 |
| 画面质量 | 光照、色彩和曝光自然，与场景和要求的风格相符 |
| 时序一致性 | 相邻帧之间没有突然跳变、切镜或换场景 |
| 时序一致性 | 没有物体或人物无缘无故出现或消失 |
| 时序一致性 | 每个主体从头到尾都是同一个（脸、身形、衣着、颜色、花纹不变） |
| 时序一致性 | 背景的布局和外观保持一致（镜头运动和提示词要求的变化除外） |
| 时序一致性 | 没有非预期的亮度、颜色或纹理闪烁 |
| 运动质量 | 运动流畅连续，没有抖动或卡顿（画面里没有东西在动时算通过） |
| 运动质量 | 在动的东西运动方式自然、速度合理（画面里没有东西在动时算通过） |
| 运动质量 | 运动幅度 high：主体明显按描述在动，视频不是几乎静止的 |
| 运动质量 | 运动幅度 medium：主体可见地按描述在动，视频不是几乎静止的 |
| 运动质量 | 运动幅度 low：描述中的小幅运动看得见，除此之外画面保持平静，没有多余的大幅运动 |
| 首帧背景保真 | 只 I2V：第一帧与输入图基本一致（主体、布局、颜色相同） |
| 镜头与风格 | 镜头运动由工具测量（VBench-I2V 的 CoTracker 镜头分类 + 全局运动拟合），不问 judge |

## T2V：20 题

| 维度 | 覆盖题数 |
|---|---|
| 画面质量 | 20 |
| 时序一致性 | 20 |
| 运动质量 | 20 |
| 物理合理性 | 20 |
| 结构保真 | 20 |
| 动作与事件 | 20 |
| 镜头与风格 | 20 |
| 内容完整 | 20 |
| 属性绑定 | 20 |
| 空间关系 | 20 |

### t01

**明亮的现代厨房里，一位系黄色围裙的女人把一个鸡蛋磕进玻璃碗（碗在红色平底锅左边），然后用叉子把蛋打散。镜头固定在台面高度不动。**

> In a bright modern kitchen, a woman in a yellow apron cracks an egg into a glass bowl that stands to the left of a red frying pan, then whisks the egg with a fork. The camera stays static at counter height.

镜头：固定不动 · 运动幅度：medium · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 磕开鸡蛋时，蛋液落进碗里，并以液体形态留在碗中 |
| 物理合理性 | 磕鸡蛋时，蛋壳是被磕开的，没有穿过碗或手 |
| 结构保真 | 看得见的手没有多指、少指或手指粘连，拿鸡蛋和叉子的姿势自然 |
| 结构保真 | 她的脸和手臂没有变形 |
| 结构保真 | 叉子形状保持不变 |
| 动作与事件 | 女人在玻璃碗上方磕开鸡蛋（事件，判断出现在第几帧） |
| 动作与事件 | 女人用叉子在碗里打蛋（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 内容完整 | 厨房里有一个女人 |
| 内容完整 | 台面上有玻璃碗和平底锅 |
| 属性绑定 | 围裙是黄色的 |
| 属性绑定 | 平底锅是红色的 |
| 属性绑定 | 碗是透明玻璃的 |
| 空间关系 | 从观众角度看，玻璃碗在平底锅左边 |

### t02

**黄昏时分，两个穿红色雨衣、蓝色雨靴的孩子在湿漉漉的石板路上从左往右跑，踩过水坑溅起水花，店铺暖色灯光倒映在水面上。镜头向右摇跟着他们。**

> Two children in red raincoats and blue rubber boots run from left to right along a wet cobblestone street at dusk, splashing through puddles, while warm shop lights reflect in the water. The camera pans right to follow them.

镜头：向右摇 · 运动幅度：high · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 靴子踩进水坑时溅起水花，然后落下 |
| 物理合理性 | 湿地面或水坑里有店铺灯光的倒影 |
| 结构保真 | 孩子身上看不到多出、缺少或粘连的手脚，跑动时腿没有交换 |
| 结构保真 | 孩子的脸没有变形 |
| 动作与事件 | 孩子们沿街奔跑（事件，判断出现在第几帧） |
| 动作与事件 | 孩子的靴子踩进水坑溅起水花（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向右摇（工具测量） |
| 内容完整 | 孩子的数量是 2（judge 报数量，由程序比较） |
| 内容完整 | 路面是石板路，并且有水坑 |
| 内容完整 | 场景是黄昏，店铺亮着灯 |
| 属性绑定 | 两个孩子都穿红色雨衣 |
| 属性绑定 | 雨靴是蓝色的 |
| 空间关系 | 孩子们在画面中从左往右移动 |

### t03

**金毛犬在公园草坪上方跃起，在空中接住一个绿色飞盘，落地后小跑回到画面右侧一位穿灰色连帽衫、站在橡树旁的男人身边。镜头固定不动。**

> A golden retriever leaps to catch a green frisbee in mid-air above a grassy park lawn, then lands and trots back toward a man in a gray hoodie who stands beside an oak tree on the right side of the frame. The camera is static.

镜头：固定不动 · 运动幅度：high · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 被接住前，飞盘沿平滑轨迹飞行 |
| 物理合理性 | 狗跃起后会落回地面 |
| 结构保真 | 狗在任何一帧都没有多出、缺少或粘连的腿、尾巴或头 |
| 结构保真 | 男人的身体和脸没有变形 |
| 动作与事件 | 狗跃到空中（事件，判断出现在第几帧） |
| 动作与事件 | 狗用嘴接住飞盘（事件，判断出现在第几帧） |
| 动作与事件 | 狗落地后朝男人小跑过去（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 内容完整 | 草地公园里有一只狗、一个飞盘、一个男人和一棵树 |
| 属性绑定 | 狗是金毛，毛色金黄 |
| 属性绑定 | 飞盘是绿色的 |
| 属性绑定 | 男人的连帽衫是灰色的 |
| 空间关系 | 男人和树在画面右侧 |
| 空间关系 | 男人站在树旁边 |

### t04

**夜晚，雨后湿透的城市路口，一辆黄色出租车在红灯前停下，一个戴白色头盔的骑车人从它前方由右向左骑过，霓虹灯倒映在湿沥青路面上。镜头缓缓上摇，露出高楼。**

> At night on a rain-soaked city intersection, a yellow taxi stops at a red traffic light while a cyclist in a white helmet rides past in front of it from right to left, and neon signs reflect on the wet asphalt. The camera slowly tilts up to reveal tall skyscrapers.

镜头：向上摇 · 运动幅度：medium · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 湿路面上有霓虹灯的倒影 |
| 物理合理性 | 出租车停下后保持不动，没有滑动 |
| 结构保真 | 自行车车轮是圆的、车架完整，没有零件凭空出现、消失或粘连 |
| 结构保真 | 骑车人的身体和四肢自然 |
| 结构保真 | 出租车保持刚性车身形状 |
| 动作与事件 | 出租车停下（事件，判断出现在第几帧） |
| 动作与事件 | 骑车人从出租车前方骑过（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向上摇（工具测量） |
| 内容完整 | 有出租车、红绿灯、骑车人和高楼 |
| 属性绑定 | 出租车是黄色的 |
| 属性绑定 | 红绿灯亮红灯 |
| 属性绑定 | 骑车人戴白色头盔 |
| 空间关系 | 骑车人从出租车前方经过（在出租车和镜头之间） |
| 空间关系 | 骑车人在画面中从右往左移动 |

### t05

**海浪拍打崎岖海岸上的黑色火山岩，激起白色浪花，右侧悬崖上立着一座红白条纹的灯塔。镜头缓缓拉远。**

> Ocean waves crash against black volcanic rocks on a rugged coastline, throwing white spray into the air, while a lighthouse with red and white stripes stands on the cliff on the right. The camera slowly zooms out.

镜头：拉远 · 运动幅度：high · 难度：easy

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 浪打到岩石时浪花上扬，然后落下 |
| 物理合理性 | 水像液体一样绕着岩石流动、从岩石上流下 |
| 结构保真 | 灯塔形状笔直稳定 |
| 结构保真 | 岩石是固体，形状不变 |
| 动作与事件 | 海浪拍上岩石（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头拉远（工具测量） |
| 内容完整 | 有海浪、岩石、悬崖和灯塔 |
| 属性绑定 | 岩石是黑色的 |
| 属性绑定 | 灯塔是红白条纹 |
| 属性绑定 | 浪花是白色的 |
| 空间关系 | 灯塔在画面右侧的悬崖上 |

### t06

**水彩画风格动画：一只小红狐从右往左穿过下雪的白桦林，在雪地上留下脚印，然后停下抬头看着它上方树枝上的一只黑乌鸦。镜头向左摇。**

> A watercolor painting style animation of a small red fox walking from right to left through a snowy birch forest, leaving footprints in the snow, then stopping to look up at a black crow perched on a branch above it. The camera pans left.

镜头：向左摇 · 运动幅度：medium · 风格：watercolor painting · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 狐狸踩过的地方出现脚印，并且之后还在 |
| 结构保真 | 狐狸在任何一帧都没有多出、缺少或粘连的腿、尾巴或头 |
| 结构保真 | 乌鸦没有多出、缺少或粘连的翅膀，喙和身体正常 |
| 动作与事件 | 狐狸在雪地里走（事件，判断出现在第几帧） |
| 动作与事件 | 狐狸停下抬头看乌鸦（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 整段视频都是水彩画风格 |
| 镜头与风格 | 镜头向左摇（工具测量） |
| 内容完整 | 有一只狐狸、一只乌鸦和下雪的白桦林 |
| 属性绑定 | 狐狸是红橙色的 |
| 属性绑定 | 乌鸦是黑色的 |
| 属性绑定 | 白桦树干是白色的 |
| 空间关系 | 乌鸦在狐狸上方的树枝上 |
| 空间关系 | 狐狸在画面中从右往左走 |

### t07

**室内体育馆里，一个穿绿色球衣的高个球员运球两次，然后起跳投篮，球划出弧线落进篮筐；另一个穿白色球衣的球员站在画面左侧。镜头固定不动。**

> In an indoor gym, a tall player in a green jersey dribbles a basketball twice, then jumps and shoots, and the ball arcs through the air and drops through the hoop, while a second player in a white jersey stands on the left side of the frame. The camera is static.

镜头：固定不动 · 运动幅度：high · 难度：hard

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 运球时球从地板弹回手中 |
| 物理合理性 | 球投出后沿弧线运动，然后向下落 |
| 物理合理性 | 始终只有一个球 |
| 结构保真 | 看得见的球员的手没有多指、少指或手指粘连，持球自然 |
| 结构保真 | 两名球员身上都看不到多出、缺少或粘连的手脚 |
| 动作与事件 | 绿衣球员运球（事件，判断出现在第几帧） |
| 动作与事件 | 他起跳投篮（事件，判断出现在第几帧） |
| 动作与事件 | 球落进篮筐（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 内容完整 | 球员的数量是 2（judge 报数量，由程序比较） |
| 内容完整 | 体育馆里有一个篮球和一个篮筐 |
| 属性绑定 | 投篮的球员穿绿色球衣 |
| 属性绑定 | 另一名球员穿白色球衣 |
| 空间关系 | 白衣球员在画面左侧 |

### t08

**特写：一只手从银色水壶里把热咖啡倒进木桌上的白色陶瓷杯，杯口冒着热气，杯子右边的盘子里放着一个牛角面包。镜头缓缓推近。**

> Close-up of a hand pouring hot coffee from a silver kettle into a white ceramic mug on a wooden table, with steam rising from the mug and a croissant on a plate to the right of the mug. The camera slowly zooms in.

镜头：推近 · 运动幅度：low · 难度：easy

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 倒咖啡时，咖啡连续地落进杯里，没有落到杯外 |
| 物理合理性 | 杯中咖啡液面上升或保持，不会凭空消失 |
| 物理合理性 | 热气从杯口向上升 |
| 结构保真 | 手没有多指、少指或手指粘连，握壶自然 |
| 结构保真 | 杯子和水壶（包括把手）保持刚性形状 |
| 动作与事件 | 咖啡从壶里倒进杯中（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头推近（工具测量） |
| 内容完整 | 有一只手、一个水壶、一个杯子、一盘牛角面包和一张木桌 |
| 属性绑定 | 水壶是银色的 |
| 属性绑定 | 杯子是白色的 |
| 属性绑定 | 桌子是木头的 |
| 空间关系 | 牛角面包的盘子在杯子右边 |

### t09

**黏土动画风格：三只小企鹅一只接一只肚皮朝下滑下冰坡，扑进蓝色的水里，各自溅起水花；巨大的橙色太阳正在冰山后落下。镜头向下摇跟着它们。**

> Claymation style: three small penguins slide one after another on their bellies down an icy slope into blue water, each making a splash, while a large orange sun sets behind an iceberg. The camera tilts down to follow them.

镜头：向下摇 · 运动幅度：medium · 风格：claymation · 难度：hard

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 企鹅滑动时是往下坡滑，不是往上 |
| 物理合理性 | 企鹅入水时溅起水花 |
| 结构保真 | 企鹅在任何一帧都没有多出、缺少或粘连的鳍状肢、喙或头 |
| 动作与事件 | 企鹅是一只接一只滑下，不是同时 |
| 动作与事件 | 企鹅滑下冰坡（事件，判断出现在第几帧） |
| 动作与事件 | 企鹅进入水中（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 整段视频都是黏土定格动画风格 |
| 镜头与风格 | 镜头向下摇（工具测量） |
| 内容完整 | 企鹅的数量是 3（judge 报数量，由程序比较） |
| 内容完整 | 有冰坡、水、冰山和太阳 |
| 属性绑定 | 水是蓝色的 |
| 属性绑定 | 太阳是橙色的 |
| 空间关系 | 太阳在冰山后面（被冰山挡住一部分） |

### t10

**一位穿白色芭蕾舞裙的舞者在昏暗剧场舞台的一束聚光灯下缓慢旋转，然后向后伸出一条腿做阿拉贝斯克舞姿；一架黑色三角钢琴摆在舞台左边。镜头向左摇。**

> A ballet dancer in a white tutu performs a slow pirouette on a dark theater stage under a single spotlight, then extends one leg back into an arabesque, while a black grand piano stands at the left edge of the stage. The camera pans left.

镜头：向左摇 · 运动幅度：medium · 难度：hard

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 舞者旋转时，舞裙和头发向外甩 |
| 物理合理性 | 舞者的受光和影子与上方单一聚光灯一致 |
| 结构保真 | 旋转中和旋转后，舞者都没有多出、缺少或粘连的手脚，关节弯曲自然 |
| 结构保真 | 舞者的脚和手没有畸形 |
| 结构保真 | 舞者的脸没有变形 |
| 动作与事件 | 舞者原地旋转（事件，判断出现在第几帧） |
| 动作与事件 | 舞者向后伸腿做阿拉贝斯克（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向左摇（工具测量） |
| 内容完整 | 有一位舞者、一个打着聚光灯的舞台和一架三角钢琴 |
| 属性绑定 | 舞裙是白色的 |
| 属性绑定 | 钢琴是黑色的 |
| 空间关系 | 钢琴在舞台左边 |
| 空间关系 | 舞者站在聚光灯光圈里 |

### t11

**一群白色海鸥飞过停满彩色渔船的繁忙港口；其中一只俯冲下来落在前景的木桩上，其余继续飞向外海。镜头向下摇。**

> A flock of white seagulls flies over a busy harbor with colorful fishing boats; one seagull swoops down and lands on a wooden post in the foreground while the others keep flying toward the open sea. The camera tilts down.

镜头：向下摇 · 运动幅度：high · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 海鸥飞行时扇动翅膀 |
| 物理合理性 | 海鸥落下时减速并站在木桩上，没有穿过木桩 |
| 结构保真 | 海鸥没有多出、缺少或粘连的翅膀或头 |
| 结构保真 | 渔船保持刚性形状 |
| 动作与事件 | 鸥群飞过港口（事件，判断出现在第几帧） |
| 动作与事件 | 一只海鸥落在木桩上（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向下摇（工具测量） |
| 内容完整 | 有一群海鸥、一个港口、渔船和一根木桩 |
| 属性绑定 | 海鸥是白色的 |
| 属性绑定 | 渔船是彩色的 |
| 属性绑定 | 桩子是木头的 |
| 空间关系 | 木桩在前景，比渔船离镜头近 |
| 空间关系 | 其余海鸥离开落下的那只，飞向海面 |

### t12

**日式动画风格：一个短蓝发、围红围巾的女孩骑自行车沿着两旁种满樱花树的山坡路往下骑，粉色花瓣被风从右往左吹过画面。镜头固定不动，看着她骑过。**

> Anime style: a girl with short blue hair and a red scarf rides a bicycle down a hillside road lined with cherry blossom trees, as pink petals blow across the scene from right to left. The camera is static as she passes by.

镜头：固定不动 · 运动幅度：medium · 风格：Japanese anime · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 她骑行时车轮在转 |
| 物理合理性 | 花瓣随风飘落，不会往上飞 |
| 物理合理性 | 围巾在风中向后飘 |
| 结构保真 | 自行车始终是两个轮子、车架完整，没有零件凭空出现、消失或粘连 |
| 结构保真 | 女孩的手脚连接正常，双手握着车把 |
| 动作与事件 | 女孩骑车沿路下坡（事件，判断出现在第几帧） |
| 镜头与风格 | 整段视频都是日式动画风格 |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 内容完整 | 有一个骑车的女孩和一条两旁是樱花树的路 |
| 属性绑定 | 女孩是蓝色短发 |
| 属性绑定 | 围巾是红色的 |
| 属性绑定 | 花瓣和樱花是粉色的 |
| 空间关系 | 樱花树在路两旁 |
| 空间关系 | 花瓣在画面中从右往左飘 |

### t13

**阳光充足的办公室里，站在左边、穿藏青色西装的男人把一个蓝色文件夹递给坐在右边办公桌前的女人；她打开文件夹并点头。办公桌上的银色笔记本电脑旁有一盆绿植。镜头缓缓向右摇。**

> In a sunlit office, a man in a navy suit standing on the left hands a blue folder to a woman sitting at a desk on the right; she opens the folder and nods. A potted plant stands on the desk next to a silver laptop. The camera slowly pans right.

镜头：向右摇 · 运动幅度：low · 难度：easy

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 递文件夹时，它从一只手传到另一只手，没有穿过手或消失 |
| 物理合理性 | 女人一直坐在椅子上，没有悬空或陷进椅子 |
| 结构保真 | 看得见的手没有多指、少指或手指粘连，拿文件夹的姿势自然 |
| 结构保真 | 两人的脸没有变形 |
| 动作与事件 | 男人把文件夹递给女人（事件，判断出现在第几帧） |
| 动作与事件 | 女人打开文件夹（事件，判断出现在第几帧） |
| 动作与事件 | 女人点头（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向右摇（工具测量） |
| 内容完整 | 有一个男人、一个女人、一张办公桌、一个文件夹、一台笔记本电脑和一盆绿植 |
| 属性绑定 | 男人的西装是藏青色 |
| 属性绑定 | 文件夹是蓝色的 |
| 属性绑定 | 笔记本电脑是银色的 |
| 空间关系 | 男人在左边，女人在右边 |
| 空间关系 | 绿植在桌上、笔记本电脑旁边 |

### t14

**日出时分，一匹黑马沿着沙滩的海水边缘从右往左飞奔，踢起湿沙和水珠，背景里有海鸥在飞。镜头向左摇跟着马。**

> A black horse gallops from right to left along the edge of the sea on a sandy beach at sunrise, kicking up wet sand and water droplets, while seagulls fly in the background. The camera pans left to follow the horse.

镜头：向左摇 · 运动幅度：high · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 马蹄踢起的沙和水珠会落回地面 |
| 物理合理性 | 马奔跑时马蹄按节奏着地，不是滑行 |
| 结构保真 | 马奔跑时没有多出、缺少或粘连的腿 |
| 结构保真 | 马的头、鬃毛和尾巴正常 |
| 动作与事件 | 马沿着海边奔跑（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向左摇（工具测量） |
| 内容完整 | 有一匹马、沙滩、大海和海鸥 |
| 属性绑定 | 马是黑色的 |
| 属性绑定 | 天空是日出的颜色 |
| 空间关系 | 马在画面中从右往左跑 |
| 空间关系 | 海鸥在背景里、马的后方 |
| 空间关系 | 马沿着水边跑 |

### t15

**深色木桌上，一支高高的白蜡烛在一摞三本旧皮面书的左边燃烧；一阵微风吹得火苗摇晃并向右倾斜，一缕细烟升起。镜头固定不动。**

> On a dark wooden table, a tall white candle burns to the left of a stack of three old leather books; a soft breeze makes the flame sway and lean to the right, and a thin line of smoke rises. The camera is static.

镜头：固定不动 · 运动幅度：low · 难度：easy

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 火苗始终连着烛芯，倾斜时大体仍向上 |
| 物理合理性 | 烟在上升过程中散开变淡 |
| 物理合理性 | 蜡烛和书保持不动 |
| 结构保真 | 蜡烛保持笔直，形状不变 |
| 结构保真 | 书保持长方体刚性形状 |
| 动作与事件 | 火苗摇晃并向右倾斜（事件，判断出现在第几帧） |
| 动作与事件 | 一缕细烟升起（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 内容完整 | 有一支蜡烛、一摞书和一张木桌 |
| 内容完整 | 那摞书的本数是 3（judge 报数量，由程序比较） |
| 属性绑定 | 蜡烛是白色的 |
| 属性绑定 | 书是皮面的 |
| 属性绑定 | 桌子是深色木头 |
| 空间关系 | 蜡烛在书的左边 |

### t16

**油画风格：一艘小木船上两个人在划桨，船在日落时平静的山间湖面上滑行，船后留下扩散的涟漪，雪山倒映在水中。镜头缓缓拉远。**

> Oil painting style: a small wooden rowboat with two people rowing glides across a calm mountain lake at sunset, leaving spreading ripples behind it, while snow-capped peaks are reflected in the water. The camera slowly zooms out.

镜头：拉远 · 运动幅度：medium · 风格：oil painting · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 桨划水时，船随之前进 |
| 物理合理性 | 水中倒影与上方的山一致 |
| 结构保真 | 两个划船的人都没有多出、缺少或粘连的手臂，握桨自然 |
| 结构保真 | 船和桨保持刚性形状 |
| 动作与事件 | 两个人划桨（事件，判断出现在第几帧） |
| 镜头与风格 | 整段视频都是油画风格 |
| 镜头与风格 | 镜头拉远（工具测量） |
| 内容完整 | 湖上有一艘船，周围是群山 |
| 内容完整 | 船上的人数是 2（judge 报数量，由程序比较） |
| 属性绑定 | 船是木头的 |
| 属性绑定 | 山顶覆盖积雪 |
| 属性绑定 | 光线是日落的颜色 |
| 空间关系 | 涟漪在船的后方扩散 |
| 空间关系 | 群山在湖对面的背景里 |

### t17

**3D 卡通动画风格：一个长着圆圆蓝眼睛的白色小机器人，用绿色洒水壶给窗台上的一盆向日葵浇水，向日葵慢慢把花盘转向阳光。镜头缓缓推近。**

> 3D cartoon animation style: a small white robot with round blue eyes waters a potted sunflower on a windowsill using a green watering can, and the sunflower slowly turns its head toward the sunlight. The camera slowly zooms in.

镜头：推近 · 运动幅度：low · 风格：3D cartoon animation · 难度：easy

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 浇水时，水从壶嘴向下流进花盆，不会往上流或悬在空中 |
| 结构保真 | 机器人的身体形状和肢体数量不变 |
| 结构保真 | 向日葵始终是一根茎一个花盘 |
| 结构保真 | 洒水壶保持完整 |
| 动作与事件 | 机器人给向日葵浇水（事件，判断出现在第几帧） |
| 动作与事件 | 向日葵转向阳光（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 整段视频都是3D 卡通动画风格 |
| 镜头与风格 | 镜头推近（工具测量） |
| 内容完整 | 有一个机器人、一盆向日葵、一个洒水壶和窗台 |
| 属性绑定 | 机器人是白色的 |
| 属性绑定 | 机器人的眼睛是圆的、蓝色的 |
| 属性绑定 | 洒水壶是绿色的 |
| 空间关系 | 向日葵花盆在窗台上 |
| 空间关系 | 向日葵转向光线来的窗户方向 |

### t18

**繁忙的火车站站台上，一列银色高铁从左侧驶入并停下，右侧的乘客拖着行李箱在黄色安全线后等候。镜头缓缓上摇，看向玻璃顶棚。**

> At a busy train station platform, a silver high-speed train pulls in on the left and comes to a stop, while passengers with suitcases wait behind a yellow safety line on the right. The camera slowly tilts up toward the glass roof.

镜头：向上摇 · 运动幅度：medium · 难度：medium

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 列车进站时平稳减速再停下，没有瞬移 |
| 物理合理性 | 乘客和行李箱没有互相穿过 |
| 结构保真 | 人群中的乘客身体和脸都正常 |
| 结构保真 | 列车保持笔直的刚性车身 |
| 动作与事件 | 列车驶入车站（事件，判断出现在第几帧） |
| 动作与事件 | 列车停下（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向上摇（工具测量） |
| 内容完整 | 有列车、站台、几位拖行李箱的乘客和玻璃顶棚 |
| 属性绑定 | 列车是银色的 |
| 属性绑定 | 安全线是黄色的 |
| 空间关系 | 列车在左边，乘客在右边 |
| 空间关系 | 乘客站在安全线后面，远离列车 |

### t19

**微距镜头：一块冰块掉进一高杯橙汁里，溅起水滴，短暂下沉后又浮回液面；杯沿上卡着一片柠檬。镜头缓缓推近。**

> Macro shot of an ice cube dropping into a tall glass of orange juice, splashing droplets, sinking briefly and then floating back up to the surface, while a slice of lemon rests on the rim of the glass. The camera slowly zooms in.

镜头：推近 · 运动幅度：medium · 难度：hard

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 冰块入水时溅起水滴，水滴落回 |
| 物理合理性 | 果汁留在杯中，量没有凭空变化 |
| 结构保真 | 杯子保持完整刚性的形状 |
| 结构保真 | 冰块保持固体方块形状 |
| 动作与事件 | 冰块掉进橙汁（事件，判断出现在第几帧） |
| 动作与事件 | 冰块浮回液面（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头推近（工具测量） |
| 内容完整 | 有一块冰、一个高杯、果汁和一片柠檬 |
| 属性绑定 | 果汁是橙色的 |
| 属性绑定 | 冰块是透明的 |
| 属性绑定 | 柠檬片是黄色的 |
| 空间关系 | 柠檬片卡在杯沿上 |
| 空间关系 | 冰块最后在杯子里、浮在液面 |

### t20

**一个穿黑色 T 恤的滑板少年在滑板公园里从右往左滑下水泥坡道，做豚跳越过一个橙色小路锥，然后稳稳落地；他身后的墙上满是涂鸦。镜头向左摇跟拍。**

> A skateboarder in a black T-shirt rolls from right to left down a concrete ramp at a skate park, ollies over a small orange traffic cone, and lands cleanly, while graffiti covers the wall behind him. The camera pans left to follow.

镜头：向左摇 · 运动幅度：high · 难度：hard

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 豚跳时滑板离地，然后落下 |
| 物理合理性 | 滑板一直在他脚下，没有飘走或和脚融在一起 |
| 物理合理性 | 路锥没被碰到就不会移动 |
| 结构保真 | 滑手没有多出、缺少或粘连的手脚，关节弯曲自然 |
| 结构保真 | 滑板始终是一块完整的板，没有轮子或零件凭空出现、消失或粘连 |
| 动作与事件 | 滑手滑下坡道（事件，判断出现在第几帧） |
| 动作与事件 | 他豚跳越过路锥（事件，判断出现在第几帧） |
| 动作与事件 | 他落回滑板上（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向左摇（工具测量） |
| 内容完整 | 有一个滑手、一块滑板、一个坡道、一个路锥和一面墙 |
| 属性绑定 | T 恤是黑色的 |
| 属性绑定 | 路锥是橙色的 |
| 属性绑定 | 墙上满是涂鸦 |
| 空间关系 | 他在画面中从右往左移动 |
| 空间关系 | 涂鸦墙在他身后 |

## I2V：20 题

| 维度 | 覆盖题数 |
|---|---|
| 画面质量 | 20 |
| 时序一致性 | 20 |
| 运动质量 | 20 |
| 物理合理性 | 20 |
| 结构保真 | 19 |
| 动作与事件 | 19 |
| 镜头与风格 | 20 |
| 首帧主体保真 | 20 |
| 首帧背景保真 | 20 |
| 文本要求的变化 | 20 |

### i01

**戴紫色头盔的小孩用双脚蹬地，骑着浅蓝色平衡车沿小路慢慢向右滑行，低头看了看前轮，身后的树篱飘下几片叶子。镜头向右摇跟着她。**

> The toddler in the purple helmet pushes off with both feet and rolls the light blue balance bike slowly to the right along the path, glancing down at the front wheel, while a few leaves fall from the hedge behind her. The camera pans right to follow her.

镜头：向右摇 · 运动幅度：medium · 输入图：`a little girl wearing a purple helmet riding a blue bike.jpg`（single-human）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 平衡车滑行时车轮在转 |
| 物理合理性 | 叶子落下时向下飘 |
| 结构保真 | 小孩没有多出、缺少或粘连的手脚，蹬地时脚着地 |
| 结构保真 | 平衡车车轮保持圆形，没有车轮凭空出现、消失或粘连 |
| 动作与事件 | 小孩用脚蹬地（事件，判断出现在第几帧） |
| 动作与事件 | 平衡车向右滑行（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向右摇（工具测量） |
| 首帧主体保真 | 小孩的脸、紫色头盔和灰色针织衣服与输入图一致 |
| 首帧主体保真 | 平衡车保持浅蓝色车架和白色车座 |
| 首帧背景保真 | 绿色树篱和路面与输入图一致 |
| 文本要求的变化 | 树篱上飘下几片叶子 |

### i02

**球员向前挥拍，正手击中网球，球越过球网向右飞去；随后他退回准备姿势。镜头向右摇跟着球。**

> The player swings the racket forward, hits the tennis ball with a clean forehand, and the ball flies away to the right over the net; he then steps back into a ready stance. The camera pans right to follow the ball.

镜头：向右摇 · 运动幅度：high · 输入图：`a man swinging a tennis racquet at a tennis ball.jpg`（single-human）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 网球只有在被球拍击中时才改变方向 |
| 物理合理性 | 始终只有一个网球 |
| 结构保真 | 球员的手臂、腿和握拍的手自然 |
| 结构保真 | 球拍形状不变，一直在他手里 |
| 动作与事件 | 球拍击中网球（事件，判断出现在第几帧） |
| 动作与事件 | 球员回到准备姿势（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头向右摇（工具测量） |
| 首帧主体保真 | 球员的脸、带印字的黄色上衣、黑色短裤和球鞋与输入图一致 |
| 首帧背景保真 | 绿色幕布、球网和场地颜色与输入图一致 |
| 文本要求的变化 | 网球向右飞走，飞出画面或飞向远处 |

### i03

**穿黄色雨衣的男孩双脚落进水坑，泥水向四周溅开，然后又跳起来；他身后一只灰猫从左往右跑过小巷。镜头固定不动。**

> The boy in the yellow raincoat lands with both boots in the puddle, sending muddy water splashing outward, then jumps again, while a gray cat runs across the alley behind him from left to right. The camera is static.

镜头：固定不动 · 运动幅度：high · 输入图：`a little boy jumping in the air over a puddle of water.jpg`（single-human）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 雨靴踩进水坑时水向外溅开，然后落下 |
| 物理合理性 | 男孩跳起后会落回地面 |
| 结构保真 | 男孩没有多出、缺少或粘连的手脚 |
| 结构保真 | 猫没有多出、缺少或粘连的腿，身体正常 |
| 动作与事件 | 男孩落进水坑（事件，判断出现在第几帧） |
| 动作与事件 | 男孩再次跳起（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 首帧主体保真 | 男孩的脸、黄色雨衣、短裤和绿色雨靴与输入图一致 |
| 首帧背景保真 | 小巷、垃圾箱和砖墙与输入图一致 |
| 文本要求的变化 | 出现一只灰猫，从男孩身后跑过小巷 |
| 文本要求的变化 | 猫从左往右跑 |

### i04

**两个人撑着青绿色的伞沿着砖墙继续向右走，这时开始下小雨，雨丝落下，路面慢慢变湿变深。镜头向右摇跟着他们。**

> The two people keep walking to the right under the teal umbrella along the brick wall as light rain begins to fall, with raindrops streaking down and the pavement slowly darkening. The camera pans right to follow them.

镜头：向右摇 · 运动幅度：medium · 输入图：`a man and a woman walking under an umbrella next to a brick wall.jpg`（multiple-human）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 下雨时雨滴向下落 |
| 物理合理性 | 走路时伞一直在两人头顶 |
| 结构保真 | 两人走路时双腿自然交替，没有粘连 |
| 结构保真 | 伞保持形状，伞柄完整 |
| 动作与事件 | 两人向右走（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向右摇（工具测量） |
| 首帧主体保真 | 两人的衣着、背包和青绿色雨伞与输入图一致 |
| 首帧背景保真 | 砖墙和墙边的白色小花与输入图一致 |
| 文本要求的变化 | 能看到雨滴落下 |
| 文本要求的变化 | 路面随时间变湿变深 |

### i05

**奶奶握着女孩的手一起织毛线；女孩拉了一下粉色毛线，两人都笑了，一团粉色毛线球从沙发上滚到地上。镜头缓缓推近到她们的手。**

> The grandmother guides the girl's hands as they knit together; the girl pulls the pink yarn, both of them laugh, and a ball of pink yarn rolls off the sofa onto the floor. The camera slowly zooms in on their hands.

镜头：推近 · 运动幅度：low · 输入图：`an older woman and a young girl are knitting together.jpg`（multiple-human）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 毛线被拉动时会伸展移动 |
| 物理合理性 | 毛线球离开沙发时向下掉并滚动，没有飘浮 |
| 结构保真 | 两人的手没有多指、少指或手指粘连，拿针和毛线的姿势自然 |
| 结构保真 | 毛衣针保持笔直完整 |
| 动作与事件 | 女孩拉粉色毛线（事件，判断出现在第几帧） |
| 动作与事件 | 两人都笑了（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头推近（工具测量） |
| 首帧主体保真 | 女孩和奶奶的脸、发型和衣着与输入图一致 |
| 首帧背景保真 | 藤编沙发、靠垫和身后的房间与输入图一致 |
| 文本要求的变化 | 一团粉色毛线球从沙发滚到地上 |

### i06

**狗松口把足球放下，足球在草地上弹了两下，朝镜头方向滚来，然后狗追了上去。镜头固定不动。**

> The dog drops the soccer ball, which bounces twice on the grass and rolls toward the camera, and then the dog chases after it. The camera is static.

镜头：固定不动 · 运动幅度：high · 输入图：`a dog carrying a soccer ball in its mouth.jpg`（animal）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 球弹跳时一次比一次低 |
| 物理合理性 | 球滚动时沿地面滚，没有滑行或飘浮 |
| 结构保真 | 狗在任何一帧都没有多出、缺少或粘连的腿、尾巴或头 |
| 结构保真 | 球始终是圆的 |
| 动作与事件 | 球在草地上弹起（事件，判断出现在第几帧） |
| 动作与事件 | 狗去追球（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 首帧主体保真 | 狗的白色和虎斑毛色花纹、面部与输入图一致 |
| 首帧主体保真 | 足球保持蓝绿色花纹 |
| 首帧背景保真 | 草地和后面的树与输入图一致 |
| 文本要求的变化 | 球离开狗嘴 |

### i07

**小熊猫嚼着竹叶，然后把头转向左边，直视镜头；被松开的竹枝来回摇晃。镜头缓缓拉远，露出它周围更多的绿色树林。**

> The red panda chews the bamboo leaves, then turns its head to the left and looks straight into the camera, while the released bamboo stalk sways back and forth. The camera slowly zooms out, revealing more of the green forest around it.

镜头：拉远 · 运动幅度：medium · 输入图：`a red panda eating bamboo in a zoo.jpg`（animal）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 咀嚼时竹叶的运动和断裂合理 |
| 结构保真 | 小熊猫脸上没有多出、缺少或粘连的耳朵或眼睛，嘴部动作自然 |
| 动作与事件 | 小熊猫嚼竹叶（事件，判断出现在第几帧） |
| 动作与事件 | 它转头看向镜头（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头拉远（工具测量） |
| 首帧主体保真 | 小熊猫的面部花纹、毛色和耳朵与输入图一致 |
| 首帧背景保真 | 模糊的绿色背景颜色保持一致，新露出的区域与之协调 |
| 文本要求的变化 | 小熊猫松口后竹枝来回摇晃 |

### i08

**海鸥扇动翅膀俯冲下来，从人摊开的手上叼走面包，然后向左飞过湖面。镜头固定不动。**

> The seagull flaps its wings, swoops down, and snatches the bread from the person's open hand, then flies off to the left over the lake. The camera is static.

镜头：固定不动 · 运动幅度：high · 输入图：`a seagull is flying towards a person's hand.jpg`（animal）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 海鸥飞行时在扇动翅膀 |
| 物理合理性 | 面包被叼走时跟着鸟嘴移动，不会自己动 |
| 结构保真 | 海鸥在任何一帧都没有多出、缺少或粘连的翅膀或头 |
| 结构保真 | 手没有多指、少指或手指粘连 |
| 动作与事件 | 海鸥俯冲到手边（事件，判断出现在第几帧） |
| 动作与事件 | 它向左飞走（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 首帧主体保真 | 海鸥保持白色身体、深色头部和红色腿，与输入图一致 |
| 首帧主体保真 | 手和橙色袖子与输入图一致 |
| 首帧背景保真 | 湖面、对岸树林和水上其他鸟与输入图一致 |
| 文本要求的变化 | 最后手里的面包没有了 |

### i09

**一位穿红色大衣的女人从画面底部走上石阶，沿小巷背对镜头走远，常春藤的叶子在微风中沙沙晃动。镜头缓缓上摇，看向多云的天空。**

> A woman in a red coat walks up the stone steps from the bottom of the frame into the alley, away from the camera, while the ivy leaves rustle in the breeze. The camera slowly tilts up toward the cloudy sky.

镜头：向上摇 · 运动幅度：low · 输入图：`an alley way in an old european city.jpg`（architecture）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 女人上台阶时脚踩着台阶走，不是滑行 |
| 物理合理性 | 常春藤叶子随微风轻轻晃动 |
| 结构保真 | 女人走路时身体和腿自然 |
| 结构保真 | 房子的墙和窗户保持笔直 |
| 动作与事件 | 女人沿小巷背对镜头走远（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向上摇（工具测量） |
| 首帧主体保真 | 石头房子、盆栽和常春藤与输入图一致 |
| 首帧背景保真 | 天空和小巷尽头与输入图一致 |
| 文本要求的变化 | 出现一位穿红色大衣的女人并走进小巷 |
| 文本要求的变化 | 她的大衣是红色的 |

### i10

**一艘白色小渡轮从右往左驶过湖面，身后留下 V 形尾迹，村里一根烟囱飘出烟。镜头缓缓向左摇。**

> A small white ferry glides across the lake from right to left, leaving a V-shaped wake behind it, while smoke drifts from a chimney in the village. The camera slowly pans left.

镜头：向左摇 · 运动幅度：low · 输入图：`the town of hallstatt is surrounded by mountains and water.jpg`（architecture）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 渡轮行驶时后面拖着 V 形尾迹 |
| 物理合理性 | 水中倒影与房子和船一致 |
| 结构保真 | 渡轮保持刚性船体形状 |
| 结构保真 | 房子没有扭曲或融化 |
| 镜头与风格 | 镜头向左摇（工具测量） |
| 首帧主体保真 | 村里的房子和教堂尖塔保持输入图中的形状和颜色 |
| 首帧背景保真 | 群山和湖面与输入图一致 |
| 文本要求的变化 | 湖上出现一艘白色渡轮 |
| 文本要求的变化 | 有烟囱飘出烟 |
| 文本要求的变化 | 渡轮从右往左行驶 |

### i11

**独木舟上的两个人稳稳地朝画面右边划去，桨叶一下下入水出水，在镜面般的湖上荡开涟漪；岸边的水面上一只白鹭飞起。镜头缓缓推近。**

> The two people in the canoe paddle steadily toward the right of the frame, their paddles dipping in and out of the water and sending ripples across the mirror-like lake, while a white heron takes off from the water near the shore. The camera slowly zooms in.

镜头：推近 · 运动幅度：medium · 输入图：`two people in a canoe on a lake with mountains in the background.jpg`（scenery）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 划桨时独木舟和桨周围荡开涟漪 |
| 物理合理性 | 湖中倒影与山和船一致 |
| 结构保真 | 两个划桨的人都没有多出、缺少或粘连的手臂 |
| 结构保真 | 白鹭没有多出、缺少或粘连的翅膀，脖子和头正常 |
| 动作与事件 | 两人划独木舟（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头推近（工具测量） |
| 首帧主体保真 | 独木舟和两人的形状、颜色与输入图一致 |
| 首帧背景保真 | 喀斯特山峰、绿树和小屋与输入图一致 |
| 文本要求的变化 | 出现一只白鹭从水面飞起 |
| 文本要求的变化 | 独木舟向右移动 |

### i12

**热气球缓缓上升，向右飘过山谷，离镜头最近的那只热气球的燃烧器喷出明亮的橙色火焰。镜头缓缓下摇，看向谷底。**

> The hot air balloons rise slowly and drift to the right over the valley, and the burner of the nearest balloon flares with a bright orange flame. The camera slowly tilts down toward the valley floor.

镜头：向下摇 · 运动幅度：low · 输入图：`a group of hot air balloons flying over a valley.jpg`（scenery）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 热气球像漂浮物一样缓慢平稳地移动 |
| 物理合理性 | 燃烧器喷火时火焰向上喷进气球 |
| 结构保真 | 每个看得见的热气球都保持圆形球囊，下面挂着吊篮 |
| 动作与事件 | 热气球缓缓上升（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向下摇（工具测量） |
| 首帧主体保真 | 热气球保持输入图中的条纹图案和颜色 |
| 首帧背景保真 | 山谷、岩石地貌和道路与输入图一致 |
| 文本要求的变化 | 热气球燃烧器喷出橙色火焰 |
| 文本要求的变化 | 热气球向右飘 |

### i13

**热水不断从铜壶倒进白色茶杯，茶叶翻转，杯里慢慢变成琥珀色的茶，然后停止倒水；茶杯冒着热气。镜头固定不动。**

> Hot water keeps pouring from the copper kettle into the white teacup, the tea leaves swirl, and the cup fills with amber tea until the pouring stops, while steam rises from the cup. The camera is static.

镜头：固定不动 · 运动幅度：low · 输入图：`A person is pouring water into a teacup.jpg`（food）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 倒水时水流连续落进杯中 |
| 物理合理性 | 倒的时候杯中液面上升，没有不变或消失 |
| 结构保真 | 壶嘴、茶杯和茶海保持刚性形状 |
| 动作与事件 | 水倒进茶杯（事件，判断出现在第几帧） |
| 动作与事件 | 茶叶翻转（事件，判断出现在第几帧） |
| 动作与事件 | 停止倒水（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 首帧主体保真 | 白色茶海上的书法汉字与输入图一致 |
| 首帧主体保真 | 水壶和茶杯保持形状和颜色 |
| 首帧背景保真 | 深色木桌和背景与输入图一致 |
| 文本要求的变化 | 杯中的茶变成琥珀色 |
| 文本要求的变化 | 茶杯冒出热气 |

### i14

**筷子把面条从碗里夹得更高，汤汁从面条上滴回碗里，然后面条又被放回汤里。镜头缓缓推近。**

> The chopsticks lift the noodles higher out of the bowl, broth drips from the noodles back into the bowl, and then the noodles are lowered back into the soup. The camera slowly zooms in.

镜头：推近 · 运动幅度：low · 输入图：`Chopsticks are picking up noodles from the bowl.jpg`（food）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 面条受重力向下垂 |
| 物理合理性 | 汤汁滴落时向下，不会往上 |
| 结构保真 | 筷子始终是两根直的，没有凭空多出、消失、弯曲或粘连 |
| 结构保真 | 碗保持刚性的圆形 |
| 动作与事件 | 筷子把面条夹高（事件，判断出现在第几帧） |
| 动作与事件 | 面条被放回汤里（事件，判断出现在第几帧） |
| 动作与事件 | 事件按描述的先后顺序发生（由事件帧号推出） |
| 镜头与风格 | 镜头推近（工具测量） |
| 首帧主体保真 | 筷子、面条和碗与输入图一致 |
| 首帧背景保真 | 汤里的青菜和模糊的木质背景与输入图一致 |
| 文本要求的变化 | 有汤汁从面条上滴下 |

### i15

**红白相间的有轨电车亮着车灯，沿积雪的街道朝镜头驶来，大雪不停落下，一个撑黑伞的行人从电车后方由左向右穿过马路。镜头缓缓下摇。**

> The red and white tram moves toward the camera along the snowy street with its headlights glowing, as heavy snow keeps falling and a pedestrian with a black umbrella crosses the street behind the tram from left to right. The camera slowly tilts down.

镜头：向下摇 · 运动幅度：medium · 输入图：`a red and white tram traveling down a snowy street.jpg`（transportation）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 雪持续向下落 |
| 物理合理性 | 电车始终在轨道上 |
| 结构保真 | 电车车身保持刚性，不弯曲 |
| 结构保真 | 行人的身体自然 |
| 动作与事件 | 电车朝镜头驶来（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向下摇（工具测量） |
| 首帧主体保真 | 电车保持输入图中的红白涂装和车头样式 |
| 首帧背景保真 | 楼房、店铺招牌和路灯与输入图一致 |
| 首帧背景保真 | 招牌上的文字保持清晰且不变 |
| 文本要求的变化 | 出现一个撑黑伞的行人，从电车后方穿过 |
| 文本要求的变化 | 行人从左往右走 |

### i16

**蓝色渔船在金色的海面上缓缓向左航行，随波轻轻摇晃，海鸥在它周围盘旋，其中一只扎进水里。背景里的游轮停在原地。镜头向左摇跟着渔船。**

> The blue fishing boat sails slowly to the left across the golden sea, gently rocking on the waves, while the seagulls circle around it and one of them dives into the water. The cruise ship in the background stays in place. The camera pans left to follow the boat.

镜头：向左摇 · 运动幅度：medium · 输入图：`a blue fishing boat is navigating in the ocean next to a cruise ship.jpg`（transportation）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 渔船随波轻摇，并留下尾迹 |
| 物理合理性 | 海鸥扎进水里时溅起水花 |
| 结构保真 | 渔船船体和桅杆保持刚性 |
| 结构保真 | 海鸥没有多出、缺少或粘连的翅膀 |
| 动作与事件 | 渔船向左航行（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向左摇（工具测量） |
| 首帧主体保真 | 渔船保持输入图中的蓝色船身、白色船舱和船名字样 |
| 首帧背景保真 | 游轮、金色天空和远处海岸与输入图一致 |
| 文本要求的变化 | 一只海鸥扎进水里 |

### i17

**一阵风吹过蒲公英，更多种子从绒球上脱落，向右上方飘进蓝天，花茎被吹弯后又弹回来。镜头缓缓拉远。**

> A gust of wind blows across the dandelion and more seeds detach from the seed head, floating up and to the right into the blue sky, while the stem bends and springs back. The camera slowly zooms out.

镜头：拉远 · 运动幅度：medium · 输入图：`a dandelion blowing in the wind.jpg`（plant）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 种子脱落后随风向右上方飘 |
| 物理合理性 | 脱落的种子缓缓飘浮，不会直直掉下 |
| 结构保真 | 种子保持降落伞形状（细柄加绒毛） |
| 结构保真 | 始终是一根花茎一个绒球 |
| 动作与事件 | 花茎弯下后弹回（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头拉远（工具测量） |
| 首帧主体保真 | 开始时蒲公英绒球和花茎与输入图一致 |
| 首帧背景保真 | 带薄云的蓝天与输入图一致 |
| 文本要求的变化 | 更多种子离开绒球，绒球变稀 |

### i18

**空着的摇椅开始轻轻前后摇动，圣诞树上的彩灯开始闪烁，壁炉里燃起了火，火苗跳动。镜头缓缓向右摇过房间。**

> The empty rocking chair starts rocking gently back and forth, the Christmas tree lights begin to twinkle, and a fire is lit in the fireplace with flames dancing. The camera slowly pans right across the room.

镜头：向右摇 · 运动幅度：low · 输入图：`a living room with a christmas tree and a rocking chair.jpg`（indoor）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 摇椅摇动时靠弧形底座在原地摇 |
| 物理合理性 | 有火焰时，火焰在壁炉里向上跳动 |
| 结构保真 | 摇椅的腿、弧形底座和靠背保持完整 |
| 结构保真 | 家具保持直线和刚性形状 |
| 动作与事件 | 摇椅前后摇动（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向右摇（工具测量） |
| 首帧主体保真 | 圣诞树、上面的装饰和红色摇椅与输入图一致 |
| 首帧背景保真 | 书架、窗户、壁炉墙和电视与输入图一致 |
| 文本要求的变化 | 壁炉里出现火焰 |
| 文本要求的变化 | 圣诞树彩灯闪烁 |

### i19

**雪人周围开始下雪，它的红围巾在风中飘动，一只小知更鸟飞过来，落在它的圣诞帽顶上。镜头固定不动。**

> Snow starts falling around the snowman, its red scarf flutters in the wind, and a small robin flies in and lands on top of its Santa hat. The camera is static.

镜头：固定不动 · 运动幅度：low · 输入图：`a snowman wearing a santa hat and scarf.jpg`（other）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 下雪时雪花向下落 |
| 物理合理性 | 围巾随风飘动，但一直系在雪人身上 |
| 物理合理性 | 小鸟落下时停在帽子上，没有陷进去 |
| 结构保真 | 知更鸟没有多出、缺少或粘连的翅膀，喙和身体正常 |
| 结构保真 | 雪人始终是两个圆形身体部分 |
| 动作与事件 | 知更鸟落在圣诞帽顶上（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头固定不动（工具测量） |
| 首帧主体保真 | 雪人的脸、纽扣、圣诞帽、围巾和树枝手臂与输入图一致 |
| 首帧背景保真 | 灰色树林和雪地与输入图一致 |
| 文本要求的变化 | 出现飘落的雪 |
| 文本要求的变化 | 画面里出现一只小鸟 |

### i20

**蓝白色的烟缓缓卷曲上升，烟圈被拉细，消散在黑暗中，同时一缕新的细烟从左下方飘进来。镜头缓缓上摇，跟着烟走。**

> The blue and white smoke curls and rises slowly upward, the swirls stretching thin and dissolving into the darkness, while a new thin wisp drifts in from the bottom left. The camera slowly tilts up, following the smoke.

镜头：向上摇 · 运动幅度：medium · 输入图：`a blue and white smoke is swirly in the dark.jpg`（abstract）

| 维度 | 检查项 |
|---|---|
| 物理合理性 | 烟上升时逐渐扩散变淡 |
| 物理合理性 | 烟的运动是流体式的，没有僵硬或跳跃 |
| 动作与事件 | 烟上升（事件，判断出现在第几帧） |
| 镜头与风格 | 镜头向上摇（工具测量） |
| 首帧主体保真 | 烟保持输入图中的蓝白颜色 |
| 首帧背景保真 | 背景保持黑色 |
| 文本要求的变化 | 左下方出现一缕新的细烟 |
