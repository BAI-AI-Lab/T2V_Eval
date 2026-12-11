#!/usr/bin/env python3
"""Load the results of the static vote page (pages.py) into the vote database, so export.py reports on them.

A result file (version 3, the txt the page downloads) has a header line "#BV3 {JSON}" with the session id, the
person's link number and name and the start time, then one line per step: step number, the two clip names as shown
(left, right), when it was shown, seconds, the four answers as seen (-2 left much better .. 2 right much better),
the skip reason ("-" for a vote) and a reason. Fields are split on any whitespace (a chat app may turn the tabs into
spaces), the reason being the rest of the line; lines that do not have that shape are passed over, and the steps
missing are listed. Result codes of the earlier pages (version 2, "BV2-" + base64url(JSON), the same fields from step
k on; version 1, below) are still read. The clip names say, through the private mapping, which pair it was and which
run was on the left; steps whose two clips are not the two clips of one pair are refused. A row's id is its session
and step, so files and codes may overlap or come twice (a partial file, then the full one): they are joined, never
counted twice, in one run or over several.

The rater is the person, that is the link number (the typed name is only a label; a number seen with another name,
in this run or stored before, is listed for a check), not the browser: a person's first vote on a pair, in time order
over all their sessions and devices, counts; every later showing of that pair to them is a repeat of it.
Version 1 codes (groups and seats) are still read as before: one session, the longest code of it.

Give the result files as they came, or paste what was received (chat messages included) into text files; every
result in them is found.

Run on the server as the service user (the database belongs to it):
  sudo -u pairvote venv/bin/python app/batch/vote/import_codes.py --data DIR results/*.txt [--dry-run]
"""
import argparse
import base64
import collections
import json
import os
import re
import secrets
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tally  # noqa: E402

CODE = re.compile(r"BV[12]-[A-Za-z0-9_-]{20,}")
# a step line of a result file: step, left and right clip, shown at, seconds, four answers, skip reason, reason
_A = r"(-?[0-2]|-)"
V3_ROW = re.compile(r"(\d{1,5})\s+([0-9a-f]{8,64})\s+([0-9a-f]{8,64})\s+(-?\d{1,9})\s+(-?\d{1,9}|-)\s+" +
                    r"\s+".join([_A] * 4) + r"\s+(-|play|unclear|other)(?:\s+(.*))?")
SKIPS = {"play", "unclear", "other"}


class Bad(ValueError):
    pass


def decode(code, version=1):
    raw = code[4:]
    try:
        body = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        raise Bad(f"not readable ({e.__class__.__name__}); cut off when copied?") from None
    if not isinstance(body, dict) or body.get("v") != version or code[2] != str(version):
        raise Bad("unknown format")
    if version == 2:
        return check_v2(body)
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


def check_v2(body):
    for k in ("sid", "p", "name", "t0", "k", "e"):
        if k not in body:
            raise Bad(f"missing {k}")
    if not isinstance(body["sid"], str) or not re.fullmatch(r"[0-9a-f]{12}", body["sid"]):
        raise Bad("bad session id")
    if type(body["t0"]) not in (int, float) or not 1e12 <= body["t0"] <= 1e14:
        raise Bad("bad start time")
    if type(body["p"]) is not int or not 0 <= body["p"] <= 99:
        raise Bad("bad link number")
    if not isinstance(body["name"], str):
        raise Bad("bad name")
    if type(body["k"]) is not int or not 0 <= body["k"] < 100000:
        raise Bad("bad first step")
    if not isinstance(body["e"], list) or len(body["e"]) > 1000:
        raise Bad("bad entries")
    return body


def clean(text, n):
    return "".join(c if c.isprintable() else " " if c.isspace() else "" for c in str(text or "")).strip()[:n]


def parse_v2(code, by_clip):
    """(session info, [rows]) for one version-2 code; raises Bad on anything inconsistent. repeat_of is left to
    link_repeats, over all of the person's rows."""
    b = decode(code, 2)
    return rows_of_entries(b, [(b["k"] + j, x) for j, x in enumerate(b["e"])], by_clip)


def rows_of_entries(b, steps, by_clip):
    """(session info, [rows]) of a checked version-2 body and its steps [(k, entry)]."""
    t0 = b["t0"] / 1000
    rows = []
    for k, x in steps:
        if not isinstance(x, list) or len(x) not in (5, 10):
            raise Bad(f"step {k}: not an entry")
        left, right = by_clip.get(f"{x[0]}.mp4"), by_clip.get(f"{x[1]}.mp4")
        if not left or not right or left[0]["pair_id"] != right[0]["pair_id"] or left[1] == right[1]:
            raise Bad(f"step {k}: clips {x[0]} / {x[1]} are not the two clips of one pair")
        at = x[2]
        if type(at) not in (int, float) or not -1e8 < at < 1e8:
            raise Bad(f"step {k}: bad time")
        at = max(at, 0)  # (a device clock set back during the session)
        row = {"id": f"{b['sid']}-{k:04d}", "pair_id": left[0]["pair_id"], "left_model": left[1],
               "created": t0 + at, "repeat_of": None}
        if len(x) == 10:
            sec, a, why = x[3], x[4:8], x[9]
            if any(type(v) is not int or not -2 <= v <= 2 for v in a):
                raise Bad(f"step {k}: answers {a}")
            sec = sec if type(sec) in (int, float) and 0 <= sec < 86400 else 0
            row.update(zip(tally.ASPECTS, a), status="voted", finished=t0 + at + sec, reason=clean(why, 300))
        else:
            if x[4] not in SKIPS:
                raise Bad(f"step {k}: skip reason {x[4]!r}")
            row.update(status="skipped", finished=t0 + at, skip_reason=x[4])
        rows.append(row)
    info = {"sid": b["sid"], "p": b["p"], "name": clean(b["name"], 20), "t0": t0}
    return info, rows


def number(text):
    """An int or float written by the page, else ValueError."""
    if not re.fullmatch(r"-?\d{1,9}(\.\d{1,6})?", text):
        raise ValueError(text)
    return float(text) if "." in text else int(text)


def v3_blocks(text):
    """(header, [step lines]) of every result file (version 3) in a text, also when pasted into a chat (two pasted
    back to back without a line break between them included). Lines that are not step lines are passed over."""
    out, cur = [], None
    for line in re.split(r"\r\n|\r|\n", text):  # (not splitlines: a reason may hold other separators)
        i = line.find("#BV3 ")
        before = line[:i] if i >= 0 else line
        if cur is not None and V3_ROW.fullmatch(before.strip()):
            cur[1].append(before.strip())
        if i >= 0:
            cur = (line[i + 5:].strip(), [])
            out.append(cur)
    return out


def parse_v3(head, lines, by_clip):
    """(session info, [rows]) of one result file; raises Bad on anything inconsistent."""
    try:
        b = json.loads(head)
    except (ValueError, RecursionError):
        raise Bad("header not readable") from None
    if not isinstance(b, dict) or b.get("v") != 3:
        raise Bad("unknown format")
    b = check_v2({**b, "k": 0, "e": []})
    if any(type(b.get(k)) is not int or not 0 <= b[k] <= 100000 for k in ("n", "of")) or b["n"] > b["of"]:
        raise Bad("bad step counts")
    steps, ks = [], set()
    for line in lines:
        m = V3_ROW.fullmatch(line)
        if not m:
            continue
        k, left, right, at, sec, a, skip, why = int(m[1]), m[2], m[3], m[4], m[5], list(m.groups()[5:9]), m[10], m[11]
        if k in ks:
            raise Bad(f"step {k} twice")
        ks.add(k)
        try:
            at = number(at)
        except ValueError:
            raise Bad(f"step {k}: bad time") from None
        if skip == "-":
            try:
                a = [int(v) for v in a]
            except ValueError:
                raise Bad(f"step {k}: answers {a}") from None
            try:
                sec = number(sec)
            except ValueError:
                sec = 0
            steps.append((k, [left, right, at, sec, *a, -1, why or ""]))
        else:
            steps.append((k, [left, right, at, -1, skip]))
    info, rows = rows_of_entries(b, sorted(steps), by_clip)
    return {**info, "n": b["n"], "of": b["of"]}, rows


def link_repeats(rows):
    """{row id: repeat_of} for all rows of one person: their first vote on a pair (in time order) counts, every
    later row on that pair is a repeat of it; rows on a pair before any vote on it (skips) stand alone."""
    first, out = {}, {}
    for r in sorted(rows, key=lambda r: (r["created"], r["id"])):
        out[r["id"]] = first.get(r["pair_id"])
        if out[r["id"]] is None and r["status"] == "voted":
            first[r["pair_id"]] = r["id"]
    return out


COLS = ["id", "rater", "pair_id", "left_model", "repeat_of", "created", "status", "finished", *tally.ASPECTS,
        "reason", "skip_reason", "ended_left", "ended_right", "viewport_w", "viewport_h"]


def insert(store, rater, row, repeat_of):
    vals = [row["id"], rater, row["pair_id"], row["left_model"], repeat_of, row["created"], row["status"],
            row["finished"], *(row.get(k) for k in tally.ASPECTS), row.get("reason"), row.get("skip_reason"),
            int(row["status"] == "voted"), int(row["status"] == "voted"), row.get("viewport_w"), row.get("viewport_h")]
    return store.db.execute(f"INSERT OR IGNORE INTO assignments ({', '.join(COLS)}) "
                            f"VALUES ({', '.join('?' * len(COLS))})", vals).rowcount


def rater_id(store, token, name, created):
    r = store.q1("SELECT id FROM raters WHERE token = ?", token)
    if not r:
        # a resume code nobody knows and the server never accepts (it takes 8 characters): a static rater cannot be
        # continued on the server by someone who knows their link number and name
        resume = "static-" + secrets.token_hex(12)
        store.db.execute("INSERT INTO raters (token, resume, name, created) VALUES (?, ?, ?, ?)",
                         (token, resume, name, created))
        r = store.q1("SELECT id FROM raters WHERE token = ?", token)
    return r["id"]


def person_of(info):
    """The rater a version-2 session belongs to: its link number, or (without one) its name."""
    return f"static-p{info['p']}" if info["p"] else f"static-n:{info['name']}"


def gaps(ks, n=0):
    """Missing step ranges below the highest step received, or below n (the steps a result file says it has), e.g.
    '5-9'."""
    have, out, k = set(ks), [], 0
    top = max(max(have, default=-1) + 1, n)
    while k < top:
        if k not in have:
            j = k
            while j + 1 not in have and j + 1 < top:
                j += 1
            out.append(f"{k}" if j == k else f"{k}-{j}")
            k = j + 1
        else:
            k += 1
    return out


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

    sessions, bad = {}, []  # version 1: sid -> (info, rows)
    rows2, owner, codes2, names2 = {}, {}, collections.Counter(), {}  # version 2: id -> row, sid -> (person, t0,
    # name), person -> number of codes, person -> names seen
    expect = collections.Counter()  # sid -> the most steps a result file of it says it has
    total = {}  # sid -> steps in that person's list
    empty = []  # files with nothing in them
    for f in a.files:
        text = open(f, encoding="utf-8-sig", errors="replace").read()
        found = [(code, code[:24] + "…", lambda c=code: (parse if c.startswith("BV1-") else parse_v2)(c, by_clip))
                 for code in CODE.findall(text)]
        found += [("BV3-", "#BV3 " + head[:40] + "…", lambda h=head, ls=lines: parse_v3(h, ls, by_clip))
                  for head, lines in v3_blocks(text)]
        if not found:
            empty.append(f)
        for code, label, read in found:
            try:
                info, rows = read()
            except Bad as e:
                bad.append((f, label, str(e)))
                continue
            except (TypeError, KeyError, AttributeError, ValueError, OverflowError, RecursionError) as e:
                # a hand-edited code or file of the right shape
                bad.append((f, label, f"malformed ({e.__class__.__name__})"))
                continue
            if code.startswith("BV1-"):
                old = sessions.get(info["sid"])
                if not old or len(rows) > len(old[1]):
                    sessions[info["sid"]] = (info, rows)
                continue
            person = person_of(info)
            if owner.setdefault(info["sid"], (person, info["t0"], info["name"]))[:3:2] != (person, info["name"]):
                bad.append((f, label, "session already seen under another link number or name"))
                continue
            codes2[person] += 1
            names2.setdefault(person, []).append(info["name"])
            if "n" in info:
                expect[info["sid"]] = max(expect[info["sid"]], info["n"])
                total[info["sid"]] = info["of"]
            for row in rows:
                old = rows2.setdefault(row["id"], {**row, "person": person, "sid": info["sid"],
                                                    "k": int(row["id"].rsplit("-", 1)[1])})
                if any(old.get(k) != row.get(k) for k in row):
                    bad.append((f, label, f"step {row['id']} differs from an earlier copy (kept that)"))
    for f, c, why in bad:
        print(f"refused {c} in {f}: {why}")
    for f in empty:
        print(f"nothing found in {f} (no result file header #BV3, no code)")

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

    people = collections.defaultdict(list)
    for person, _, _ in owner.values():
        people[person]  # (also when none of its lines could be read)
    for row in rows2.values():
        people[row["person"]].append(row)
    stored = {}  # person -> the name stored with them by an earlier run
    stored_ks = collections.defaultdict(set)  # sid -> its steps stored by an earlier run
    dbfile = os.path.join(a.data, "db", "votes.sqlite")
    if people and os.path.exists(dbfile):
        import sqlite3
        con = sqlite3.connect(f"file:{dbfile}?mode=ro", uri=True)
        for token, name in con.execute("SELECT token, name FROM raters WHERE token LIKE 'static-%'"):
            stored[token] = name
        for (i,) in con.execute("SELECT a.id FROM assignments a JOIN raters r ON r.id = a.rater "
                                "WHERE r.token LIKE 'static-%'"):
            m = re.fullmatch(r"([0-9a-f]{12})-(\d+)", i)
            if m:
                stored_ks[m[1]].add(int(m[2]))
        con.close()
    owners = collections.Counter(n for names in names2.values() for n in set(names))
    lost = []
    for person, rows in sorted(people.items()):
        links = link_repeats(rows)
        names = sorted(set(names2[person]))
        flags = []
        if len(names) > 1:
            flags.append(f"names {' / '.join(names)} on one link: one person?")
        if person in stored and stored[person].split("（")[0] not in names:
            flags.append(f"stored before as {stored[person]}")
        if any(owners[n] > 1 for n in names):
            flags.append("a name also seen on another link")
        missing, unfinished = [], []
        sids = sorted({r["sid"] for r in rows} | {sid for sid, (who, _, _) in owner.items() if who == person})
        for sid in sids:
            g = gaps([r["k"] for r in rows if r["sid"] == sid] + sorted(stored_ks[sid]), expect[sid])
            if g:
                missing.append(f"{sid}: steps {', '.join(g)}")
            if sid in total and expect[sid] < total[sid]:
                unfinished.append(f"{sid}: {expect[sid]} of {total[sid]}")
        if missing:
            flags.append("steps missing (ask for the whole result file) " + "; ".join(missing))
            lost.append(person)
        if unfinished:
            flags.append("not finished yet " + "; ".join(unfinished))
        label = person[len("static-"):].replace("p", "#", 1) if person.startswith("static-p") else "#-"
        print(f"{label} {names[0]}: {sum(r['status'] == 'voted' and not links[r['id']] for r in rows)} votes, "
              f"{sum(bool(links[r['id']]) for r in rows)} repeats, "
              f"{sum(r['status'] == 'skipped' and not links[r['id']] for r in rows)} skipped, from "
              f"{codes2[person]} files/codes, {len(sids)} browser(s) (this import alone)"
              + (f"  !! {'; '.join(flags)}" if flags else ""))

    trouble = bool(bad or empty or lost)
    if a.dry_run or not (sessions or people):
        print("dry run: nothing written" if a.dry_run else "no results found")
        return 1 if trouble or not (sessions or people) else 0

    import server  # the tables (and their creation) are the server's

    store = server.Store(a.data)
    added = 0
    for info, rows in sessions.values():
        rid = rater_id(store, "static-" + info["sid"], f"{info['name']}（{info['g']}-{info['s']}）", info["t0"])
        for row in rows:
            added += insert(store, rid, row, row["repeat_of"])
    relinked = 0
    for person, rows in people.items():
        if not rows:
            continue
        t0 = min(t for who, t, _ in owner.values() if who == person)
        name = sorted(set(names2[person]))[0]
        rid = rater_id(store, person, f"{name}（{person[len('static-p'):]}号）" if person.startswith("static-p")
                       else name, t0)
        store.db.execute("BEGIN IMMEDIATE")
        have = {r["id"]: dict(r) for r in store.db.execute(
            "SELECT id, rater, pair_id, status, created, repeat_of FROM assignments WHERE rater = ? OR id IN "
            f"({', '.join('?' * len(rows))})", (rid, *(r["id"] for r in rows))).fetchall()}
        foreign = [i for i, r in have.items() if r["rater"] != rid]
        if foreign:
            print(f"!! {person}: {len(foreign)} steps are stored under another rater already; left as they are")
        union = [r for r in have.values() if r["rater"] == rid] + [r for r in rows if r["id"] not in have]
        links = link_repeats(union)
        for row in rows:
            if row["id"] not in have:
                added += insert(store, rid, row, links[row["id"]])
        for i, r in have.items():
            if r["rater"] == rid and r["repeat_of"] != links[i]:
                store.db.execute("UPDATE assignments SET repeat_of = ? WHERE id = ?", (links[i], i))
                relinked += 1
        store.db.execute("COMMIT")
    print(f"{len(sessions)} v1 sessions, {len(people)} people: {added} new rows"
          + (f", {relinked} earlier rows relinked" if relinked else "") + f" written to {a.data}/db/votes.sqlite")
    return 1 if trouble else 0


if __name__ == "__main__":
    sys.exit(main())
