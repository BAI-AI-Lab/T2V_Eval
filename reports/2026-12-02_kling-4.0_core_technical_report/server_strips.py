"""Frame strips around each frame-difference spike of the flagged videos (pool run names), for a visual check.
usage: python server_strips.py RUNS OUT.jpg   (OpenCV; writes figures/fig7_cuts.jpg of the report)"""
import sys, cv2, numpy as np
RUNS = sys.argv[1]
todo = {"t2v": {"t02-2": [3.46, 6.46], "t10-2": [2.92, 6.21], "t12-2": [8.58, 8.75], "t14-2": [2.96, 5.50], "t12-0": [2.79, 3.04]},
        "i2v": {"i02-2": []}}
rows = []
for suite, vids in todo.items():
    for v, ts in vids.items():
        c = cv2.VideoCapture(f"{RUNS}/kling-4.0_core_{suite}_pool/videos/{v}.mp4")
        frames = []
        while True:
            ok, f = c.read()
            if not ok:
                break
            frames.append(cv2.resize(f, (192, 108)))
        if not ts:  # judge-only flag: 8 frames over the whole video, then 8 frames between its 5th and 6th sampled frames
            # (where the strip shows the visible change; fixed here, not searched for)
            idx = [round(i * (len(frames) - 1) / 7) for i in range(8)]
            rows.append((f"{v} whole", [frames[i] for i in idx]))
            g = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(float) for f in frames]
            d = np.array([np.abs(g[i + 1] - g[i]).mean() for i in range(len(g) - 1)])
            a, b = idx[4], idx[5]
            dense = [round(a + k * (b - a) / 7) for k in range(8)]
            seg = d[a:b]
            rows.append((f"{v} frames {a}-{b}: frame diff max {seg.max():.1f}, median {np.median(seg):.1f} (no spike)",
                         [frames[i] for i in dense]))
        for t in ts:
            i0 = int(round(t * 24))
            idx = [max(0, min(len(frames) - 1, i0 + d)) for d in (-6, -2, -1, 0, 1, 2, 6, 12)]
            rows.append((f"{v} @{t}s", [frames[i] for i in idx]))
img = []
for label, fs in rows:
    strip = np.hstack(fs)
    bar = np.full((16, strip.shape[1], 3), 255, np.uint8)
    cv2.putText(bar, label, (4, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1)
    img += [bar, strip]
cv2.imwrite(sys.argv[2], np.vstack(img), [cv2.IMWRITE_JPEG_QUALITY, 60])
