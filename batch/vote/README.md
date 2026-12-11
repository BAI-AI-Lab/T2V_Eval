# Blind vote (人工盲评)

Many people compare two runs' videos side by side, without knowing which model made which, and say which is better:
overall and on three aspects, each on a 5-point scale (左明显好 / 左略好 / 差不多 / 右略好 / 右明显好), plus an
optional one-line reason. The result answers "which model is better" from people's eyes, and gives the side-by-side
judge (`pairwise.py`) the human labels it needs for calibration (`human.json`).

| Aspect | What raters look at | Judge dimensions it stands for in human.json |
|---|---|---|
| 整体 overall | if you could keep only one | `overall` |
| 画面质量 quality | sharpness, look, realism, structure (hands, faces, text) | visual, aesthetics, realism, structure |
| 运动与物理 motion | natural motion, no flicker or jumps, physics | temporal, motion, physics |
| 提示词遵循 prompt | content, action, camera as asked; I2V: faithful to the input image | T2V: content, attribute, spatial, action, camera_style; I2V: subject_fidelity, background_fidelity, text_change, action, camera_style |

## How it is blind

- The pairs are the judge's (`pairwise.pairs_of`): same prompt, same sample index.
- `prepare.py` re-encodes every clip with one command: 1280×720 H.264, no audio, no metadata, a random file name, the
  same modification time. It refuses sources that are not 16:9 (they would be stretched), runs whose clips differ in
  length by more than 0.5 s (the player shows the length), and any result where the clips' stream layout or tags
  differ.
- The server picks left/right for every assignment and keeps it; the page only ever knows "left" and "right".
- Not hidden: frame rate (Kling 4.0 24 fps, MAGI-2 25 fps) and file size, visible with developer tools, and the
  picture itself. Do not show raters the public results site, where the same videos carry model names.

## How votes are collected

- Raters join with a shared invite code (optional nickname) and get a session cookie and a personal resume code
  (`XXXX-XXXX`, shown at the bottom of the page). Typed in place of the invite code on another device or after
  clearing the browser, it continues as the same rater, so nobody votes twice on a pair as two people. Each join and
  vote also stores a keyed hash of address and browser; the admin page lists raters seen on the same device.
- Each new pair goes to the rater from the pairs with the fewest votes; a reload gives the same pair back. The run on
  the left alternates between a pair's raters (with 4 raters, each run is on the left twice), so position preference
  cancels out within each pair.
- Submitting needs both clips played (85% of each) and all four aspects answered; votes sooner than 8 s are refused.
  A pair can be skipped (won't play / can't tell / other).
- After every 10th vote, one of the rater's earlier pairs comes back with the sides swapped: the share of repeats
  with the same overall winner is each rater's consistency. Repeats are not counted as votes.
- Everything is stored as seen (-2 left much better .. 2 right much better, with the side of each run) in SQLite.

## Run it

On the server, as root (A first: A is "A" in human.json):

```bash
batch/vote/install.sh /data/hx/pairvote 18080 https://mirrors.bfsu.edu.cn/pypi/web/simple   # user, venv, unit
/data/hx/pairvote/venv/bin/python /data/hx/pairvote/app/batch/vote/prepare.py \
  --runs <A t2v run> <B t2v run> --runs <A i2v run> <B i2v run> --samples 0 1 \
  --data /data/hx/pairvote/data --ffmpeg <ffmpeg>
batch/vote/install.sh /data/hx/pairvote 18080      # again: fixes ownership, starts the service
```

- The port must be open in the firewall and reachable from outside (NAT mapping); `install.sh` does not touch either.
- Invite code: `data/private/invite.txt`. Admin page: `http://<host>:<port>/admin#k=<data/private/admin.txt>`
  (live counts, per-rater numbers, recent reasons; the key stays in the URL fragment).
- Results: `venv/bin/python app/batch/vote/export.py --data /data/hx/pairvote/data --out <dir>` writes `report.md`
  (per aspect: votes, wins, B's win rate with a 95% interval, verdict; rater consistency, position preference,
  agreement between raters), `summary.json` and `human_<suite>.json`. The interval resamples prompts and raters
  together (two-way bootstrap), so a few raters who vote on everything widen it.
- `--human-into t2v=<pairwise out>` also writes the labels as `<pairwise out>/human.json`, after checking that it
  compares the same two runs in the same order (`meta.json`) and that every pair it judged has the same two videos
  the raters saw (`pairs/<pair>.json` hashes); rerun `pairwise_report.py` for the judge's agreement with people. It
  never replaces an existing `human.json` without `--overwrite`, never writes through a symbolic link, and writes
  nothing unless every target passes.
- `human.json` labels a pair once at least 3 raters voted on it; the label is the middle rater's answer.

Layout on the server: `app/` and `venv/` root-owned; `data/clips/` and `data/private/` root-owned and only readable
by the service; `data/db/` (votes.sqlite) the only directory the service user owns and can write. Files that must
never leave the server or enter this repo: `data/private/` (which clip is whose, invite code, admin key) and
`data/db/`.

## Static version (GitHub Pages)

When the server's port cannot be reached from outside, `pages.py` builds the same page as a static site. Without a
server the plan is fixed in advance and carried by the link: each person gets their own link (`…/#1` to `…/#6`), types
a name and goes through their whole list (about 25–30 minutes, in as many sittings as they like). The pairs are split
into two halves (pairs.json's first and last groups; a prompt's two samples in different halves): persons 1–3 get
half A and persons 4–6 half B, each in their own order, with sides alternating across the three. So when the six are
done every pair has three raters. After every 10 pairs one pair of the 10 before comes back with its sides swapped
(a consistency check; 3 of the 43 steps with 80 pairs). Answers are sliders with five stops (stored as -2..2, as on
the server); a slider counts only once touched. At the end the page downloads a result file (txt) of all the steps,
which the rater sends by chat; 「先下载已评的结果」 gives one part-way, and a box under 「下载不了？」 holds the same
text to copy (WeChat's own browser cannot save files: the page asks to open the link in a browser). Progress is kept
in the browser, one per link number (people sharing a computer keep theirs); a link without its number is refused. A
second browser starts the list again, so it brings pairs the person already did (stored as repeats, on the same
sides).

```bash
venv/bin/python app/batch/vote/pages.py --data /data/hx/pairvote/data --out /data/hx/pairvote/pages   # then push it
sudo -u pairvote venv/bin/python app/batch/vote/import_codes.py --data /data/hx/pairvote/data results/*.txt --dry-run
sudo -u pairvote venv/bin/python app/batch/vote/import_codes.py --data /data/hx/pairvote/data results/*.txt
venv/bin/python app/batch/vote/export.py --data /data/hx/pairvote/data --out <dir>
```

- The site holds the blinded clips, the prompts and, per pair, its two clip names in an order drawn at random.
  Which clip is whose stays in `private/mapping.json`, so the site can be public.
- `import_codes.py` reads the result files as received, or pasted chat text holding them (tabs turned into spaces
  are fine; lines that lost their shape are passed over and the steps missing listed), and refuses steps whose two
  clips do not belong to one pair. A row's id is its session and step, so files that overlap (part-way, then whole),
  come twice or arrive over several runs are joined without counting anything twice. The rater is the link number
  (the name is a label; a number seen with another name, now or in an earlier run, is listed): their first vote on a
  pair, in time order over all their browsers, counts and every later showing is a repeat of it (rows stored by an
  earlier run are relinked when an earlier vote turns up later). Static raters get a resume code the server never
  accepts. Result codes of the earlier static pages (`BV2-`, `BV1-`) are still read.
- Build into the same `--out` each time: when the groups come out the same, a rebuild keeps pairs.json as it is
  (`--new-deal` draws new sides). Don't re-deal once links are handed out: the halves come from the groups.
- Nothing stops a rater from using someone else's link or sending made-up codes: the codes arrive from people you know.

Tests: `python batch/tests/test_vote.py` (no videos, no network): blinding of what the page receives, answer checks,
resume codes, assignment balance, left/right balance per pair, swapped repeats, the HTTP layer (session cookie, clip
ranges, paths, admin key, rate limit, same-device flag), the two-way interval, `--human-into` refusing a reversed
comparison, and raters who always prefer one known run, for which the export must name that run on every aspect and
in every label. `python batch/tests/test_vote_pages.py`: the published site holds nothing that says which clip is whose; each person's
list (run with node, from the page's own plan.js) gives a half's three people the same pairs, every pair three raters,
alternating sides, and repeats swapped and well after their pair; result files made by that code (six people, skips,
a part-way file, a second browser, one pasted into a chat with the tabs gone, BOM and CRLF, a reason with tabs, line
breaks and emoji) come back through import and export as the run the simulated raters preferred, with one rater per
person, the same over two import runs as over one; missing lines are listed but stored steps are not; bad files;
version 2 and 1 codes.
