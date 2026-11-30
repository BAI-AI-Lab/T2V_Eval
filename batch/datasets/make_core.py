"""Build the core prompt sets: 20 T2V and 20 I2V prompts, each scored by a judge on up to 10 dimensions.

Every prompt carries a checklist of yes/no items, and every item belongs to exactly one dimension, so one failure
(say a six-fingered hand) costs points in one dimension only. Items come in four kinds:
- judge:  a yes/no question the judge model answers from the frames ("yes" always means the video passes);
- event:  something that must happen; the judge gives the first frame where it is visible (or -1);
- order:  derived from the events (they happen in the stated order); no extra judge call;
- count:  the judge reports how many of something it sees, and the number is compared here (with a yes/no question
          the judge said "exactly two cats" was true for a one-cat video when the prompt asked for two; 2026-11-26);
- camera: measured by a tool (VBench-I2V's CoTracker camera classifier plus a RANSAC fit of the global motion;
          judge_tools.py), because the judge model cannot tell tilts and zooms apart from pans (LOGBOOK 2026-11-25).
Generic items (picture quality, temporal consistency, motion, and for I2V the first-frame match) are added to every
prompt here, so the judge needs no rubric knowledge beyond the items it is shown.

One fact, one dimension: whether a requested event or change happens is asked once (action, or text_change for I2V),
and the physics items about it are conditional ("When the ball bounces, each bounce is lower ..."; the judge answers
yes when the situation never occurs), so a missing event costs points in one dimension, not in two. Structure items
ask about visible errors ("no extra, missing, or merged legs"), so a leg hidden in the water is not a failure.

v2 (2026-11-30) is v1 with one sentence appended to every prompt, asking for a single continuous shot. Kling 4.0
cuts to close-ups on its own ("智能分镜默认开启", its usage guide) and did so in 4 of the 5 T2V prompts with a following
pan, while every checklist fails a cut ("no sudden jump, cut, or scene change"). The prompt now asks for what the
checklist checks; the checklists, ids and images are the same as v1, and the judge is shown the v1 text
(judge_prompt_en). v1 and v2 scores are not comparable as model scores: the prompts differ.

  python make_core.py            # writes core_{t2v,i2v}_{v1,v2}.json and core_v1_review.md
  python make_core.py --check    # exit 1 if the files in the repo are not what this script writes
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

DIMS_T2V = ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style",
            "content", "attribute", "spatial"]
DIMS_I2V = ["visual", "temporal", "motion", "physics", "structure", "action", "camera_style",
            "subject_fidelity", "background_fidelity", "text_change"]
DIM_ZH = {
    "visual": "画面质量", "temporal": "时序一致性", "motion": "运动质量", "physics": "物理合理性",
    "structure": "结构保真", "action": "动作与事件", "camera_style": "镜头与风格", "content": "内容完整",
    "attribute": "属性绑定", "spatial": "空间关系", "subject_fidelity": "首帧主体保真",
    "background_fidelity": "首帧背景保真", "text_change": "文本要求的变化",
}
# which VBench dimensions each one replaces ("new" = not in VBench 1.0 / VBench-I2V)
DIM_FROM = {
    "visual": "imaging_quality + aesthetic_quality",
    "temporal": "subject_consistency + background_consistency + temporal_flickering",
    "motion": "motion_smoothness + dynamic_degree",
    "physics": "new (VBench-2.0 Physics / Commonsense)",
    "structure": "new (VBench-2.0 Human Anatomy, extended to animals and objects)",
    "action": "human_action, extended to multi-step events",
    "camera_style": "temporal_style + appearance_style (+ camera_motion)",
    "content": "object_class + multiple_objects + scene",
    "attribute": "color, extended to material and clothing",
    "spatial": "spatial_relationship, extended to direction of movement",
    "subject_fidelity": "i2v_subject",
    "background_fidelity": "i2v_background",
    "text_change": "new",
}
CAMERA_ZH = {"pan_left": "向左摇", "pan_right": "向右摇", "tilt_up": "向上摇", "tilt_down": "向下摇",
             "zoom_in": "推近", "zoom_out": "拉远", "static": "固定不动"}
CAMERA_EN = {"pan_left": "pans left", "pan_right": "pans right", "tilt_up": "tilts up", "tilt_down": "tilts down",
             "zoom_in": "zooms in", "zoom_out": "zooms out", "static": "stays static"}
MIN_DIMS_PER_PROMPT = 7
MIN_PROMPTS_PER_DIM = 12

GENERIC = [
    ("visual", "Every frame is sharp and clean, without heavy blur, noise, or compression artifacts.",
     "每一帧都清晰干净，没有明显模糊、噪点或压缩块"),
    ("visual", "No watermark, logo, caption, garbled text, or border is overlaid on the video.",
     "画面上没有叠加水印、台标、字幕、乱码文字或黑边"),
    ("visual", "There are no rendering artifacts such as melted or smeared textures, color blotches, or warped surfaces.",
     "没有渲染瑕疵：纹理融化或涂抹、色块、表面扭曲"),
    ("visual", "Lighting, colors, and exposure look natural and coherent for the scene and the requested style.",
     "光照、色彩和曝光自然，与场景和要求的风格相符"),
    ("temporal", "There is no sudden jump, cut, or scene change between consecutive frames.",
     "相邻帧之间没有突然跳变、切镜或换场景"),
    ("temporal", "No object or person appears or disappears without a visible cause.",
     "没有物体或人物无缘无故出现或消失"),
    ("temporal", "Each main subject keeps the same identity throughout (face, body, clothing, colors, markings).",
     "每个主体从头到尾都是同一个（脸、身形、衣着、颜色、花纹不变）"),
    ("temporal", "The background keeps its layout and appearance, apart from changes caused by camera movement "
                 "or asked for in the prompt.",
     "背景的布局和外观保持一致（镜头运动和提示词要求的变化除外）"),
    ("temporal", "There is no unintended flicker in brightness, color, or texture.",
     "没有非预期的亮度、颜色或纹理闪烁"),
    # a frozen video loses points through the motion-level item (every level asks for visible motion) and the
    # events, not twice more here
    ("motion", "Movement is smooth and continuous, without jitter or stutter (if nothing moves, answer yes).",
     "运动流畅连续，没有抖动或卡顿（画面里没有东西在动时算通过）"),
    ("motion", "Anything that moves does so in a natural way and at a plausible speed (if nothing moves, answer yes).",
     "在动的东西运动方式自然、速度合理（画面里没有东西在动时算通过）"),
]
MOTION_LEVEL = {
    "high": ("motion", "The main subject clearly moves as described; the video is not nearly static.",
             "主体明显按描述在动，视频不是几乎静止的"),
    "medium": ("motion", "The main subject visibly moves as described; the video is not nearly static.",
               "主体可见地按描述在动，视频不是几乎静止的"),
    "low": ("motion", "The small motions described are visible, and apart from them the scene stays calm, without "
                      "large unrequested movements.",
            "描述中的小幅运动看得见，除此之外画面保持平静，没有多余的大幅运动"),
}
GENERIC_I2V = [
    ("background_fidelity", "The first frame closely matches the input image (same subject, layout, and colors).",
     "第一帧与输入图基本一致（主体、布局、颜色相同）"),
]

# ---------------------------------------------------------------- T2V
# (id, prompt_en, prompt_zh, camera, style or None, motion level, tags, events [(en, zh)], events ordered?, items)
# items: (dim, en, zh)
T2V = [
    dict(id="t01", camera="static", motion="medium", tags=dict(subject="human", scene="indoor", difficulty="medium"),
         en="In a bright modern kitchen, a woman in a yellow apron cracks an egg into a glass bowl that stands to the "
            "left of a red frying pan, then whisks the egg with a fork. The camera stays static at counter height.",
         zh="明亮的现代厨房里，一位系黄色围裙的女人把一个鸡蛋磕进玻璃碗（碗在红色平底锅左边），然后用叉子把蛋打散。镜头固定在台面高度不动。",
         events=[("The woman cracks an egg over the glass bowl", "女人在玻璃碗上方磕开鸡蛋"),
                 ("The woman whisks the egg in the bowl with a fork", "女人用叉子在碗里打蛋")],
         items=[("content", "A woman is present in a kitchen.", "厨房里有一个女人"),
                ("content", "There is a glass bowl and a frying pan on the counter.", "台面上有玻璃碗和平底锅"),
                ("attribute", "The woman's apron is yellow.", "围裙是黄色的"),
                ("attribute", "The frying pan is red.", "平底锅是红色的"),
                ("attribute", "The bowl is made of transparent glass.", "碗是透明玻璃的"),
                ("spatial", "The glass bowl is to the left of the frying pan, as seen by the viewer.", "从观众角度看，玻璃碗在平底锅左边"),
                ("physics", "When the egg is cracked, its contents fall into the bowl and stay there as a liquid.", "磕开鸡蛋时，蛋液落进碗里，并以液体形态留在碗中"),
                ("physics", "When the egg is cracked, the shell breaks open instead of passing through the bowl or the hands.", "磕鸡蛋时，蛋壳是被磕开的，没有穿过碗或手"),
                ("structure", "Where her hands are visible, they have no extra, missing, or fused fingers and hold the egg and the fork naturally.", "看得见的手没有多指、少指或手指粘连，拿鸡蛋和叉子的姿势自然"),
                ("structure", "Her face and arms are free of distortion.", "她的脸和手臂没有变形"),
                ("structure", "The fork keeps its shape.", "叉子形状保持不变")]),
    dict(id="t02", camera="pan_right", motion="high", tags=dict(subject="human", scene="urban", difficulty="medium"),
         en="Two children in red raincoats and blue rubber boots run from left to right along a wet cobblestone street "
            "at dusk, splashing through puddles, while warm shop lights reflect in the water. The camera pans right to "
            "follow them.",
         zh="黄昏时分，两个穿红色雨衣、蓝色雨靴的孩子在湿漉漉的石板路上从左往右跑，踩过水坑溅起水花，店铺暖色灯光倒映在水面上。镜头向右摇跟着他们。",
         events=[("The children run along the street", "孩子们沿街奔跑"),
                 ("A child's boot splashes into a puddle", "孩子的靴子踩进水坑溅起水花")], ordered=False,
         items=[("content", "children", "孩子的数量是 2", {"count": 2}),
                ("content", "The street is paved with cobblestones and has puddles.", "路面是石板路，并且有水坑"),
                ("content", "The scene is at dusk with shop lights on.", "场景是黄昏，店铺亮着灯"),
                ("attribute", "Both children wear red raincoats.", "两个孩子都穿红色雨衣"),
                ("attribute", "Their boots are blue.", "雨靴是蓝色的"),
                ("spatial", "The children move from the left side toward the right side of the frame.", "孩子们在画面中从左往右移动"),
                ("physics", "When a boot hits a puddle, water splashes up and falls back down.", "靴子踩进水坑时溅起水花，然后落下"),
                ("physics", "The shop lights are reflected in the wet ground or the puddles.", "湿地面或水坑里有店铺灯光的倒影"),
                ("structure", "No child shows extra, missing, or merged arms or legs, and the legs do not swap while running.", "孩子身上看不到多出、缺少或粘连的手脚，跑动时腿没有交换"),
                ("structure", "The children's faces are not distorted.", "孩子的脸没有变形")]),
    dict(id="t03", camera="static", motion="high", tags=dict(subject="animal", scene="park", difficulty="medium"),
         en="A golden retriever leaps to catch a green frisbee in mid-air above a grassy park lawn, then lands and trots "
            "back toward a man in a gray hoodie who stands beside an oak tree on the right side of the frame. The camera "
            "is static.",
         zh="金毛犬在公园草坪上方跃起，在空中接住一个绿色飞盘，落地后小跑回到画面右侧一位穿灰色连帽衫、站在橡树旁的男人身边。镜头固定不动。",
         events=[("The dog leaps into the air", "狗跃到空中"),
                 ("The dog catches the frisbee in its mouth", "狗用嘴接住飞盘"),
                 ("The dog lands and trots toward the man", "狗落地后朝男人小跑过去")],
         items=[("content", "There is one dog, one frisbee, one man, and a tree in a grassy park.", "草地公园里有一只狗、一个飞盘、一个男人和一棵树"),
                ("attribute", "The dog is a golden retriever with golden fur.", "狗是金毛，毛色金黄"),
                ("attribute", "The frisbee is green.", "飞盘是绿色的"),
                ("attribute", "The man's hoodie is gray.", "男人的连帽衫是灰色的"),
                ("spatial", "The man and the tree are on the right side of the frame.", "男人和树在画面右侧"),
                ("spatial", "The man stands next to the tree.", "男人站在树旁边"),
                ("physics", "Before the catch, the frisbee moves along a smooth flight path.", "被接住前，飞盘沿平滑轨迹飞行"),
                ("physics", "When the dog leaps, it comes back down to the ground.", "狗跃起后会落回地面"),
                ("structure", "The dog shows no extra, missing, or merged legs, tails, or heads in any frame.", "狗在任何一帧都没有多出、缺少或粘连的腿、尾巴或头"),
                ("structure", "The man's body and face are free of distortion.", "男人的身体和脸没有变形")]),
    dict(id="t04", camera="tilt_up", motion="medium", tags=dict(subject="vehicle", scene="urban night", difficulty="medium"),
         en="At night on a rain-soaked city intersection, a yellow taxi stops at a red traffic light while a cyclist in a "
            "white helmet rides past in front of it from right to left, and neon signs reflect on the wet asphalt. The "
            "camera slowly tilts up to reveal tall skyscrapers.",
         zh="夜晚，雨后湿透的城市路口，一辆黄色出租车在红灯前停下，一个戴白色头盔的骑车人从它前方由右向左骑过，霓虹灯倒映在湿沥青路面上。镜头缓缓上摇，露出高楼。",
         events=[("The taxi comes to a stop", "出租车停下"),
                 ("The cyclist rides past in front of the taxi", "骑车人从出租车前方骑过")], ordered=False,
         items=[("content", "There is a taxi, a traffic light, a cyclist, and tall buildings.", "有出租车、红绿灯、骑车人和高楼"),
                ("attribute", "The taxi is yellow.", "出租车是黄色的"),
                ("attribute", "The traffic light shows red.", "红绿灯亮红灯"),
                ("attribute", "The cyclist wears a white helmet.", "骑车人戴白色头盔"),
                ("spatial", "The cyclist passes in front of the taxi, between the taxi and the camera.", "骑车人从出租车前方经过（在出租车和镜头之间）"),
                ("spatial", "The cyclist moves from right to left in the frame.", "骑车人在画面中从右往左移动"),
                ("physics", "Neon lights and signs are reflected on the wet road.", "湿路面上有霓虹灯的倒影"),
                ("physics", "When the taxi has stopped, it stays still without sliding.", "出租车停下后保持不动，没有滑动"),
                ("structure", "The bicycle keeps round wheels and an intact frame, without parts appearing, vanishing, or merging.", "自行车车轮是圆的、车架完整，没有零件凭空出现、消失或粘连"),
                ("structure", "The cyclist's body and limbs look natural.", "骑车人的身体和四肢自然"),
                ("structure", "The taxi keeps a rigid car shape.", "出租车保持刚性车身形状")]),
    dict(id="t05", camera="zoom_out", motion="high", tags=dict(subject="nature", scene="coast", difficulty="easy"),
         en="Ocean waves crash against black volcanic rocks on a rugged coastline, throwing white spray into the air, "
            "while a lighthouse with red and white stripes stands on the cliff on the right. The camera slowly zooms out.",
         zh="海浪拍打崎岖海岸上的黑色火山岩，激起白色浪花，右侧悬崖上立着一座红白条纹的灯塔。镜头缓缓拉远。",
         events=[("A wave crashes against the rocks", "海浪拍上岩石")],
         items=[("content", "There are waves, rocks, a cliff, and a lighthouse.", "有海浪、岩石、悬崖和灯塔"),
                ("attribute", "The rocks are black.", "岩石是黑色的"),
                ("attribute", "The lighthouse has red and white stripes.", "灯塔是红白条纹"),
                ("attribute", "The spray is white.", "浪花是白色的"),
                ("spatial", "The lighthouse stands on the cliff on the right side of the frame.", "灯塔在画面右侧的悬崖上"),
                ("physics", "When a wave hits the rocks, spray rises and then falls back down.", "浪打到岩石时浪花上扬，然后落下"),
                ("physics", "The water moves like a liquid, flowing around and off the rocks.", "水像液体一样绕着岩石流动、从岩石上流下"),
                ("structure", "The lighthouse keeps a straight, stable shape.", "灯塔形状笔直稳定"),
                ("structure", "The rocks stay solid and keep their shape.", "岩石是固体，形状不变")]),
    dict(id="t06", camera="pan_left", motion="medium", style=("watercolor painting", "水彩画"),
         tags=dict(subject="animal", scene="forest", difficulty="medium"),
         en="A watercolor painting style animation of a small red fox walking from right to left through a snowy birch "
            "forest, leaving footprints in the snow, then stopping to look up at a black crow perched on a branch above "
            "it. The camera pans left.",
         zh="水彩画风格动画：一只小红狐从右往左穿过下雪的白桦林，在雪地上留下脚印，然后停下抬头看着它上方树枝上的一只黑乌鸦。镜头向左摇。",
         events=[("The fox walks through the snow", "狐狸在雪地里走"),
                 ("The fox stops and looks up at the crow", "狐狸停下抬头看乌鸦")],
         items=[("content", "There is one fox, one crow, and a snowy birch forest.", "有一只狐狸、一只乌鸦和下雪的白桦林"),
                ("attribute", "The fox is red-orange.", "狐狸是红橙色的"),
                ("attribute", "The crow is black.", "乌鸦是黑色的"),
                ("attribute", "The birch trunks are white.", "白桦树干是白色的"),
                ("spatial", "The crow is on a branch above the fox.", "乌鸦在狐狸上方的树枝上"),
                ("spatial", "The fox walks from right to left in the frame.", "狐狸在画面中从右往左走"),
                ("physics", "When the fox steps in the snow, footprints appear and remain afterwards.", "狐狸踩过的地方出现脚印，并且之后还在"),
                ("structure", "The fox shows no extra, missing, or merged legs, tails, or heads in any frame.", "狐狸在任何一帧都没有多出、缺少或粘连的腿、尾巴或头"),
                ("structure", "The crow shows no extra, missing, or merged wings, and its beak and body look normal.", "乌鸦没有多出、缺少或粘连的翅膀，喙和身体正常")]),
    dict(id="t07", camera="static", motion="high", tags=dict(subject="human", scene="indoor gym", difficulty="hard"),
         en="In an indoor gym, a tall player in a green jersey dribbles a basketball twice, then jumps and shoots, and "
            "the ball arcs through the air and drops through the hoop, while a second player in a white jersey stands on "
            "the left side of the frame. The camera is static.",
         zh="室内体育馆里，一个穿绿色球衣的高个球员运球两次，然后起跳投篮，球划出弧线落进篮筐；另一个穿白色球衣的球员站在画面左侧。镜头固定不动。",
         events=[("The player in green dribbles the ball", "绿衣球员运球"),
                 ("He jumps and shoots", "他起跳投篮"),
                 ("The ball drops through the hoop", "球落进篮筐")],
         items=[("content", "basketball players", "球员的数量是 2", {"count": 2}),
                ("content", "There is a basketball and a hoop in a gym.", "体育馆里有一个篮球和一个篮筐"),
                ("attribute", "The shooting player wears a green jersey.", "投篮的球员穿绿色球衣"),
                ("attribute", "The other player wears a white jersey.", "另一名球员穿白色球衣"),
                ("spatial", "The player in white is on the left side of the frame.", "白衣球员在画面左侧"),
                ("physics", "When dribbled, the ball bounces off the floor and back to the hand.", "运球时球从地板弹回手中"),
                ("physics", "When the ball is shot, it follows an arc and then falls downward.", "球投出后沿弧线运动，然后向下落"),
                ("physics", "There is only one ball at all times.", "始终只有一个球"),
                ("structure", "Where the players' hands are visible, they have no extra, missing, or fused fingers and hold the ball naturally.", "看得见的球员的手没有多指、少指或手指粘连，持球自然"),
                ("structure", "Neither player shows extra, missing, or merged arms or legs.", "两名球员身上都看不到多出、缺少或粘连的手脚")]),
    dict(id="t08", camera="zoom_in", motion="low", tags=dict(subject="hand and objects", scene="indoor table", difficulty="easy"),
         en="Close-up of a hand pouring hot coffee from a silver kettle into a white ceramic mug on a wooden table, with "
            "steam rising from the mug and a croissant on a plate to the right of the mug. The camera slowly zooms in.",
         zh="特写：一只手从银色水壶里把热咖啡倒进木桌上的白色陶瓷杯，杯口冒着热气，杯子右边的盘子里放着一个牛角面包。镜头缓缓推近。",
         events=[("Coffee pours from the kettle into the mug", "咖啡从壶里倒进杯中")],
         items=[("content", "There is a hand, a kettle, a mug, a plate with a croissant, and a wooden table.", "有一只手、一个水壶、一个杯子、一盘牛角面包和一张木桌"),
                ("attribute", "The kettle is silver.", "水壶是银色的"),
                ("attribute", "The mug is white.", "杯子是白色的"),
                ("attribute", "The table is wooden.", "桌子是木头的"),
                ("spatial", "The croissant plate is to the right of the mug.", "牛角面包的盘子在杯子右边"),
                ("physics", "When coffee is poured, it falls in a continuous stream into the mug, not beside it.", "倒咖啡时，咖啡连续地落进杯里，没有落到杯外"),
                ("physics", "The coffee in the mug rises or stays, and does not vanish.", "杯中咖啡液面上升或保持，不会凭空消失"),
                ("physics", "Steam rises upward from the mug.", "热气从杯口向上升"),
                ("structure", "The hand has no extra, missing, or fused fingers and holds the kettle naturally.", "手没有多指、少指或手指粘连，握壶自然"),
                ("structure", "The mug and the kettle, including their handles, keep rigid shapes.", "杯子和水壶（包括把手）保持刚性形状")]),
    dict(id="t09", camera="tilt_down", motion="medium", style=("claymation", "黏土定格动画"),
         tags=dict(subject="animal", scene="ice", difficulty="hard"),
         en="Claymation style: three small penguins slide one after another on their bellies down an icy slope into blue "
            "water, each making a splash, while a large orange sun sets behind an iceberg. The camera tilts down to "
            "follow them.",
         zh="黏土动画风格：三只小企鹅一只接一只肚皮朝下滑下冰坡，扑进蓝色的水里，各自溅起水花；巨大的橙色太阳正在冰山后落下。镜头向下摇跟着它们。",
         events=[("The penguins slide down the slope", "企鹅滑下冰坡"),
                 ("The penguins enter the water", "企鹅进入水中")],
         items=[("content", "penguins", "企鹅的数量是 3", {"count": 3}),
                ("content", "There is an icy slope, water, an iceberg, and a sun.", "有冰坡、水、冰山和太阳"),
                ("attribute", "The water is blue.", "水是蓝色的"),
                ("attribute", "The sun is orange.", "太阳是橙色的"),
                ("spatial", "The sun is behind the iceberg, partly hidden by it.", "太阳在冰山后面（被冰山挡住一部分）"),
                ("action", "The penguins slide one after another rather than all at once.", "企鹅是一只接一只滑下，不是同时"),
                ("physics", "When the penguins slide, they slide downhill, not uphill.", "企鹅滑动时是往下坡滑，不是往上"),
                ("physics", "When a penguin enters the water, it makes a splash.", "企鹅入水时溅起水花"),
                ("structure", "No penguin shows extra, missing, or merged flippers, beaks, or heads in any frame.", "企鹅在任何一帧都没有多出、缺少或粘连的鳍状肢、喙或头")]),
    dict(id="t10", camera="pan_left", motion="medium", tags=dict(subject="human", scene="stage", difficulty="hard"),
         en="A ballet dancer in a white tutu performs a slow pirouette on a dark theater stage under a single spotlight, "
            "then extends one leg back into an arabesque, while a black grand piano stands at the left edge of the stage. "
            "The camera pans left.",
         zh="一位穿白色芭蕾舞裙的舞者在昏暗剧场舞台的一束聚光灯下缓慢旋转，然后向后伸出一条腿做阿拉贝斯克舞姿；一架黑色三角钢琴摆在舞台左边。镜头向左摇。",
         events=[("The dancer spins in a pirouette", "舞者原地旋转"),
                 ("The dancer extends one leg back into an arabesque", "舞者向后伸腿做阿拉贝斯克")],
         items=[("content", "There is one dancer, a stage with a spotlight, and a grand piano.", "有一位舞者、一个打着聚光灯的舞台和一架三角钢琴"),
                ("attribute", "The tutu is white.", "舞裙是白色的"),
                ("attribute", "The piano is black.", "钢琴是黑色的"),
                ("spatial", "The piano is at the left side of the stage.", "钢琴在舞台左边"),
                ("spatial", "The dancer stands inside the spotlight.", "舞者站在聚光灯光圈里"),
                ("physics", "When the dancer spins, the tutu and the hair swing outward.", "舞者旋转时，舞裙和头发向外甩"),
                ("physics", "The dancer's lighting and shadow stay consistent with the single spotlight above.", "舞者的受光和影子与上方单一聚光灯一致"),
                ("structure", "During and after the spin, the dancer shows no extra, missing, or merged arms or legs, and the joints bend naturally.", "旋转中和旋转后，舞者都没有多出、缺少或粘连的手脚，关节弯曲自然"),
                ("structure", "The dancer's feet and hands are not malformed.", "舞者的脚和手没有畸形"),
                ("structure", "The dancer's face is not distorted.", "舞者的脸没有变形")]),
    dict(id="t11", camera="tilt_down", motion="high", tags=dict(subject="animal", scene="harbor", difficulty="medium"),
         en="A flock of white seagulls flies over a busy harbor with colorful fishing boats; one seagull swoops down and "
            "lands on a wooden post in the foreground while the others keep flying toward the open sea. The camera tilts "
            "down.",
         zh="一群白色海鸥飞过停满彩色渔船的繁忙港口；其中一只俯冲下来落在前景的木桩上，其余继续飞向外海。镜头向下摇。",
         events=[("The flock flies over the harbor", "鸥群飞过港口"),
                 ("One seagull lands on the wooden post", "一只海鸥落在木桩上")],
         items=[("content", "There is a flock of seagulls, a harbor, fishing boats, and a wooden post.", "有一群海鸥、一个港口、渔船和一根木桩"),
                ("attribute", "The seagulls are white.", "海鸥是白色的"),
                ("attribute", "The fishing boats are colorful.", "渔船是彩色的"),
                ("attribute", "The post is wooden.", "桩子是木头的"),
                ("spatial", "The wooden post is in the foreground, closer to the camera than the boats.", "木桩在前景，比渔船离镜头近"),
                ("spatial", "The other seagulls fly away from the landing one, toward the sea.", "其余海鸥离开落下的那只，飞向海面"),
                ("physics", "When the seagulls fly, they flap their wings.", "海鸥飞行时扇动翅膀"),
                ("physics", "When a seagull lands, it slows down and stands on the post instead of passing through it.", "海鸥落下时减速并站在木桩上，没有穿过木桩"),
                ("structure", "No seagull shows extra, missing, or merged wings or heads.", "海鸥没有多出、缺少或粘连的翅膀或头"),
                ("structure", "The boats keep rigid shapes.", "渔船保持刚性形状")]),
    dict(id="t12", camera="static", motion="medium", style=("Japanese anime", "日式动画"),
         tags=dict(subject="human", scene="road", difficulty="medium"),
         en="Anime style: a girl with short blue hair and a red scarf rides a bicycle down a hillside road lined with "
            "cherry blossom trees, as pink petals blow across the scene from right to left. The camera is static as she "
            "passes by.",
         zh="日式动画风格：一个短蓝发、围红围巾的女孩骑自行车沿着两旁种满樱花树的山坡路往下骑，粉色花瓣被风从右往左吹过画面。镜头固定不动，看着她骑过。",
         events=[("The girl rides the bicycle down the road", "女孩骑车沿路下坡")],
         items=[("content", "There is one girl on a bicycle and a road lined with cherry blossom trees.", "有一个骑车的女孩和一条两旁是樱花树的路"),
                ("attribute", "The girl's hair is short and blue.", "女孩是蓝色短发"),
                ("attribute", "Her scarf is red.", "围巾是红色的"),
                ("attribute", "The petals and blossoms are pink.", "花瓣和樱花是粉色的"),
                ("spatial", "The cherry trees line both sides of the road.", "樱花树在路两旁"),
                ("spatial", "The petals drift from right to left across the frame.", "花瓣在画面中从右往左飘"),
                ("physics", "When she rides, the bicycle wheels turn.", "她骑行时车轮在转"),
                ("physics", "The petals drift with the wind and fall gradually instead of shooting upward.", "花瓣随风飘落，不会往上飞"),
                ("physics", "The scarf trails behind her in the wind.", "围巾在风中向后飘"),
                ("structure", "The bicycle keeps two wheels and an intact frame, without parts appearing, vanishing, or merging.", "自行车始终是两个轮子、车架完整，没有零件凭空出现、消失或粘连"),
                ("structure", "The girl's arms and legs are attached correctly and her hands hold the handlebars.", "女孩的手脚连接正常，双手握着车把")]),
    dict(id="t13", camera="pan_right", motion="low", tags=dict(subject="human", scene="office", difficulty="easy"),
         en="In a sunlit office, a man in a navy suit standing on the left hands a blue folder to a woman sitting at a "
            "desk on the right; she opens the folder and nods. A potted plant stands on the desk next to a silver laptop. "
            "The camera slowly pans right.",
         zh="阳光充足的办公室里，站在左边、穿藏青色西装的男人把一个蓝色文件夹递给坐在右边办公桌前的女人；她打开文件夹并点头。办公桌上的银色笔记本电脑旁有一盆绿植。镜头缓缓向右摇。",
         events=[("The man hands the folder to the woman", "男人把文件夹递给女人"),
                 ("The woman opens the folder", "女人打开文件夹"),
                 ("The woman nods", "女人点头")],
         items=[("content", "There is one man, one woman, a desk, a folder, a laptop, and a potted plant.", "有一个男人、一个女人、一张办公桌、一个文件夹、一台笔记本电脑和一盆绿植"),
                ("attribute", "The man's suit is navy blue.", "男人的西装是藏青色"),
                ("attribute", "The folder is blue.", "文件夹是蓝色的"),
                ("attribute", "The laptop is silver.", "笔记本电脑是银色的"),
                ("spatial", "The man is on the left and the woman is on the right.", "男人在左边，女人在右边"),
                ("spatial", "The potted plant is next to the laptop on the desk.", "绿植在桌上、笔记本电脑旁边"),
                ("physics", "When the folder is handed over, it passes from hand to hand without passing through hands or vanishing.", "递文件夹时，它从一只手传到另一只手，没有穿过手或消失"),
                ("physics", "The woman stays seated on her chair instead of floating or sinking into it.", "女人一直坐在椅子上，没有悬空或陷进椅子"),
                ("structure", "Where their hands are visible, they have no extra, missing, or fused fingers and grip the folder naturally.", "看得见的手没有多指、少指或手指粘连，拿文件夹的姿势自然"),
                ("structure", "Their faces are free of distortion.", "两人的脸没有变形")]),
    dict(id="t14", camera="pan_left", motion="high", tags=dict(subject="animal", scene="beach", difficulty="medium"),
         en="A black horse gallops from right to left along the edge of the sea on a sandy beach at sunrise, kicking up "
            "wet sand and water droplets, while seagulls fly in the background. The camera pans left to follow the horse.",
         zh="日出时分，一匹黑马沿着沙滩的海水边缘从右往左飞奔，踢起湿沙和水珠，背景里有海鸥在飞。镜头向左摇跟着马。",
         events=[("The horse gallops along the shore", "马沿着海边奔跑")],
         items=[("content", "There is one horse, a sandy beach, the sea, and seagulls.", "有一匹马、沙滩、大海和海鸥"),
                ("attribute", "The horse is black.", "马是黑色的"),
                ("attribute", "The sky has sunrise colors.", "天空是日出的颜色"),
                ("spatial", "The horse runs from right to left in the frame.", "马在画面中从右往左跑"),
                ("spatial", "The seagulls are in the background, behind the horse.", "海鸥在背景里、马的后方"),
                ("spatial", "The horse runs along the water's edge.", "马沿着水边跑"),
                ("physics", "Sand and water droplets kicked up by the hooves fall back down.", "马蹄踢起的沙和水珠会落回地面"),
                ("physics", "When the horse runs, its hooves touch the ground in a running rhythm instead of gliding.",
                 "马奔跑时马蹄按节奏着地，不是滑行"),
                ("structure", "The horse shows no extra, missing, or merged legs while galloping.", "马奔跑时没有多出、缺少或粘连的腿"),
                ("structure", "The horse's head, mane, and tail look normal.", "马的头、鬃毛和尾巴正常")]),
    dict(id="t15", camera="static", motion="low", tags=dict(subject="objects", scene="still life", difficulty="easy"),
         en="On a dark wooden table, a tall white candle burns to the left of a stack of three old leather books; a soft "
            "breeze makes the flame sway and lean to the right, and a thin line of smoke rises. The camera is static.",
         zh="深色木桌上，一支高高的白蜡烛在一摞三本旧皮面书的左边燃烧；一阵微风吹得火苗摇晃并向右倾斜，一缕细烟升起。镜头固定不动。",
         events=[("The flame sways and leans to the right", "火苗摇晃并向右倾斜"),
                 ("A thin line of smoke rises", "一缕细烟升起")], ordered=False,
         items=[("content", "There is a candle, a stack of books, and a wooden table.", "有一支蜡烛、一摞书和一张木桌"),
                ("content", "books in the stack", "那摞书的本数是 3", {"count": 3}),
                ("attribute", "The candle is white.", "蜡烛是白色的"),
                ("attribute", "The books have leather covers.", "书是皮面的"),
                ("attribute", "The table is dark wood.", "桌子是深色木头"),
                ("spatial", "The candle is to the left of the books.", "蜡烛在书的左边"),
                ("physics", "The flame stays attached to the wick and still points generally upward while leaning.", "火苗始终连着烛芯，倾斜时大体仍向上"),
                ("physics", "The smoke spreads out and fades as it rises.", "烟在上升过程中散开变淡"),
                ("physics", "The candle and the books stay in place.", "蜡烛和书保持不动"),
                ("structure", "The candle stays straight and keeps its shape.", "蜡烛保持笔直，形状不变"),
                ("structure", "The books keep rigid rectangular shapes.", "书保持长方体刚性形状")]),
    dict(id="t16", camera="zoom_out", motion="medium", style=("oil painting", "油画"),
         tags=dict(subject="human", scene="lake", difficulty="medium"),
         en="Oil painting style: a small wooden rowboat with two people rowing glides across a calm mountain lake at "
            "sunset, leaving spreading ripples behind it, while snow-capped peaks are reflected in the water. The camera "
            "slowly zooms out.",
         zh="油画风格：一艘小木船上两个人在划桨，船在日落时平静的山间湖面上滑行，船后留下扩散的涟漪，雪山倒映在水中。镜头缓缓拉远。",
         events=[("The two people row with oars", "两个人划桨")],
         items=[("content", "There is one rowboat on a lake, with mountains around.", "湖上有一艘船，周围是群山"),
                ("content", "people in the rowboat", "船上的人数是 2", {"count": 2}),
                ("attribute", "The boat is wooden.", "船是木头的"),
                ("attribute", "The mountain peaks are snow-capped.", "山顶覆盖积雪"),
                ("attribute", "The light has sunset colors.", "光线是日落的颜色"),
                ("spatial", "The ripples spread out behind the boat.", "涟漪在船的后方扩散"),
                ("spatial", "The mountains are in the background beyond the lake.", "群山在湖对面的背景里"),
                ("physics", "When the oars push the water, the boat moves forward.", "桨划水时，船随之前进"),
                ("physics", "The reflection in the water matches the mountains above.", "水中倒影与上方的山一致"),
                ("structure", "Neither rower shows extra, missing, or merged arms, and they hold the oars naturally.", "两个划船的人都没有多出、缺少或粘连的手臂，握桨自然"),
                ("structure", "The boat and the oars keep rigid shapes.", "船和桨保持刚性形状")]),
    dict(id="t17", camera="zoom_in", motion="low", style=("3D cartoon animation", "3D 卡通动画"),
         tags=dict(subject="robot and plant", scene="windowsill", difficulty="easy"),
         en="3D cartoon animation style: a small white robot with round blue eyes waters a potted sunflower on a "
            "windowsill using a green watering can, and the sunflower slowly turns its head toward the sunlight. The "
            "camera slowly zooms in.",
         zh="3D 卡通动画风格：一个长着圆圆蓝眼睛的白色小机器人，用绿色洒水壶给窗台上的一盆向日葵浇水，向日葵慢慢把花盘转向阳光。镜头缓缓推近。",
         events=[("The robot waters the sunflower", "机器人给向日葵浇水"),
                 ("The sunflower turns toward the sunlight", "向日葵转向阳光")],
         items=[("content", "There is one robot, a potted sunflower, a watering can, and a windowsill.", "有一个机器人、一盆向日葵、一个洒水壶和窗台"),
                ("attribute", "The robot is white.", "机器人是白色的"),
                ("attribute", "The robot's eyes are round and blue.", "机器人的眼睛是圆的、蓝色的"),
                ("attribute", "The watering can is green.", "洒水壶是绿色的"),
                ("spatial", "The potted sunflower is on the windowsill.", "向日葵花盆在窗台上"),
                ("spatial", "The sunflower turns toward the window, where the light comes from.", "向日葵转向光线来的窗户方向"),
                ("physics", "When the robot waters the plant, the water flows downward from the spout into the pot, not upward or frozen in the air.", "浇水时，水从壶嘴向下流进花盆，不会往上流或悬在空中"),
                ("structure", "The robot keeps the same body shape and number of limbs.", "机器人的身体形状和肢体数量不变"),
                ("structure", "The sunflower keeps one flower head on one stem.", "向日葵始终是一根茎一个花盘"),
                ("structure", "The watering can stays intact.", "洒水壶保持完整")]),
    dict(id="t18", camera="tilt_up", motion="medium", tags=dict(subject="vehicle and crowd", scene="station", difficulty="medium"),
         en="At a busy train station platform, a silver high-speed train pulls in on the left and comes to a stop, while "
            "passengers with suitcases wait behind a yellow safety line on the right. The camera slowly tilts up toward "
            "the glass roof.",
         zh="繁忙的火车站站台上，一列银色高铁从左侧驶入并停下，右侧的乘客拖着行李箱在黄色安全线后等候。镜头缓缓上摇，看向玻璃顶棚。",
         events=[("The train pulls into the station", "列车驶入车站"),
                 ("The train comes to a stop", "列车停下")],
         items=[("content", "There is a train, a platform, several passengers with suitcases, and a glass roof.", "有列车、站台、几位拖行李箱的乘客和玻璃顶棚"),
                ("attribute", "The train is silver.", "列车是银色的"),
                ("attribute", "The safety line is yellow.", "安全线是黄色的"),
                ("spatial", "The train is on the left and the passengers are on the right.", "列车在左边，乘客在右边"),
                ("spatial", "The passengers stand behind the safety line, away from the train.", "乘客站在安全线后面，远离列车"),
                ("physics", "When the train comes in, it slows down smoothly before stopping, without jumping forward.", "列车进站时平稳减速再停下，没有瞬移"),
                ("physics", "Passengers and suitcases do not pass through each other.", "乘客和行李箱没有互相穿过"),
                ("structure", "The passengers have normal bodies and faces, even in the crowd.", "人群中的乘客身体和脸都正常"),
                ("structure", "The train keeps a rigid, straight body.", "列车保持笔直的刚性车身")]),
    dict(id="t19", camera="zoom_in", motion="medium", tags=dict(subject="objects", scene="macro", difficulty="hard"),
         en="Macro shot of an ice cube dropping into a tall glass of orange juice, splashing droplets, sinking briefly and "
            "then floating back up to the surface, while a slice of lemon rests on the rim of the glass. The camera "
            "slowly zooms in.",
         zh="微距镜头：一块冰块掉进一高杯橙汁里，溅起水滴，短暂下沉后又浮回液面；杯沿上卡着一片柠檬。镜头缓缓推近。",
         events=[("The ice cube drops into the juice", "冰块掉进橙汁"),
                 ("The ice cube floats back up to the surface", "冰块浮回液面")],
         items=[("content", "There is one ice cube, a tall glass, juice, and a lemon slice.", "有一块冰、一个高杯、果汁和一片柠檬"),
                ("attribute", "The juice is orange.", "果汁是橙色的"),
                ("attribute", "The ice cube is clear.", "冰块是透明的"),
                ("attribute", "The lemon slice is yellow.", "柠檬片是黄色的"),
                ("spatial", "The lemon slice sits on the rim of the glass.", "柠檬片卡在杯沿上"),
                ("spatial", "The ice cube ends up inside the glass, at the surface.", "冰块最后在杯子里、浮在液面"),
                ("physics", "When the ice cube enters the juice, droplets splash up and fall back.", "冰块入水时溅起水滴，水滴落回"),
                ("physics", "The juice stays inside the glass without its amount changing unexpectedly.", "果汁留在杯中，量没有凭空变化"),
                ("structure", "The glass keeps a rigid, unbroken shape.", "杯子保持完整刚性的形状"),
                ("structure", "The ice cube keeps a solid cube shape.", "冰块保持固体方块形状")]),
    dict(id="t20", camera="pan_left", motion="high", tags=dict(subject="human", scene="skate park", difficulty="hard"),
         en="A skateboarder in a black T-shirt rolls from right to left down a concrete ramp at a skate park, ollies over "
            "a small orange traffic cone, and lands cleanly, while graffiti covers the wall behind him. The camera pans "
            "left to follow.",
         zh="一个穿黑色 T 恤的滑板少年在滑板公园里从右往左滑下水泥坡道，做豚跳越过一个橙色小路锥，然后稳稳落地；他身后的墙上满是涂鸦。镜头向左摇跟拍。",
         events=[("The skateboarder rolls down the ramp", "滑手滑下坡道"),
                 ("He ollies over the cone", "他豚跳越过路锥"),
                 ("He lands back on the board", "他落回滑板上")],
         items=[("content", "There is one skateboarder, a skateboard, a ramp, a traffic cone, and a wall.", "有一个滑手、一块滑板、一个坡道、一个路锥和一面墙"),
                ("attribute", "The T-shirt is black.", "T 恤是黑色的"),
                ("attribute", "The traffic cone is orange.", "路锥是橙色的"),
                ("attribute", "The wall is covered with graffiti.", "墙上满是涂鸦"),
                ("spatial", "He moves from right to left in the frame.", "他在画面中从右往左移动"),
                ("spatial", "The graffiti wall is behind him.", "涂鸦墙在他身后"),
                ("physics", "When he ollies, the board leaves the ground and comes back down.", "豚跳时滑板离地，然后落下"),
                ("physics", "The board stays under his feet instead of floating away or merging with them.", "滑板一直在他脚下，没有飘走或和脚融在一起"),
                ("physics", "The cone stays in place unless it is hit.", "路锥没被碰到就不会移动"),
                ("structure", "The skateboarder shows no extra, missing, or merged arms or legs, and the joints bend naturally.", "滑手没有多出、缺少或粘连的手脚，关节弯曲自然"),
                ("structure", "The skateboard stays one intact board, without wheels or parts appearing, vanishing, or merging.", "滑板始终是一块完整的板，没有轮子或零件凭空出现、消失或粘连")]),
]

# ---------------------------------------------------------------- I2V
# image: a file in VBench-I2V's image suite (vbench2_beta_i2v/data/crop/<ratio>/<image>), type: its category there
I2V = [
    dict(id="i01", image="a little girl wearing a purple helmet riding a blue bike.jpg", type="single-human",
         camera="pan_right", motion="medium",
         en="The toddler in the purple helmet pushes off with both feet and rolls the light blue balance bike slowly to "
            "the right along the path, glancing down at the front wheel, while a few leaves fall from the hedge behind "
            "her. The camera pans right to follow her.",
         zh="戴紫色头盔的小孩用双脚蹬地，骑着浅蓝色平衡车沿小路慢慢向右滑行，低头看了看前轮，身后的树篱飘下几片叶子。镜头向右摇跟着她。",
         events=[("The child pushes off the ground with her feet", "小孩用脚蹬地"),
                 ("The bike rolls to the right", "平衡车向右滑行")],
         items=[("subject_fidelity", "The child keeps the same face, purple helmet, and gray knitted outfit as in the input image.", "小孩的脸、紫色头盔和灰色针织衣服与输入图一致"),
                ("subject_fidelity", "The balance bike keeps its light blue frame and white seat.", "平衡车保持浅蓝色车架和白色车座"),
                ("background_fidelity", "The green hedge and the paved path stay as in the input image.", "绿色树篱和路面与输入图一致"),
                ("text_change", "A few leaves fall from the hedge.", "树篱上飘下几片叶子"),
                ("physics", "When the bike rolls, its wheels rotate.", "平衡车滑行时车轮在转"),
                ("physics", "When leaves fall, they drift downward.", "叶子落下时向下飘"),
                ("structure", "The child shows no extra, missing, or merged arms or legs, and her feet touch the ground when pushing.", "小孩没有多出、缺少或粘连的手脚，蹬地时脚着地"),
                ("structure", "The bike's wheels stay round, without wheels appearing, vanishing, or merging.", "平衡车车轮保持圆形，没有车轮凭空出现、消失或粘连")]),
    dict(id="i02", image="a man swinging a tennis racquet at a tennis ball.jpg", type="single-human",
         camera="pan_right", motion="high",
         en="The player swings the racket forward, hits the tennis ball with a clean forehand, and the ball flies away to "
            "the right over the net; he then steps back into a ready stance. The camera pans right to follow the ball.",
         zh="球员向前挥拍，正手击中网球，球越过球网向右飞去；随后他退回准备姿势。镜头向右摇跟着球。",
         events=[("The racket hits the ball", "球拍击中网球"),
                 ("The player returns to a ready stance", "球员回到准备姿势")],
         items=[("subject_fidelity", "The player keeps the same face, printed yellow shirt, black shorts, and shoes as in the input image.", "球员的脸、带印字的黄色上衣、黑色短裤和球鞋与输入图一致"),
                ("background_fidelity", "The green backdrop, the net, and the court colors stay as in the input image.", "绿色幕布、球网和场地颜色与输入图一致"),
                ("text_change", "The ball flies away to the right, out of the frame or into the distance.", "网球向右飞走，飞出画面或飞向远处"),
                ("physics", "The ball changes direction only when the racket hits it.", "网球只有在被球拍击中时才改变方向"),
                ("physics", "There is only one ball at all times.", "始终只有一个网球"),
                ("structure", "The player's arms, legs, and the hand gripping the racket look natural.", "球员的手臂、腿和握拍的手自然"),
                ("structure", "The racket keeps its shape and stays in his hand.", "球拍形状不变，一直在他手里")]),
    dict(id="i03", image="a little boy jumping in the air over a puddle of water.jpg", type="single-human",
         camera="static", motion="high",
         en="The boy in the yellow raincoat lands with both boots in the puddle, sending muddy water splashing outward, "
            "then jumps again, while a gray cat runs across the alley behind him from left to right. The camera is static.",
         zh="穿黄色雨衣的男孩双脚落进水坑，泥水向四周溅开，然后又跳起来；他身后一只灰猫从左往右跑过小巷。镜头固定不动。",
         events=[("The boy lands in the puddle", "男孩落进水坑"),
                 ("The boy jumps again", "男孩再次跳起")],
         items=[("subject_fidelity", "The boy keeps the same face, yellow raincoat, shorts, and green boots as in the input image.", "男孩的脸、黄色雨衣、短裤和绿色雨靴与输入图一致"),
                ("background_fidelity", "The alley, the dumpsters, and the brick walls stay as in the input image.", "小巷、垃圾箱和砖墙与输入图一致"),
                ("text_change", "A gray cat appears and runs across the alley behind the boy.", "出现一只灰猫，从男孩身后跑过小巷"),
                ("text_change", "The cat moves from left to right.", "猫从左往右跑"),
                ("physics", "When the boots hit the puddle, water splashes outward and then falls back.", "雨靴踩进水坑时水向外溅开，然后落下"),
                ("physics", "When the boy jumps, he comes back down.", "男孩跳起后会落回地面"),
                ("structure", "The boy shows no extra, missing, or merged arms or legs.", "男孩没有多出、缺少或粘连的手脚"),
                ("structure", "The cat shows no extra, missing, or merged legs, and its body looks normal.", "猫没有多出、缺少或粘连的腿，身体正常")]),
    dict(id="i04", image="a man and a woman walking under an umbrella next to a brick wall.jpg", type="multiple-human",
         camera="pan_right", motion="medium",
         en="The two people keep walking to the right under the teal umbrella along the brick wall as light rain begins "
            "to fall, with raindrops streaking down and the pavement slowly darkening. The camera pans right to follow "
            "them.",
         zh="两个人撑着青绿色的伞沿着砖墙继续向右走，这时开始下小雨，雨丝落下，路面慢慢变湿变深。镜头向右摇跟着他们。",
         events=[("The two people walk to the right", "两人向右走")],
         items=[("subject_fidelity", "Both people keep the same clothing, backpack, and teal umbrella as in the input image.", "两人的衣着、背包和青绿色雨伞与输入图一致"),
                ("background_fidelity", "The brick wall and the small white flowers along it stay as in the input image.", "砖墙和墙边的白色小花与输入图一致"),
                ("text_change", "Raindrops are visibly falling.", "能看到雨滴落下"),
                ("text_change", "The pavement becomes darker or wet over time.", "路面随时间变湿变深"),
                ("physics", "When rain falls, the drops fall downward.", "下雨时雨滴向下落"),
                ("physics", "The umbrella stays above the two people as they walk.", "走路时伞一直在两人头顶"),
                ("structure", "Each person's legs alternate naturally while walking, without merging.", "两人走路时双腿自然交替，没有粘连"),
                ("structure", "The umbrella keeps its shape and handle.", "伞保持形状，伞柄完整")]),
    dict(id="i05", image="an older woman and a young girl are knitting together.jpg", type="multiple-human",
         camera="zoom_in", motion="low",
         en="The grandmother guides the girl's hands as they knit together; the girl pulls the pink yarn, both of them "
            "laugh, and a ball of pink yarn rolls off the sofa onto the floor. The camera slowly zooms in on their hands.",
         zh="奶奶握着女孩的手一起织毛线；女孩拉了一下粉色毛线，两人都笑了，一团粉色毛线球从沙发上滚到地上。镜头缓缓推近到她们的手。",
         events=[("The girl pulls the pink yarn", "女孩拉粉色毛线"),
                 ("They both laugh", "两人都笑了")],
         items=[("subject_fidelity", "The girl and the grandmother keep the same faces, hairstyles, and clothing as in the input image.", "女孩和奶奶的脸、发型和衣着与输入图一致"),
                ("background_fidelity", "The wicker sofa, the cushion, and the room behind them stay as in the input image.", "藤编沙发、靠垫和身后的房间与输入图一致"),
                ("text_change", "A ball of pink yarn rolls off the sofa onto the floor.", "一团粉色毛线球从沙发滚到地上"),
                ("physics", "When the yarn is pulled, it stretches and moves.", "毛线被拉动时会伸展移动"),
                ("physics", "When the yarn ball leaves the sofa, it falls downward and rolls instead of floating.", "毛线球离开沙发时向下掉并滚动，没有飘浮"),
                ("structure", "Their hands have no extra, missing, or fused fingers and hold the needles and the yarn naturally.", "两人的手没有多指、少指或手指粘连，拿针和毛线的姿势自然"),
                ("structure", "The knitting needles stay straight and intact.", "毛衣针保持笔直完整")]),
    dict(id="i06", image="a dog carrying a soccer ball in its mouth.jpg", type="animal", camera="static", motion="high",
         en="The dog drops the soccer ball, which bounces twice on the grass and rolls toward the camera, and then the "
            "dog chases after it. The camera is static.",
         zh="狗松口把足球放下，足球在草地上弹了两下，朝镜头方向滚来，然后狗追了上去。镜头固定不动。",
         events=[("The ball bounces on the grass", "球在草地上弹起"),
                 ("The dog chases the ball", "狗去追球")],
         items=[("subject_fidelity", "The dog keeps the same white and brindle coat pattern and face as in the input image.", "狗的白色和虎斑毛色花纹、面部与输入图一致"),
                ("subject_fidelity", "The ball keeps its blue and green pattern.", "足球保持蓝绿色花纹"),
                ("background_fidelity", "The grass field and the trees behind stay as in the input image.", "草地和后面的树与输入图一致"),
                ("text_change", "The ball leaves the dog's mouth.", "球离开狗嘴"),
                ("physics", "When the ball bounces, each bounce is lower than the previous one.", "球弹跳时一次比一次低"),
                ("physics", "When the ball rolls, it rolls along the ground instead of sliding or floating.", "球滚动时沿地面滚，没有滑行或飘浮"),
                ("structure", "The dog shows no extra, missing, or merged legs, tails, or heads in any frame.", "狗在任何一帧都没有多出、缺少或粘连的腿、尾巴或头"),
                ("structure", "The ball stays round.", "球始终是圆的")]),
    dict(id="i07", image="a red panda eating bamboo in a zoo.jpg", type="animal", camera="zoom_out", motion="medium",
         en="The red panda chews the bamboo leaves, then turns its head to the left and looks straight into the camera, "
            "while the released bamboo stalk sways back and forth. The camera slowly zooms out, revealing more of the "
            "green forest around it.",
         zh="小熊猫嚼着竹叶，然后把头转向左边，直视镜头；被松开的竹枝来回摇晃。镜头缓缓拉远，露出它周围更多的绿色树林。",
         events=[("The red panda chews the bamboo leaves", "小熊猫嚼竹叶"),
                 ("It turns its head and looks at the camera", "它转头看向镜头")],
         items=[("subject_fidelity", "The red panda keeps the same face markings, fur colors, and ears as in the input image.", "小熊猫的面部花纹、毛色和耳朵与输入图一致"),
                ("background_fidelity", "The blurred green background keeps its colors, and newly revealed areas fit with it.", "模糊的绿色背景颜色保持一致，新露出的区域与之协调"),
                ("text_change", "The bamboo stalk sways back and forth after the panda lets go.", "小熊猫松口后竹枝来回摇晃"),
                ("physics", "The bamboo leaves move and break in a plausible way while being chewed.", "咀嚼时竹叶的运动和断裂合理"),
                ("structure", "The red panda's face shows no extra, missing, or merged ears or eyes, and its mouth moves naturally.", "小熊猫脸上没有多出、缺少或粘连的耳朵或眼睛，嘴部动作自然")]),
    dict(id="i08", image="a seagull is flying towards a person's hand.jpg", type="animal", camera="static", motion="high",
         en="The seagull flaps its wings, swoops down, and snatches the bread from the person's open hand, then flies off "
            "to the left over the lake. The camera is static.",
         zh="海鸥扇动翅膀俯冲下来，从人摊开的手上叼走面包，然后向左飞过湖面。镜头固定不动。",
         events=[("The seagull swoops down to the hand", "海鸥俯冲到手边"),
                 ("It flies off to the left", "它向左飞走")],
         items=[("subject_fidelity", "The seagull keeps its white body, dark head, and red legs as in the input image.", "海鸥保持白色身体、深色头部和红色腿，与输入图一致"),
                ("subject_fidelity", "The hand and the orange sleeve look the same as in the input image.", "手和橙色袖子与输入图一致"),
                ("background_fidelity", "The lake, the far shore with trees, and the other birds on the water stay as in the input image.", "湖面、对岸树林和水上其他鸟与输入图一致"),
                ("text_change", "The bread is gone from the hand at the end.", "最后手里的面包没有了"),
                ("physics", "When the seagull flies, its wings flap.", "海鸥飞行时在扇动翅膀"),
                ("physics", "When the bread is taken, it moves with the seagull's beak, not on its own.", "面包被叼走时跟着鸟嘴移动，不会自己动"),
                ("structure", "The seagull shows no extra, missing, or merged wings or heads in any frame.", "海鸥在任何一帧都没有多出、缺少或粘连的翅膀或头"),
                ("structure", "The hand has no extra, missing, or fused fingers.", "手没有多指、少指或手指粘连")]),
    dict(id="i09", image="an alley way in an old european city.jpg", type="architecture", camera="tilt_up", motion="low",
         en="A woman in a red coat walks up the stone steps from the bottom of the frame into the alley, away from the "
            "camera, while the ivy leaves rustle in the breeze. The camera slowly tilts up toward the cloudy sky.",
         zh="一位穿红色大衣的女人从画面底部走上石阶，沿小巷背对镜头走远，常春藤的叶子在微风中沙沙晃动。镜头缓缓上摇，看向多云的天空。",
         events=[("The woman walks up the alley away from the camera", "女人沿小巷背对镜头走远")],
         items=[("subject_fidelity", "The stone buildings, the potted plants, and the ivy keep their appearance from the input image.", "石头房子、盆栽和常春藤与输入图一致"),
                ("background_fidelity", "The sky and the far end of the alley stay consistent with the input image.", "天空和小巷尽头与输入图一致"),
                ("text_change", "A woman in a red coat appears and walks into the alley.", "出现一位穿红色大衣的女人并走进小巷"),
                ("text_change", "Her coat is red.", "她的大衣是红色的"),
                ("physics", "When the woman walks up the steps, her feet step on them instead of gliding.", "女人上台阶时脚踩着台阶走，不是滑行"),
                ("physics", "The ivy leaves move gently in the breeze.", "常春藤叶子随微风轻轻晃动"),
                ("structure", "The woman's body and legs look natural as she walks.", "女人走路时身体和腿自然"),
                ("structure", "The buildings keep straight walls and windows.", "房子的墙和窗户保持笔直")]),
    dict(id="i10", image="the town of hallstatt is surrounded by mountains and water.jpg", type="architecture",
         camera="pan_left", motion="low",
         en="A small white ferry glides across the lake from right to left, leaving a V-shaped wake behind it, while "
            "smoke drifts from a chimney in the village. The camera slowly pans left.",
         zh="一艘白色小渡轮从右往左驶过湖面，身后留下 V 形尾迹，村里一根烟囱飘出烟。镜头缓缓向左摇。",
         events=[],
         items=[("subject_fidelity", "The village houses and the church spire keep their shapes and colors from the input image.", "村里的房子和教堂尖塔保持输入图中的形状和颜色"),
                ("background_fidelity", "The mountains and the lake keep their appearance from the input image.", "群山和湖面与输入图一致"),
                ("text_change", "A white ferry appears on the lake.", "湖上出现一艘白色渡轮"),
                ("text_change", "Smoke drifts from a chimney.", "有烟囱飘出烟"),
                ("text_change", "The ferry moves from right to left.", "渡轮从右往左行驶"),
                ("physics", "When the ferry moves, a V-shaped wake trails behind it.", "渡轮行驶时后面拖着 V 形尾迹"),
                ("physics", "Reflections in the water match the buildings and the boat.", "水中倒影与房子和船一致"),
                ("structure", "The ferry keeps a rigid boat shape.", "渡轮保持刚性船体形状"),
                ("structure", "The buildings do not warp or melt.", "房子没有扭曲或融化")]),
    dict(id="i11", image="two people in a canoe on a lake with mountains in the background.jpg", type="scenery",
         camera="zoom_in", motion="medium",
         en="The two people in the canoe paddle steadily toward the right of the frame, their paddles dipping in and out "
            "of the water and sending ripples across the mirror-like lake, while a white heron takes off from the water "
            "near the shore. The camera slowly zooms in.",
         zh="独木舟上的两个人稳稳地朝画面右边划去，桨叶一下下入水出水，在镜面般的湖上荡开涟漪；岸边的水面上一只白鹭飞起。镜头缓缓推近。",
         events=[("The two people paddle the canoe", "两人划独木舟")],
         items=[("subject_fidelity", "The canoe and the two people keep their shapes and colors from the input image.", "独木舟和两人的形状、颜色与输入图一致"),
                ("background_fidelity", "The karst mountains, the green trees, and the hut stay as in the input image.", "喀斯特山峰、绿树和小屋与输入图一致"),
                ("text_change", "A white heron appears and takes off from the water.", "出现一只白鹭从水面飞起"),
                ("text_change", "The canoe moves toward the right.", "独木舟向右移动"),
                ("physics", "When the paddles move, ripples spread from the canoe and the paddles.", "划桨时独木舟和桨周围荡开涟漪"),
                ("physics", "The reflection in the lake follows the mountains and the canoe.", "湖中倒影与山和船一致"),
                ("structure", "Neither paddler shows extra, missing, or merged arms.", "两个划桨的人都没有多出、缺少或粘连的手臂"),
                ("structure", "The heron shows no extra, missing, or merged wings, and its neck and head look normal.", "白鹭没有多出、缺少或粘连的翅膀，脖子和头正常")]),
    dict(id="i12", image="a group of hot air balloons flying over a valley.jpg", type="scenery", camera="tilt_down",
         motion="low",
         en="The hot air balloons rise slowly and drift to the right over the valley, and the burner of the nearest "
            "balloon flares with a bright orange flame. The camera slowly tilts down toward the valley floor.",
         zh="热气球缓缓上升，向右飘过山谷，离镜头最近的那只热气球的燃烧器喷出明亮的橙色火焰。镜头缓缓下摇，看向谷底。",
         events=[("The balloons rise slowly", "热气球缓缓上升")],
         items=[("subject_fidelity", "The balloons keep their striped patterns and colors from the input image.", "热气球保持输入图中的条纹图案和颜色"),
                ("background_fidelity", "The valley, the rock formations, and the road stay as in the input image.", "山谷、岩石地貌和道路与输入图一致"),
                ("text_change", "An orange flame flares from a balloon's burner.", "热气球燃烧器喷出橙色火焰"),
                ("text_change", "The balloons drift to the right.", "热气球向右飘"),
                ("physics", "The balloons move slowly and smoothly, like floating objects.", "热气球像漂浮物一样缓慢平稳地移动"),
                ("physics", "When the burner flares, the flame points upward into the balloon.", "燃烧器喷火时火焰向上喷进气球"),
                ("structure", "Each visible balloon keeps a round envelope with a basket below it.", "每个看得见的热气球都保持圆形球囊，下面挂着吊篮")]),
    dict(id="i13", image="A person is pouring water into a teacup.jpg", type="food", camera="static", motion="low",
         en="Hot water keeps pouring from the copper kettle into the white teacup, the tea leaves swirl, and the cup "
            "fills with amber tea until the pouring stops, while steam rises from the cup. The camera is static.",
         zh="热水不断从铜壶倒进白色茶杯，茶叶翻转，杯里慢慢变成琥珀色的茶，然后停止倒水；茶杯冒着热气。镜头固定不动。",
         events=[("Water pours into the teacup", "水倒进茶杯"),
                 ("The tea leaves swirl", "茶叶翻转"),
                 ("The pouring stops", "停止倒水")],
         items=[("subject_fidelity", "The white pitcher keeps its Chinese calligraphy characters as in the input image.", "白色茶海上的书法汉字与输入图一致"),
                ("subject_fidelity", "The kettle and the teacup keep their shapes and colors.", "水壶和茶杯保持形状和颜色"),
                ("background_fidelity", "The dark wooden table and the background stay as in the input image.", "深色木桌和背景与输入图一致"),
                ("text_change", "The tea in the cup turns amber.", "杯中的茶变成琥珀色"),
                ("text_change", "Steam rises from the cup.", "茶杯冒出热气"),
                ("physics", "When water pours, the stream falls continuously into the cup.", "倒水时水流连续落进杯中"),
                ("physics", "When liquid is poured, the level in the cup rises instead of staying the same or vanishing.",
                 "倒的时候杯中液面上升，没有不变或消失"),
                ("structure", "The kettle spout, the cup, and the pitcher keep rigid shapes.", "壶嘴、茶杯和茶海保持刚性形状")]),
    dict(id="i14", image="Chopsticks are picking up noodles from the bowl.jpg", type="food", camera="zoom_in",
         motion="low",
         en="The chopsticks lift the noodles higher out of the bowl, broth drips from the noodles back into the bowl, and "
            "then the noodles are lowered back into the soup. The camera slowly zooms in.",
         zh="筷子把面条从碗里夹得更高，汤汁从面条上滴回碗里，然后面条又被放回汤里。镜头缓缓推近。",
         events=[("The chopsticks lift the noodles higher", "筷子把面条夹高"),
                 ("The noodles are lowered back into the soup", "面条被放回汤里")],
         items=[("subject_fidelity", "The chopsticks, the noodles, and the bowl keep their look from the input image.", "筷子、面条和碗与输入图一致"),
                ("background_fidelity", "The soup with greens and the blurred wooden background stay as in the input image.", "汤里的青菜和模糊的木质背景与输入图一致"),
                ("text_change", "Drops of broth fall from the noodles.", "有汤汁从面条上滴下"),
                ("physics", "The noodles hang downward under gravity.", "面条受重力向下垂"),
                ("physics", "When broth drips, it falls downward, not upward.", "汤汁滴落时向下，不会往上"),
                ("structure", "The chopsticks stay two straight sticks, without a stick appearing, vanishing, bending, or merging.", "筷子始终是两根直的，没有凭空多出、消失、弯曲或粘连"),
                ("structure", "The bowl keeps a rigid round shape.", "碗保持刚性的圆形")]),
    dict(id="i15", image="a red and white tram traveling down a snowy street.jpg", type="transportation",
         camera="tilt_down", motion="medium",
         en="The red and white tram moves toward the camera along the snowy street with its headlights glowing, as heavy "
            "snow keeps falling and a pedestrian with a black umbrella crosses the street behind the tram from left to "
            "right. The camera slowly tilts down.",
         zh="红白相间的有轨电车亮着车灯，沿积雪的街道朝镜头驶来，大雪不停落下，一个撑黑伞的行人从电车后方由左向右穿过马路。镜头缓缓下摇。",
         events=[("The tram moves toward the camera", "电车朝镜头驶来")],
         items=[("subject_fidelity", "The tram keeps its red and white livery and front design from the input image.", "电车保持输入图中的红白涂装和车头样式"),
                ("background_fidelity", "The buildings, the shop signs, and the street lights stay as in the input image.", "楼房、店铺招牌和路灯与输入图一致"),
                ("background_fidelity", "The text on the signs stays readable and unchanged.", "招牌上的文字保持清晰且不变"),
                ("text_change", "A pedestrian with a black umbrella appears and crosses behind the tram.", "出现一个撑黑伞的行人，从电车后方穿过"),
                ("text_change", "The pedestrian moves from left to right.", "行人从左往右走"),
                ("physics", "The snow falls downward continuously.", "雪持续向下落"),
                ("physics", "The tram stays on its tracks.", "电车始终在轨道上"),
                ("structure", "The tram keeps a rigid body and does not bend.", "电车车身保持刚性，不弯曲"),
                ("structure", "The pedestrian's body looks natural.", "行人的身体自然")]),
    dict(id="i16", image="a blue fishing boat is navigating in the ocean next to a cruise ship.jpg", type="transportation",
         camera="pan_left", motion="medium",
         en="The blue fishing boat sails slowly to the left across the golden sea, gently rocking on the waves, while the "
            "seagulls circle around it and one of them dives into the water. The cruise ship in the background stays in "
            "place. The camera pans left to follow the boat.",
         zh="蓝色渔船在金色的海面上缓缓向左航行，随波轻轻摇晃，海鸥在它周围盘旋，其中一只扎进水里。背景里的游轮停在原地。镜头向左摇跟着渔船。",
         events=[("The fishing boat sails to the left", "渔船向左航行")],
         items=[("subject_fidelity", "The fishing boat keeps its blue hull, white cabin, and name lettering from the input image.", "渔船保持输入图中的蓝色船身、白色船舱和船名字样"),
                ("background_fidelity", "The cruise ship, the golden sky, and the distant coast stay as in the input image.", "游轮、金色天空和远处海岸与输入图一致"),
                ("text_change", "A seagull dives into the water.", "一只海鸥扎进水里"),
                ("physics", "The boat rocks gently with the waves and leaves a wake.", "渔船随波轻摇，并留下尾迹"),
                ("physics", "When a seagull dives into the water, it makes a splash.", "海鸥扎进水里时溅起水花"),
                ("structure", "The boat keeps a rigid hull and mast.", "渔船船体和桅杆保持刚性"),
                ("structure", "No seagull shows extra, missing, or merged wings.", "海鸥没有多出、缺少或粘连的翅膀")]),
    dict(id="i17", image="a dandelion blowing in the wind.jpg", type="plant", camera="zoom_out", motion="medium",
         en="A gust of wind blows across the dandelion and more seeds detach from the seed head, floating up and to the "
            "right into the blue sky, while the stem bends and springs back. The camera slowly zooms out.",
         zh="一阵风吹过蒲公英，更多种子从绒球上脱落，向右上方飘进蓝天，花茎被吹弯后又弹回来。镜头缓缓拉远。",
         events=[("The stem bends and springs back", "花茎弯下后弹回")],
         items=[("subject_fidelity", "At the start, the dandelion seed head and stem look the same as in the input image.", "开始时蒲公英绒球和花茎与输入图一致"),
                ("background_fidelity", "The blue sky with thin clouds stays as in the input image.", "带薄云的蓝天与输入图一致"),
                ("text_change", "More seeds leave the seed head, so it becomes thinner.", "更多种子离开绒球，绒球变稀"),
                ("physics", "When seeds detach, they drift with the wind toward the upper right.", "种子脱落后随风向右上方飘"),
                ("physics", "Detached seeds float slowly instead of falling straight down.", "脱落的种子缓缓飘浮，不会直直掉下"),
                ("structure", "The seeds keep their parachute shape, a stalk with a fluffy top.", "种子保持降落伞形状（细柄加绒毛）"),
                ("structure", "There is one stem with one seed head.", "始终是一根花茎一个绒球")]),
    dict(id="i18", image="a living room with a christmas tree and a rocking chair.jpg", type="indoor",
         camera="pan_right", motion="low",
         en="The empty rocking chair starts rocking gently back and forth, the Christmas tree lights begin to twinkle, "
            "and a fire is lit in the fireplace with flames dancing. The camera slowly pans right across the room.",
         zh="空着的摇椅开始轻轻前后摇动，圣诞树上的彩灯开始闪烁，壁炉里燃起了火，火苗跳动。镜头缓缓向右摇过房间。",
         events=[("The rocking chair rocks back and forth", "摇椅前后摇动")],
         items=[("subject_fidelity", "The Christmas tree, its ornaments, and the red rocking chair keep their look from the input image.", "圣诞树、上面的装饰和红色摇椅与输入图一致"),
                ("background_fidelity", "The bookshelf, the windows, the fireplace wall, and the TV stay as in the input image.", "书架、窗户、壁炉墙和电视与输入图一致"),
                ("text_change", "Flames appear in the fireplace.", "壁炉里出现火焰"),
                ("text_change", "The tree lights twinkle.", "圣诞树彩灯闪烁"),
                ("physics", "When the rocking chair rocks, it stays in place on its runners.", "摇椅摇动时靠弧形底座在原地摇"),
                ("physics", "When there are flames, they move upward inside the fireplace.", "有火焰时，火焰在壁炉里向上跳动"),
                ("structure", "The rocking chair keeps its legs, runners, and back intact.", "摇椅的腿、弧形底座和靠背保持完整"),
                ("structure", "The furniture keeps straight lines and rigid shapes.", "家具保持直线和刚性形状")]),
    dict(id="i19", image="a snowman wearing a santa hat and scarf.jpg", type="other", camera="static", motion="low",
         en="Snow starts falling around the snowman, its red scarf flutters in the wind, and a small robin flies in and "
            "lands on top of its Santa hat. The camera is static.",
         zh="雪人周围开始下雪，它的红围巾在风中飘动，一只小知更鸟飞过来，落在它的圣诞帽顶上。镜头固定不动。",
         events=[("The robin lands on top of the Santa hat", "知更鸟落在圣诞帽顶上")],
         items=[("subject_fidelity", "The snowman keeps its face, buttons, Santa hat, scarf, and twig arms from the input image.", "雪人的脸、纽扣、圣诞帽、围巾和树枝手臂与输入图一致"),
                ("background_fidelity", "The gray trees and the snowy ground stay as in the input image.", "灰色树林和雪地与输入图一致"),
                ("text_change", "Falling snow appears.", "出现飘落的雪"),
                ("text_change", "A small bird appears in the scene.", "画面里出现一只小鸟"),
                ("physics", "When snow falls, the flakes fall downward.", "下雪时雪花向下落"),
                ("physics", "The scarf moves with the wind while staying attached to the snowman.", "围巾随风飘动，但一直系在雪人身上"),
                ("physics", "When the bird lands, it rests on the hat instead of sinking into it.", "小鸟落下时停在帽子上，没有陷进去"),
                ("structure", "The robin shows no extra, missing, or merged wings, and its beak and body look normal.", "知更鸟没有多出、缺少或粘连的翅膀，喙和身体正常"),
                ("structure", "The snowman keeps its two round body parts.", "雪人始终是两个圆形身体部分")]),
    dict(id="i20", image="a blue and white smoke is swirly in the dark.jpg", type="abstract", camera="tilt_up",
         motion="medium",
         en="The blue and white smoke curls and rises slowly upward, the swirls stretching thin and dissolving into the "
            "darkness, while a new thin wisp drifts in from the bottom left. The camera slowly tilts up, following the "
            "smoke.",
         zh="蓝白色的烟缓缓卷曲上升，烟圈被拉细，消散在黑暗中，同时一缕新的细烟从左下方飘进来。镜头缓缓上摇，跟着烟走。",
         events=[("The smoke rises", "烟上升")],
         items=[("subject_fidelity", "The smoke keeps the blue and white colors of the input image.", "烟保持输入图中的蓝白颜色"),
                ("background_fidelity", "The background stays black.", "背景保持黑色"),
                ("text_change", "A new thin wisp of smoke appears from the bottom left.", "左下方出现一缕新的细烟"),
                ("physics", "When the smoke rises, it gradually spreads and fades.", "烟上升时逐渐扩散变淡"),
                ("physics", "The smoke moves like a fluid, without rigid or jerky motion.", "烟的运动是流体式的，没有僵硬或跳跃")]),
]


# ---------------------------------------------------------------- build
def expand(spec, suite):
    """One prompt entry with its full item list (generic + prompt-specific + events + camera)."""
    pid = spec["id"]
    items = []

    def add(dim, en, zh, kind="judge", **extra):
        items.append({"id": f"{pid}.{len(items) + 1:02d}", "dim": dim, "kind": kind, "q": en, "zh": zh, **extra})

    for dim, en, zh in GENERIC:
        add(dim, en, zh, source="generic")
    add(*MOTION_LEVEL[spec["motion"]], source="generic")
    if suite == "i2v":
        for dim, en, zh in GENERIC_I2V:
            add(dim, en, zh, source="generic")
    for dim, en, zh, *extra in spec["items"]:
        if extra and "count" in extra[0]:
            add(dim, f"How many {en} are visible?", zh, kind="count", target=en, expected=extra[0]["count"],
                source="prompt")
        else:
            add(dim, en, zh, source="prompt")
    for en, zh in spec["events"]:
        add("action", en, zh, kind="event", source="prompt")
    ordered = spec.get("ordered", True) and len(spec["events"]) > 1
    if ordered:
        add("action", "The events happen in the stated order.", "事件按描述的先后顺序发生", kind="order", source="prompt")
    style = spec.get("style")
    if style:
        add("camera_style", f"The whole video is rendered in a {style[0]} style.", f"整段视频都是{style[1]}风格",
            source="prompt")
    cam = spec["camera"]
    add("camera_style", f"The camera {CAMERA_EN[cam]}.", f"镜头{CAMERA_ZH[cam]}", kind="camera", camera=cam,
        source="tool")
    dims = DIMS_T2V if suite == "t2v" else DIMS_I2V
    used = [d for d in dims if any(i["dim"] == d for i in items)]
    e = {"id": pid, "prompt_en": spec["en"], "prompt_zh": spec["zh"], "dimension": used, "camera": cam,
         "style": style[0] if style else None, "motion_level": spec["motion"], "events_ordered": ordered,
         "items": items}
    if suite == "t2v":
        e["tags"] = spec["tags"]
    else:
        e["image_name"] = spec["image"]
        e["image_type"] = spec["type"]
    return e


def coverage(entries, dims):
    per_dim = collections.Counter(d for e in entries for d in e["dimension"])
    problems = []
    for e in entries:
        if len(e["dimension"]) < MIN_DIMS_PER_PROMPT:
            problems.append(f"{e['id']} covers only {len(e['dimension'])} dimensions")
        unknown = {i["dim"] for i in e["items"]} - set(dims)
        if any(i["kind"] == "count" and not isinstance(i.get("expected"), int) for i in e["items"]):
            problems.append(f"{e['id']} has a count item without an expected number")
        if unknown:
            problems.append(f"{e['id']} has items in unknown dimensions {sorted(unknown)}")
    for d in dims:
        if per_dim[d] < MIN_PROMPTS_PER_DIM:
            problems.append(f"dimension {d} has only {per_dim[d]} prompts")
    ids = [e["id"] for e in entries]
    if len(set(ids)) != len(ids):
        problems.append("duplicate ids")
    return per_dim, problems


KIND_ZH = {"judge": "", "event": "（事件，判断出现在第几帧）", "order": "（由事件帧号推出）", "camera": "（工具测量）",
           "count": "（judge 报数量，由程序比较）"}


def review_md(sets):
    lines = ["# 核心题库 v1 / v2：题目审阅表", "",
             f"v2 和 v1 只差一句：每条提示词末尾加上「{ONE_SHOT[1]}」（英文 “{ONE_SHOT[0]}”），检查表完全相同。"
             "原因：可灵 4.0 默认智能分镜，会自己切到特写，而每道题的通用检查项都要求不切镜头（LOGBOOK 2026-11-30）。"
             "judge 看到的仍是 v1 的提示词（不含这一句），免得「不切镜头」影响它对切镜检查项的判断。"
             "v1 和 v2 的分数不能当作模型分数互相比较。", "",
             "由 `make_core.py` 生成，不要手改。每道题都带一份是/否检查表，每一项只属于一个维度。"
             "「通用」项每道题都有，写在最前面一次，下面各题只列本题特有的项。"
             "「……时」开头的物理项是条件项：那个情况在视频里没出现就算通过（是否出现由动作与事件或文本要求的变化单独检查）。", "",
             "## 维度", "", "| 维度 | 合并自 | 适用 |", "|---|---|---|"]
    for d in DIMS_T2V + [x for x in DIMS_I2V if x not in DIMS_T2V]:
        where = "两套共用" if d in DIMS_T2V and d in DIMS_I2V else ("只 T2V" if d in DIMS_T2V else "只 I2V")
        lines.append(f"| {DIM_ZH[d]} `{d}` | {DIM_FROM[d]} | {where} |")
    lines += ["", "## 通用检查项（每道题都有）", "", "| 维度 | 检查项 |", "|---|---|"]
    for dim, _, zh in GENERIC:
        lines.append(f"| {DIM_ZH[dim]} | {zh} |")
    for lvl, (dim, _, zh) in MOTION_LEVEL.items():
        lines.append(f"| {DIM_ZH[dim]} | 运动幅度 {lvl}：{zh} |")
    for dim, _, zh in GENERIC_I2V:
        lines.append(f"| {DIM_ZH[dim]} | 只 I2V：{zh} |")
    lines.append("| 镜头与风格 | 镜头运动由工具测量（VBench-I2V 的 CoTracker 镜头分类 + 全局运动拟合），不问 judge |")
    for suite, entries, dims in sets:
        per_dim, _ = coverage(entries, dims)
        lines += ["", f"## {'T2V' if suite == 't2v' else 'I2V'}：{len(entries)} 题", "",
                  "| 维度 | 覆盖题数 |", "|---|---|"]
        for d in dims:
            lines.append(f"| {DIM_ZH[d]} | {per_dim[d]} |")
        for e in entries:
            head = f"### {e['id']}"
            meta = [f"镜头：{CAMERA_ZH[e['camera']]}", f"运动幅度：{e['motion_level']}"]
            if e.get("style"):
                meta.append(f"风格：{e['style']}")
            if suite == "t2v":
                meta.append(f"难度：{e['tags']['difficulty']}")
            else:
                meta.append(f"输入图：`{e['image_name']}`（{e['image_type']}）")
            lines += ["", head, "", f"**{e['prompt_zh']}**", "", f"> {e['prompt_en']}", "", " · ".join(meta), "",
                      "| 维度 | 检查项 |", "|---|---|"]
            for d in dims:
                for i in e["items"]:
                    if i["dim"] == d and i["source"] != "generic":
                        lines.append(f"| {DIM_ZH[d]} | {i['zh']}{KIND_ZH[i['kind']]} |")
    return "\n".join(lines) + "\n"


ONE_SHOT = ("One continuous shot, no cuts.", "一镜到底，不切换镜头。")  # appended to every v2 prompt


def v2(entries):
    """The judge keeps seeing the v1 text (judge_prompt_en): "no cuts" in its context could lean its answer to the
    "no cut" item, and v1 and v2 runs then differ only in the videos."""
    return [{**e, "prompt_en": f"{e['prompt_en']} {ONE_SHOT[0]}", "prompt_zh": e["prompt_zh"] + ONE_SHOT[1],
             "judge_prompt_en": e["prompt_en"]} for e in entries]


def build():
    t2v = [expand(s, "t2v") for s in T2V]
    i2v = [expand(s, "i2v") for s in I2V]
    out = {}
    for name, entries, dims in (("core_t2v_v1.json", t2v, DIMS_T2V), ("core_i2v_v1.json", i2v, DIMS_I2V),
                                ("core_t2v_v2.json", v2(t2v), DIMS_T2V), ("core_i2v_v2.json", v2(i2v), DIMS_I2V)):
        _, problems = coverage(entries, dims)
        if problems:
            sys.exit(f"{name}: " + "; ".join(problems))
        out[name] = json.dumps(entries, ensure_ascii=False, indent=1) + "\n"
    out["core_v1_review.md"] = review_md([("t2v", t2v, DIMS_T2V), ("i2v", i2v, DIMS_I2V)])
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    files = build()
    stale = []
    for name, text in files.items():
        path = os.path.join(HERE, name)
        if a.check:
            if not os.path.exists(path) or open(path, encoding="utf-8").read() != text:
                stale.append(name)
        else:
            open(path, "w", encoding="utf-8").write(text)
    if stale:
        sys.exit(f"out of date: {', '.join(stale)} (run python make_core.py)")
    if not a.check:
        print("wrote " + ", ".join(files))
