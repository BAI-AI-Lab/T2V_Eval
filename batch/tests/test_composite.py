"""Checks for datasets/make_composite.py and the committed composite_v1.json (no GPU, no VBench install).
Run: python batch/tests/test_composite.py"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "datasets"))
sys.path.insert(0, os.path.join(HERE, ".."))
import make_composite as mc  # noqa: E402
import suites  # noqa: E402

# VBench's own label vocabularies, extracted from VBench_full_info.json (fd18b3d)
V = json.load(open(os.path.join(HERE, "vbench_vocab.json")))
MIN_PER_DIM = {"object_class": 60, "multiple_objects": 60, "spatial_relationship": 60, "scene": 60, "color": 40,
               "appearance_style": 25, "human_action": 15, "temporal_flickering": 8, "temporal_style": 80,
               "overall_consistency": 100, "subject_consistency": 100, "imaging_quality": 100}


def check(entries):
    assert len(entries) == 100
    texts = [e["prompt_en"] for e in entries]
    assert len(set(texts)) == len(texts), "duplicate prompts"
    for t in texts:
        # file names are "<prompt>-<i>.mp4" and VBench splits them on "-"; ViCLIP/CLIP read at most 77 tokens
        assert not set(t) & set("-/:?*\"<>|\\"), t
        assert len(t.split()) <= 30, t
    n = mc.per_dim(entries)
    for d, low in MIN_PER_DIM.items():
        assert n[d] >= low, (d, n[d])
    assert set(n) == set(suites.T2V_DIMS), set(suites.T2V_DIMS) ^ set(n)
    for e in entries:
        aux = e.get("auxiliary_info", {})
        for d in e["dimension"]:
            if d in ("object_class", "multiple_objects", "color", "spatial_relationship", "scene", "appearance_style",
                     "human_action"):
                assert d in aux, (e["id"], d)
        if "object_class" in aux:
            assert aux["object_class"]["object"] in V["objects"] and aux["object_class"]["object"] in e["prompt_en"]
        if "multiple_objects" in aux:
            a, b = aux["multiple_objects"]["object"].split(" and ")
            assert a in V["objects"] and b in V["objects"] and a != b
        if "spatial_relationship" in aux:
            s = aux["spatial_relationship"]["spatial_relationship"]
            assert s["relationship"] in V["relations"] and f"{s['object_a']} {s['relationship']}" in e["prompt_en"]
            if s["relationship"] in ("on the top of", "on the bottom of"):
                assert s["object_a"] in mc.SMALL, e["prompt_en"]
        if "color" in aux:
            c = aux["color"]
            assert c["color"] in V["colors"] and f"{c['color']} {c['object']}" in e["prompt_en"]
            assert "appearance_style" not in aux, "color and style never share a prompt"
        if "scene" in aux:
            assert aux["scene"]["scene"]["scene"] in V["scenes"] and aux["scene"]["scene"]["scene"] in e["prompt_en"]
        if "appearance_style" in aux:
            assert aux["appearance_style"]["appearance_style"] in V["styles"]
        if "human_action" in aux:
            assert aux["human_action"]["action"] in V["actions"] and e["prompt_en"].startswith("A person is ")
        if "temporal_style" in e["dimension"]:
            assert e["prompt_en"].split(", ")[-1] in V["camera"], e["prompt_en"]
        assert ("temporal_flickering" in e["dimension"]) == e["prompt_en"].startswith("In a still frame")
        assert "dynamic_degree" not in e["dimension"] or "temporal_flickering" not in e["dimension"]
    # balance: every color / relation / style / camera motion used about equally
    for key, vocab, items in [("color", V["colors"], [e["spec"].get("color") for e in entries]),
                              ("relationship", V["relations"], [e["spec"].get("relationship") for e in entries]),
                              ("style", V["styles"], [e["spec"].get("style") for e in entries]),
                              ("camera", V["camera"], [e["spec"].get("camera") for e in entries])]:
        c = collections.Counter(x for x in items if x)
        assert set(c) <= set(vocab) and max(c.values()) - min(c.values()) <= 1, (key, c)


def main():
    built = mc.build(seed=0)
    check(built)
    assert mc.build(seed=0) == built, "same seed, same list"
    assert mc.build(seed=1) != built
    committed = json.load(open(os.path.join(HERE, "..", "datasets", "composite_v1.json"), encoding="utf-8"))
    assert committed == json.loads(json.dumps(built, ensure_ascii=False)), "composite_v1.json is stale: rerun make_composite.py"
    check(committed)
    committed_twins = json.load(open(os.path.join(HERE, "..", "datasets", "composite_v1_atomic.json"), encoding="utf-8"))
    assert committed_twins == json.loads(json.dumps(mc.atomic(built, pilot=5), ensure_ascii=False)), \
        "composite_v1_atomic.json is stale: rerun make_composite.py --atomic"
    twins = mc.atomic(built, pilot=5)
    assert all(len(e["dimension"]) == 1 for e in twins) and len({e["prompt_en"] for e in twins}) == len(twins)
    print("ok", dict(sorted(mc.per_dim(built).items())))


if __name__ == "__main__":
    main()
