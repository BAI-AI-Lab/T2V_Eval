"""Build a composite VBench prompt list: few prompts, each scored on many dimensions (#39).

VBench's own list has 944 prompts and each counts for 1.4 dimensions on average, so cutting it to 100 prompts leaves
6-9 prompts per dimension. Here every prompt is built from a structured spec and counts for 7-13 dimensions, so a
100-prompt list gives most dimensions 40-100 prompts.

Prompt types (counts are parameters; defaults 40 / 30 / 20 / 10):
- color:   "a red chair on the left of a couch in a bedroom, pan left"
           object_class, multiple_objects, color, spatial_relationship, scene, temporal_style + quality
- style:   "a chair on the left of a couch in a bedroom, watercolor painting, zoom in"
           same without color, plus appearance_style
- action:  "A person is riding a bike, tilt up"            human_action, temporal_style + quality
- static:  "In a still frame, a red vase in an art gallery" temporal_flickering, object_class, color, scene + still-image quality
All prompts also count for overall_consistency. Quality = subject/background consistency, aesthetic and imaging
quality, plus motion smoothness and dynamic degree for the non-static ones.

Every label comes from VBench's own vocabularies (COCO object classes, VBench colors, spatial relations, scenes,
appearance styles, temporal-style suffixes, Kinetics actions), so its detectors and classifiers know them. The
auxiliary_info is written from the spec, never parsed back from the text. Objects and scenes are paired within
hand-made groups (street / home / kitchen / animals) so prompts stay plausible, and "on the top of" / "on the bottom of"
only use a support object (table, bench, ...) as the second object.

Color and style never share a prompt: non-photographic styles (black and white, pixel art, ...) wash out the color
GRiT has to read, so color prompts are photographic and style prompts carry no color.

  python make_composite.py --out composite_v1.json [--seed 0] [--color 40 --style 30 --action 20 --static 10]
  python make_composite.py --out composite_v1_atomic.json --atomic   # single-aspect twins of 20 prompts (see below)

--atomic writes, for the first --pilot prompts of each type, the single-aspect prompts in VBench's own wording
("a red chair", "a chair on the left of a couch, front view", "bedroom", ...), to measure how much composition
shifts each dimension's score.
"""
import argparse
import collections
import json
import random

COLORS = ["red", "orange", "yellow", "green", "blue", "purple", "pink", "black", "white"]
RELATIONS = ["on the left of", "on the right of", "on the top of", "on the bottom of"]
STYLES = ["Van Gogh style", "oil painting", "by Hokusai, in the style of Ukiyo", "black and white", "pixel art",
          "in cyberpunk style", "animated style", "watercolor painting", "surrealism style"]
CAMERA = ["in super slow motion", "zoom in", "zoom out", "pan left", "pan right", "tilt up", "tilt down",
          "with an intense shaking effect", "featuring a steady and smooth perspective", "racking focus"]
QUALITY_MOVING = ["subject_consistency", "background_consistency", "motion_smoothness", "dynamic_degree",
                  "aesthetic_quality", "imaging_quality"]
QUALITY_STILL = ["subject_consistency", "background_consistency", "aesthetic_quality", "imaging_quality"]

# COCO classes (VBench object_class) that come in any color: the first object of a color prompt
COLORABLE = {"bicycle", "car", "motorcycle", "bus", "truck", "boat", "umbrella", "backpack", "handbag", "suitcase",
             "chair", "couch", "bed", "vase", "cup", "bowl", "bottle", "clock", "teddy bear", "kite", "skateboard",
             "surfboard", "laptop", "book", "toaster", "bench", "wine glass", "cell phone", "frisbee"}
# "on the top of" / "on the bottom of" pair a small object with something it can sit on / be under
SMALL = {"cup", "bowl", "bottle", "wine glass", "vase", "book", "laptop", "cell phone", "clock", "teddy bear",
         "handbag", "backpack", "potted plant", "toaster", "apple", "banana", "orange", "cake", "donut", "pizza",
         "sandwich", "cat", "dog", "bird", "kite", "frisbee", "skateboard", "umbrella"}
ON_TOP_OF = {"dining table", "bench", "bed", "couch", "chair", "car", "suitcase", "truck"}
UNDER = {"dining table", "bench", "chair", "bed", "umbrella"}
GROUPS = {
    "street": {
        "objects": ["bicycle", "car", "motorcycle", "bus", "truck", "traffic light", "fire hydrant", "stop sign",
                    "bench", "umbrella", "backpack", "suitcase", "skateboard", "dog", "parking meter"],
        "scenes": ["street", "downtown", "crosswalk", "parking lot", "gas station", "driveway", "alley", "campus"]},
    "home": {
        "objects": ["chair", "couch", "bed", "dining table", "tv", "laptop", "book", "clock", "vase", "potted plant",
                    "teddy bear", "cup", "cat", "dog", "handbag", "cell phone", "umbrella"],
        "scenes": ["bedroom", "office", "indoor library", "classroom", "nursery", "art gallery", "corridor",
                   "basement"]},
    "kitchen": {
        "objects": ["cup", "bowl", "bottle", "wine glass", "apple", "banana", "orange", "cake", "donut", "pizza",
                    "sandwich", "microwave", "toaster", "refrigerator", "dining table", "vase"],
        "scenes": ["kitchen", "restaurant", "cafeteria", "bakery shop", "food court", "bar"]},
    "farm": {
        "objects": ["dog", "horse", "sheep", "cow", "bird", "cat", "bench", "bicycle", "umbrella", "kite", "frisbee",
                    "truck"],
        "scenes": ["farm", "barn", "forest road", "valley", "mountain", "golf course", "beach", "campsite"]},
}
# how each scene reads after the object phrase; VBench's own scene prompts are just the bare name
SCENE_PHRASE = {"street": "on a street", "downtown": "downtown", "crosswalk": "at a crosswalk",
                "gas station": "at a gas station", "driveway": "on a driveway", "campus": "on a campus",
                "farm": "on a farm", "forest road": "on a forest road", "mountain": "on a mountain",
                "golf course": "on a golf course", "beach": "on a beach", "campsite": "at a campsite"}
# Kinetics labels from VBench's human_action list, without the ones that read badly in a sentence ("(not cat)")
ACTIONS = [
    "riding a bike", "marching", "roller skating", "clapping", "drawing", "eating watermelon", "playing harp",
    "riding scooter", "sweeping floor", "skateboarding", "dunking basketball", "playing flute", "stretching leg",
    "tying tie", "skydiving", "playing piano", "canoeing or kayaking", "digging", "clay pottery making",
    "shooting basketball", "push up", "playing trumpet", "flying kite", "shuffling cards", "folding clothes",
    "tai chi", "squat", "throwing axe", "planting trees", "rock climbing", "hula hooping", "writing", "pushing cart",
    "cleaning windows", "cutting watermelon", "washing hands", "ironing", "jogging", "making bed", "washing dishes",
    "grooming dog", "knitting", "reading book", "brushing teeth", "driving car", "sword fighting", "doing aerobics",
    "strumming guitar", "archery", "playing chess", "using computer", "arranging flowers", "ice skating",
    "dancing ballet", "running on treadmill", "barbequing", "peeling apples", "milking cow", "making snowman", "sailing",
]
# how a Kinetics label reads in "A person is ..."; the label itself goes into auxiliary_info unchanged
ACTION_PHRASE = {
    "eating watermelon": "eating a watermelon", "riding scooter": "riding a scooter", "stretching leg": "stretching a leg",
    "tying tie": "tying a tie", "canoeing or kayaking": "kayaking", "clay pottery making": "making clay pottery",
    "push up": "doing push ups", "flying kite": "flying a kite", "tai chi": "practicing tai chi",
    "squat": "doing squats", "throwing axe": "throwing an axe", "pushing cart": "pushing a cart",
    "cutting watermelon": "cutting a watermelon", "making bed": "making the bed", "grooming dog": "grooming a dog",
    "reading book": "reading a book", "driving car": "driving a car", "using computer": "using a computer",
    "running on treadmill": "running on a treadmill", "milking cow": "milking a cow",
    "making snowman": "making a snowman", "playing chess": "playing chess", "barbequing": "barbecuing",
}


def scene_phrase(scene):
    return SCENE_PHRASE.get(scene, f"in {article(scene)} {scene}")


def article(word):
    return "an" if word[0] in "aeiou" else "a"


def cycle(rng, items, n):
    """n items, each used as evenly as possible, in random order."""
    out = []
    while len(out) < n:
        block = list(items)
        rng.shuffle(block)
        out += block
    return out[:n]


class Picker:
    """Least-used-first choice, so objects and scenes spread over the list instead of clustering."""

    def __init__(self, rng):
        self.rng, self.used = rng, collections.Counter()

    def pick(self, options):
        options = list(options)
        low = min(self.used[o] for o in options)
        choice = self.rng.choice([o for o in options if self.used[o] == low])
        self.used[choice] += 1
        return choice


def pair(rng, picker, group, relation, colored):
    objs = GROUPS[group]["objects"]
    stacked = relation in ("on the top of", "on the bottom of")
    firsts = [o for o in objs if (o in COLORABLE or not colored) and (o in SMALL or not stacked)]
    seconds = [o for o in objs if o in (ON_TOP_OF if relation == "on the top of" else UNDER)] if stacked else objs
    for _ in range(100):
        a = picker.pick(firsts)
        bs = [b for b in seconds if b != a]
        if bs:
            return a, picker.pick(bs)
    raise ValueError(f"no object pair for {group} / {relation}")


def composite_entry(kind, a, b, relation, scene, camera, color=None, style=None):
    first = f"{color} {a}" if color else a
    text = f"{article(first)} {first} {relation} {article(b)} {b} {scene_phrase(scene)}"
    if style:
        text += f", {style}"
    text += f", {camera}"
    dims = ["object_class", "multiple_objects", "spatial_relationship", "scene", "temporal_style",
            "overall_consistency"] + QUALITY_MOVING
    aux = {"object_class": {"object": a}, "multiple_objects": {"object": f"{a} and {b}"},
           "spatial_relationship": {"spatial_relationship": {"object_a": a, "object_b": b, "relationship": relation}},
           "scene": {"scene": {"scene": scene}}}
    if color:
        dims.insert(2, "color")
        aux["color"] = {"color": color, "object": a}  # the object key needs vbench/PATCHES_COMPOSITE.diff
    if style:
        dims.insert(5, "appearance_style")
        aux["appearance_style"] = {"appearance_style": style}
    spec = {"type": kind, "object_a": a, "object_b": b, "relationship": relation, "scene": scene, "camera": camera,
            "color": color, "style": style}
    return {"prompt_en": text, "dimension": dims, "auxiliary_info": aux, "spec": spec}


def build(seed=0, n_color=40, n_style=30, n_action=20, n_static=10):
    rng = random.Random(seed)
    picker = Picker(rng)
    entries = []
    groups = list(GROUPS)
    n_comp = n_color + n_style
    rels, cams = cycle(rng, RELATIONS, n_comp), cycle(rng, CAMERA, n_comp + n_action)
    grp = cycle(rng, groups, n_comp)
    colors, styles = cycle(rng, COLORS, n_color + n_static), cycle(rng, STYLES, n_style)
    scene_pick = Picker(rng)
    for i in range(n_comp):
        colored = i < n_color
        a, b = pair(rng, picker, grp[i], rels[i], colored)
        scene = scene_pick.pick(GROUPS[grp[i]]["scenes"])
        entries.append(composite_entry("color" if colored else "style", a, b, rels[i], scene, cams[i],
                                       color=colors[i] if colored else None,
                                       style=None if colored else styles[i - n_color]))
    for i, action in enumerate(rng.sample(ACTIONS, n_action)):
        entries.append({"prompt_en": f"A person is {ACTION_PHRASE.get(action, action)}, {cams[n_comp + i]}",
                        "dimension": ["human_action", "temporal_style", "overall_consistency"] + QUALITY_MOVING,
                        "auxiliary_info": {"human_action": {"action": action}},  # read by PATCHES_COMPOSITE.diff
                        "spec": {"type": "action", "action": action, "camera": cams[n_comp + i]}})
    sgroups = cycle(rng, ["home", "kitchen", "home", "street", "kitchen"], n_static)
    for i in range(n_static):
        g = GROUPS[sgroups[i]]
        obj = picker.pick([o for o in g["objects"] if o in COLORABLE and o in SMALL])
        scene, color = scene_pick.pick(g["scenes"]), colors[n_color + i]
        entries.append({"prompt_en": f"In a still frame, {article(color)} {color} {obj} {scene_phrase(scene)}",
                        "dimension": ["temporal_flickering", "object_class", "color", "scene", "overall_consistency"]
                        + QUALITY_STILL,
                        "auxiliary_info": {"object_class": {"object": obj}, "color": {"color": color, "object": obj},
                                           "scene": {"scene": {"scene": scene}}},
                        "spec": {"type": "static", "object_a": obj, "color": color, "scene": scene}})
    for k, e in enumerate(entries):
        e["id"] = f"c{k + 1:03d}"
    return entries


def atomic(entries, pilot=5):
    """Single-aspect twins of the first `pilot` prompts of each type, in VBench's own wording."""
    out, seen, taken = [], set(), collections.Counter()

    def add(text, dims, aux, source):
        if text in seen:
            return
        seen.add(text)
        e = {"prompt_en": text, "dimension": dims, "spec": {"type": "atomic", "source": source}}
        if aux:
            e["auxiliary_info"] = aux
        out.append(e)

    for e in entries:
        s = e["spec"]
        if taken[s["type"]] >= pilot:
            continue
        taken[s["type"]] += 1
        src = e["id"]
        if s["type"] in ("color", "style"):
            a, b = s["object_a"], s["object_b"]
            add(f"{article(a)} {a}", ["object_class"], {"object_class": {"object": a}}, src)
            add(f"{article(a)} {a} and {article(b)} {b}", ["multiple_objects"],
                {"multiple_objects": {"object": f"{a} and {b}"}}, src)
            add(f"{article(a)} {a} {s['relationship']} {article(b)} {b}, front view", ["spatial_relationship"],
                {"spatial_relationship": {"spatial_relationship": {"object_a": a, "object_b": b,
                                                                   "relationship": s["relationship"]}}}, src)
            add(s["scene"], ["scene"], {"scene": {"scene": {"scene": s["scene"]}}}, src)
            if s["color"]:
                add(f"{article(s['color'])} {s['color']} {a}", ["color"], {"color": {"color": s["color"]}}, src)
            if s["style"]:
                add(f"{article(a)} {a} in {article(s['scene'])} {s['scene']}, {s['style']}", ["appearance_style"],
                    {"appearance_style": {"appearance_style": s["style"]}}, src)
        elif s["type"] == "action":
            add(f"A person is {s['action']}", ["human_action"], None, src)
        elif s["type"] == "static":
            add(f"In a still frame, {article(s['object_a'])} {s['object_a']}", ["temporal_flickering"], None, src)
    for k, e in enumerate(out):
        e["id"] = f"a{k + 1:03d}"
    return out


def per_dim(entries):
    return collections.Counter(d for e in entries for d in e["dimension"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--color", type=int, default=40)
    ap.add_argument("--style", type=int, default=30)
    ap.add_argument("--action", type=int, default=20)
    ap.add_argument("--static", type=int, default=10)
    ap.add_argument("--atomic", action="store_true", help="write the single-aspect twins instead")
    ap.add_argument("--pilot", type=int, default=5, help="with --atomic: how many prompts of each type (5 x 4 types = 20)")
    a = ap.parse_args()
    entries = build(a.seed, a.color, a.style, a.action, a.static)
    if a.atomic:
        entries = atomic(entries, a.pilot)
    json.dump(entries, open(a.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"{len(entries)} prompts -> {a.out}")
    for d, n in sorted(per_dim(entries).items(), key=lambda x: -x[1]):
        print(f"  {d:24s} {n}")


if __name__ == "__main__":
    main()
