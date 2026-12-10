#!/usr/bin/env python3
"""Load result codes of the static vote page (pages.py) into the vote database, so export.py reports on them.

A code is "BV1-" + base64url(JSON): the rater's session id, name, group, seat, and per pair answered the two clip
names as shown (left, right), the four answers as seen (-2 left much better .. 2 right much better), seconds, reason,
whether it was the group's repeat; skipped pairs likewise. The clip names say, through the private mapping, which pair
it was and which run was on the left; a code whose two clips are not the two clips of one pair is refused.

Paste whatever was received (chat messages included) into text files; every code in them is found. A session counts
once: when the same session id comes again (the rater sent a code, went on, sent another), the longer code wins.
Two sessions with the same group and seat, or the same name, are both kept and listed, to be checked by hand.

Run on the server as the service user (the database belongs to it):
  sudo -u pairvote venv/bin/python app/batch/vote/import_codes.py --data DIR codes.txt [more.txt ...] [--dry-run]
"""
import argparse
import base64
import collections
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tally  # noqa: E402

CODE = re.compile(r"BV1-[A-Za-z0-9_-]{20,}")
SKIPS = {"play", "unclear", "other"}


class Bad(ValueError):
    pass


def decode(code):
    raw = code[4:]
    try:
        body = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        raise Bad(f"not readable ({e.__class__.__name__}); cut off when copied?") from None
    if not isinstance(body, dict) or body.get("v") != 1:
        raise Bad("unknown format")
    for k in ("sid", "name", "g", "s", "t0", "votes", "skips"):
        if k not in body:
            raise Bad(f"missing {k}")
    if not isinstance(body["sid"], str) or not re.fullmatch(r"[0-9a-f]{12}", body["sid"]):
        raise Bad("bad session id")
    if type(body["t0"]) not in (int, float) or not 1e12 <= body["t0"] <= 1e14:  # ms since 1970: 2001 .. 5138
        raise Bad("bad start time")
    if any(type(body[k]) is not int or not 1 <= body[k] <= 99 for k in ("g", "s")):
        raise Bad("bad group or seat")
    if not isinstance(body["votes"], list) or not isinstance(body["skips"], list):
        raise Bad("bad entries")
    return body


def parse(code, by_clip):
    """(rater info, [assignment rows]) for one code; raises Bad on anything inconsistent."""
    b = decode(code)
    t0 = float(b["t0"]) / 1000
    rows = []
    t = t0
    entries = [("voted", v) for v in b["votes"]] + [("skipped", v) for v in b["skips"]]
    for k, (status, v) in enumerate(entries):
        left, right = by_clip.get(f"{v.get('l')}.mp4"), by_clip.get(f"{v.get('r')}.mp4")
        if not left or not right or left[0]["pair_id"] != right[0]["pair_id"] or left[1] == right[1]:
            raise Bad(f"entry {k}: clips {v.get('l')} / {v.get('r')} are not the two clips of one pair")
        pair, side = left
        rep = bool(v.get("rep"))
        # the id depends on the session, the pair and whether it is the repeat, not on the position in the code: a
        # longer code of the same session, imported later, holds the same rows under the same ids
        row = {"id": f"{b['sid']}-{pair['pair_id']}" + ("-r" if rep else ""), "pair_id": pair["pair_id"],
               "left_model": side, "status": status, "repeat_of": None, "rep": rep}
        if status == "voted":
            a = v.get("a")
            if not isinstance(a, list) or len(a) != 4 or any(type(x) is not int or not -2 <= x <= 2 for x in a):
                raise Bad(f"entry {k}: answers {a}")
            sec = v.get("sec") if type(v.get("sec")) in (int, float) and 0 <= v.get("sec") < 86400 else 0
            row.update(zip(tally.ASPECTS, a), created=t, finished=t + sec,
                       reason="".join(c for c in str(v.get("why") or "") if c.isprintable()).strip()[:300],
                       viewport_w=v.get("vw") if type(v.get("vw")) is int and 0 < v.get("vw") < 100000 else None,
                       viewport_h=v.get("vh") if type(v.get("vh")) is int and 0 < v.get("vh") < 100000 else None)
            t += sec
        else:
            if v.get("why") not in SKIPS:
                raise Bad(f"entry {k}: skip reason {v.get('why')!r}")
            row.update(created=t, finished=t, skip_reason=v["why"])
        rows.append(row)
    twice = [p for p, n in collections.Counter((r["pair_id"], r["rep"]) for r in rows).items() if n > 1]
    if twice:
        raise Bad(f"pair {twice[0][0]} answered twice" + (" as the repeat" if twice[0][1] else ""))
    # a repeat points at the first vote on its pair; when that pair was skipped it has none and counts as a first vote
    first = {r["pair_id"]: r["id"] for r in rows if not r["rep"] and r["status"] == "voted"}
    for r in rows:
        if r["rep"]:
            r["repeat_of"] = first.get(r["pair_id"])
    name = "".join(c for c in str(b["name"]) if c.isprintable()).strip()[:20]
    return {"sid": b["sid"], "name": name, "g": b["g"], "s": b["s"], "t0": t0, "n": b.get("n")}, rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--dry-run", action="store_true", help="check and list the codes, write nothing")
    a = ap.parse_args(argv)
    mapping = json.load(open(os.path.join(a.data, "private", "mapping.json"), encoding="utf-8"))
    by_clip = {c: (p, side) for p in mapping["pairs"] for side, c in p["clips"].items()}

    sessions, bad = {}, []
    for f in a.files:
        for code in CODE.findall(open(f, encoding="utf-8", errors="replace").read()):
            try:
                info, rows = parse(code, by_clip)
            except Bad as e:
                bad.append((f, code[:24] + "…", str(e)))
                continue
            except (TypeError, KeyError, AttributeError, ValueError, OverflowError, RecursionError) as e:
                # a hand-edited code of the right shape
                bad.append((f, code[:24] + "…", f"malformed ({e.__class__.__name__})"))
                continue
            old = sessions.get(info["sid"])
            if not old or len(rows) > len(old[1]):
                sessions[info["sid"]] = (info, rows)
    for f, c, why in bad:
        print(f"refused {c} in {f}: {why}")
    seats = collections.Counter((i["g"], i["s"]) for i, _ in sessions.values())
    names = collections.Counter(i["name"] for i, _ in sessions.values())
    for info, rows in sorted(sessions.values(), key=lambda x: (x[0]["g"], x[0]["s"], x[0]["name"])):
        voted = sum(r["status"] == "voted" and not r["repeat_of"] for r in rows)
        flags = []
        if seats[(info["g"], info["s"])] > 1:
            flags.append("same group and seat as another session")
        if names[info["name"]] > 1:
            flags.append("same name as another session")
        print(f"group {info['g']} seat {info['s']} {info['name']}: {voted} votes, "
              f"{sum(r['status'] == 'skipped' for r in rows)} skipped, {sum(bool(r['repeat_of']) for r in rows)} "
              f"repeats, of {info['n']}" + (f"  !! {'; '.join(flags)}" if flags else ""))
    if a.dry_run or not sessions:
        print("dry run: nothing written" if a.dry_run else "no codes found")
        return 1 if bad else 0

    import server  # the tables (and their creation) are the server's

    store = server.Store(a.data)
    added = 0
    for info, rows in sessions.values():
        token = "static-" + info["sid"]
        r = store.q1("SELECT id FROM raters WHERE token = ?", token)
        if not r:
            resume = hashlib.sha256(token.encode()).hexdigest()[:8].upper()
            store.db.execute("INSERT INTO raters (token, resume, name, created) VALUES (?, ?, ?, ?)",
                             (token, resume, f"{info['name']}（{info['g']}-{info['s']}）", info["t0"]))
            r = store.q1("SELECT id FROM raters WHERE token = ?", token)
        for row in rows:
            cols = ["id", "rater", "pair_id", "left_model", "repeat_of", "created", "status", "finished",
                    *tally.ASPECTS, "reason", "skip_reason", "ended_left", "ended_right", "viewport_w", "viewport_h"]
            vals = [row["id"], r["id"], row["pair_id"], row["left_model"], row["repeat_of"], row["created"],
                    row["status"], row["finished"], *(row.get(k) for k in tally.ASPECTS), row.get("reason"),
                    row.get("skip_reason"), int(row["status"] == "voted"), int(row["status"] == "voted"),
                    row.get("viewport_w"), row.get("viewport_h")]
            cur = store.db.execute(f"INSERT OR IGNORE INTO assignments ({', '.join(cols)}) "
                                   f"VALUES ({', '.join('?' * len(cols))})", vals)
            added += cur.rowcount
    print(f"{len(sessions)} sessions, {added} new rows written to {a.data}/db/votes.sqlite")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
