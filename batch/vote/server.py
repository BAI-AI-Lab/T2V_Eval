#!/usr/bin/env python3
"""Blind side-by-side vote: raters compare two runs' videos of the same prompt and say which side is better, overall
and on three aspects (picture quality, motion and physics, prompt following), on a 5-point scale.

What a rater sees: the prompt (and the input image for image-to-video), two clips labelled left and right, nothing
else. The server picks the sides for every assignment and keeps them; the page never learns which run is where, and
the clips are copies with random names, no audio and no metadata (prepare.py). Each new pair goes to a rater from
the pairs with the fewest votes, and the run shown on the left alternates between the raters of a pair, so position
preference cancels out within each pair. After every REPEAT_EVERY votes a rater gets one of their earlier pairs again
with the sides swapped, to measure how consistent they are (repeats are not counted as votes).

Raters join with the shared invite code and get a personal resume code: typed in place of the invite code on another
device (or after clearing the browser), it continues as the same rater instead of starting a new one. Each vote also
records a keyed hash of the address and browser, so likely duplicates show on the admin page.

Data directory (prepare.py writes clips/ and private/; the service only reads them):
  clips/                blinded clips and input images, served to raters who joined (session cookie)
  private/mapping.json  pair -> prompt, which clip is A's and which is B's; never served
  private/invite.txt    the code raters type to join; private/admin.txt the key of the admin page (/admin#k=KEY)
  db/votes.sqlite       raters and answers (created here; the only place the service writes); export.py reads it

Run: python batch/vote/server.py --data DIR [--host 0.0.0.0] [--port 18080]
"""
import argparse
import collections
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import time

from aiohttp import web

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tally  # noqa: E402

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
STATIC_FILES = {"app.js": "application/javascript", "admin.js": "application/javascript", "style.css": "text/css"}
COOKIE = "pv"
CLIP_NAME = re.compile(r"[0-9a-f]{16}\.(mp4|jpg)")
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
REPEAT_EVERY = 10  # after every 10th vote one earlier pair comes back
REPEAT_GAP = 3     # ... chosen among the pairs voted at least 3 votes before
STALE = 20 * 60    # an unanswered assignment stops counting towards its pair's load after 20 minutes
MIN_SECONDS = 8    # a vote sent sooner after the pair was shown is refused (the clips are ~10 s and play together)
FAILS = (30, 600)  # at most 30 wrong codes / admin keys per address in 10 minutes
SKIP_REASONS = {"play": "视频放不出来", "unclear": "看不清 / 无法判断", "other": "其他"}
CSP = ("default-src 'self'; img-src 'self'; media-src 'self'; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

SCHEMA = """
CREATE TABLE IF NOT EXISTS raters (
  id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, resume TEXT UNIQUE NOT NULL, name TEXT, created REAL NOT NULL,
  device TEXT);                        -- keyed hash of address and browser at join
CREATE TABLE IF NOT EXISTS assignments (
  id TEXT PRIMARY KEY, rater INTEGER NOT NULL REFERENCES raters(id), pair_id TEXT NOT NULL,
  left_model TEXT NOT NULL CHECK (left_model IN ('A', 'B')),
  repeat_of TEXT,                      -- the earlier assignment this one repeats (NULL: first time)
  created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'voted', 'skipped')),
  finished REAL,
  overall INTEGER, quality INTEGER, motion INTEGER, prompt INTEGER,   -- as seen: -2 left much better .. 2 right
  reason TEXT, skip_reason TEXT, ended_left INTEGER, ended_right INTEGER, viewport_w INTEGER, viewport_h INTEGER,
  device TEXT);                        -- keyed hash of address and browser at the vote
CREATE INDEX IF NOT EXISTS assignments_rater ON assignments(rater);
CREATE INDEX IF NOT EXISTS assignments_pair ON assignments(pair_id);
"""


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def same_secret(given, expected):
    return bool(expected) and hmac.compare_digest(str(given).encode("utf-8"), expected.encode("utf-8"))


def norm_code(code):
    return re.sub(r"[\s-]", "", str(code)).upper()


def show_code(code):
    return f"{code[:4]}-{code[4:]}"


class Store:
    """Raters, assignments and answers in SQLite. Every method runs without awaiting, so on the server's single event
    loop each one is atomic."""

    def __init__(self, data, min_seconds=MIN_SECONDS, clock=time.time, rng=None):
        self.data, self.min_seconds, self.clock = data, min_seconds, clock
        self.rng = rng or secrets.SystemRandom()
        self.clips = os.path.join(data, "clips")
        mapping = json.load(open(os.path.join(data, "private", "mapping.json"), encoding="utf-8"))
        self.models = mapping.get("suites", {})
        self.pairs = {p["pair_id"]: p for p in mapping["pairs"]}
        self.invite = read_text(os.path.join(data, "private", "invite.txt"))
        self.admin_key = read_text(os.path.join(data, "private", "admin.txt"))
        os.makedirs(os.path.join(data, "db"), exist_ok=True)
        self.db = sqlite3.connect(os.path.join(data, "db", "votes.sqlite"), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def q1(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def device(self, address, agent):
        """Keyed hash of address and browser: equal for one device, meaningless without the admin key."""
        msg = f"{address}|{agent}".encode("utf-8", "replace")
        return hmac.new(self.admin_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:12]

    # ------------------------------------------------------------------ raters
    def join(self, code, name="", device=None):
        """The invite code makes a new rater; a rater's resume code continues that rater. Returns the rater row."""
        code = norm_code(code)
        if code and same_secret(code, norm_code(self.invite)):
            name = "".join(c for c in str(name) if c.isprintable()).strip()[:20]
            while True:
                resume = "".join(secrets.choice(CODE_CHARS) for _ in range(8))
                if not self.q1("SELECT 1 FROM raters WHERE resume = ?", resume):
                    break
            self.db.execute("INSERT INTO raters (token, resume, name, created, device) VALUES (?, ?, ?, ?, ?)",
                            (secrets.token_urlsafe(24), resume, name, self.clock(), device))
            return self.q1("SELECT * FROM raters WHERE resume = ?", resume)
        r = self.q1("SELECT * FROM raters WHERE resume = ?", code) if len(code) == 8 else None
        if not r:
            raise Refused(403, "邀请码或续评码不对")
        return r

    def rater(self, token):
        return self.q1("SELECT * FROM raters WHERE token = ?", token) if token else None

    def n_voted(self, rid):
        return self.q1("SELECT COUNT(*) FROM assignments WHERE rater = ? AND status = 'voted' AND repeat_of IS NULL",
                       rid)[0]

    # ------------------------------------------------------------- assignments
    def view(self, a):
        """What the page gets: no run names, no sides, nothing that says which clip is whose."""
        p = self.pairs[a["pair_id"]]
        left = a["left_model"]
        right = "B" if left == "A" else "A"
        return {"id": a["id"], "suite": tally.SUITE_ZH[p["suite"]], "prompt": p["prompt_zh"],
                "image": "clip/" + p["image"] if p.get("image") else None,
                "left": "clip/" + p["clips"][left], "right": "clip/" + p["clips"][right],
                "done": self.n_voted(a["rater"]), "total": len(self.pairs)}

    def next(self, rid):
        """The rater's open assignment, else a new one; None when they have voted on every pair."""
        a = self.q1("SELECT * FROM assignments WHERE rater = ? AND status = 'open' ORDER BY created DESC LIMIT 1", rid)
        if a:
            return self.view(a)
        mine = self.q("SELECT * FROM assignments WHERE rater = ? ORDER BY created, rowid", rid)
        first = [r for r in mine if r["repeat_of"] is None]
        voted = [r for r in first if r["status"] == "voted"]
        repeats = [r for r in mine if r["repeat_of"] is not None]
        pair_id = repeat_of = left = None
        if len(voted) // REPEAT_EVERY > len(repeats):
            done = {r["repeat_of"] for r in repeats}
            cands = [r for r in voted[:-REPEAT_GAP] if r["id"] not in done]
            if cands:
                r = self.rng.choice(cands)
                pair_id, repeat_of = r["pair_id"], r["id"]
                left = "B" if r["left_model"] == "A" else "A"  # sides swapped
        if pair_id is None:
            seen = {r["pair_id"] for r in first}
            free = sorted(p for p in self.pairs if p not in seen)
            if not free:
                return None
            # load: votes plus assignments opened in the last STALE seconds (a rater who left without answering
            # stops holding the pair after that); the sides are balanced over the same assignments
            live = ("repeat_of IS NULL AND (status = 'voted' OR (status = 'open' AND created > ?))",
                    self.clock() - STALE)
            load = collections.Counter(r["pair_id"] for r in self.q(
                f"SELECT pair_id FROM assignments WHERE {live[0]}", live[1]))
            low = min(load[p] for p in free)
            pair_id = self.rng.choice([p for p in free if load[p] == low])
            sides = collections.Counter(r["left_model"] for r in self.q(
                f"SELECT left_model FROM assignments WHERE pair_id = ? AND {live[0]}", pair_id, live[1]))
            left = "A" if sides["A"] < sides["B"] else "B" if sides["B"] < sides["A"] else self.rng.choice("AB")
        aid = secrets.token_hex(8)
        self.db.execute("INSERT INTO assignments (id, rater, pair_id, left_model, repeat_of, created) "
                        "VALUES (?, ?, ?, ?, ?, ?)", (aid, rid, pair_id, left, repeat_of, self.clock()))
        return self.view(self.q1("SELECT * FROM assignments WHERE id = ?", aid))

    def _open(self, rid, aid):
        a = self.q1("SELECT * FROM assignments WHERE id = ? AND rater = ?", str(aid), rid)
        if not a:
            raise Refused(404, "找不到这一对，请刷新页面")
        if a["status"] != "open":
            raise Refused(409, "这一对已经提交过了，请刷新页面")
        return a

    def vote(self, rid, body, device=None):
        a = self._open(rid, body.get("id"))
        ans = []
        for k in tally.ASPECTS:
            v = body.get(k)
            if type(v) is not int or not -2 <= v <= 2:
                raise Refused(400, f"请回答「{tally.ZH[k]}」")
            ans.append(v)
        if body.get("ended_left") is not True or body.get("ended_right") is not True:
            raise Refused(400, "两个视频都要完整看一遍再提交")
        now = self.clock()
        if now - a["created"] < self.min_seconds:
            raise Refused(400, "提交太快了，请先看完两个视频")
        size = []
        for k in ("viewport_w", "viewport_h"):
            v = body.get(k)
            if type(v) is float:
                v = int(v) if math.isfinite(v) else None
            size.append(min(max(v, 0), 100000) if type(v) is int else None)
        reason = "".join(c for c in str(body.get("reason") or "") if c.isprintable()).strip()[:300]
        self.db.execute("UPDATE assignments SET status = 'voted', finished = ?, overall = ?, quality = ?, motion = ?, "
                        "prompt = ?, reason = ?, ended_left = 1, ended_right = 1, viewport_w = ?, viewport_h = ?, "
                        "device = ? WHERE id = ? AND status = 'open'", (now, *ans, reason, *size, device, a["id"]))

    def skip(self, rid, body):
        a = self._open(rid, body.get("id"))
        why = body.get("reason")
        if why not in SKIP_REASONS:
            raise Refused(400, "请选择跳过的原因")
        self.db.execute("UPDATE assignments SET status = 'skipped', finished = ?, skip_reason = ? "
                        "WHERE id = ? AND status = 'open'", (self.clock(), why, a["id"]))

    # ---------------------------------------------------------------- progress
    def rows(self):
        return tally.load_rows(self.db, self.pairs)

    def progress(self, rid=None):
        counted = "FROM assignments WHERE status = 'voted' AND repeat_of IS NULL"
        out = {"pairs": len(self.pairs), "votes": self.q1(f"SELECT COUNT(*) {counted}")[0],
               "raters": self.q1(f"SELECT COUNT(DISTINCT rater) {counted}")[0],
               "full": self.q1(f"SELECT COUNT(*) FROM (SELECT pair_id {counted} GROUP BY pair_id "
                               "HAVING COUNT(DISTINCT rater) >= ?)", tally.MIN_RATERS)[0],
               "min_raters": tally.MIN_RATERS}
        if rid is not None:
            out["mine"] = self.n_voted(rid)
        return out

    def admin(self):
        rows = self.rows()
        votes = tally.first_votes(rows)
        raters = tally.per_rater(rows)
        everyone = self.q("SELECT id, name, device FROM raters ORDER BY id")
        listed = {x["rater"] for x in raters}
        raters += [{"rater": r["id"], "name": r["name"] or "", "votes": 0, "skips": 0,
                    "consistency": tally.consistency([]), "left": tally.left_share([]), "median_seconds": None}
                   for r in everyone if r["id"] not in listed]  # joined, no pair yet
        joined = {r["id"]: r["device"] for r in everyone}
        devices = collections.defaultdict(set)  # device -> raters seen on it (at join or at a vote)
        for rid, d in joined.items():
            if d:
                devices[d].add(rid)
        for r in rows:
            if r["device"]:
                devices[r["device"]].add(r["rater"])
        for x in raters:
            x["same_device"] = sorted({o for ids in devices.values() if x["rater"] in ids for o in ids} - {x["rater"]})
        return {"progress": self.progress(), "models": self.models, "summary": tally.summary(votes),
                "coverage": tally.coverage(votes, len(self.pairs)), "consistency": tally.consistency(rows),
                "left": tally.left_share(votes), "agreement": tally.agreement(votes), "raters": raters,
                "skips": dict(collections.Counter(SKIP_REASONS.get(r["skip_reason"], r["skip_reason"])
                                                  for r in rows if r["status"] == "skipped")),
                "reasons": [{"pair": r["pair_id"], "rater": r["rater_name"] or str(r["rater"]),
                             "overall_b": tally.b_side(r["overall"], r["left_model"]), "reason": r["reason"]}
                            for r in rows if r["status"] == "voted" and r["reason"]][-50:],
                "time": self.clock()}


# -------------------------------------------------------------------- HTTP
@web.middleware
async def headers(request, handler):
    try:
        resp = await handler(request)
    except web.HTTPException as e:
        resp = e
    resp.headers.setdefault("Content-Security-Policy", CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    if isinstance(resp, web.HTTPException):
        raise resp
    return resp


def make_app(store):
    app = web.Application(client_max_size=64 * 1024, middlewares=[headers])
    fails = collections.defaultdict(collections.deque)

    def failed(request):
        fails[request.remote].append(time.monotonic())

    def blocked(request):
        q = fails.get(request.remote)
        while q and q[0] < time.monotonic() - FAILS[1]:
            q.popleft()
        if q is not None and not q:
            del fails[request.remote]
        return bool(q) and len(q) >= FAILS[0]

    def err(status, message):
        return web.json_response({"error": message}, status=status)

    def rater_of(request):
        return store.rater(request.cookies.get(COOKIE))

    def device_of(request):
        return store.device(request.remote, request.headers.get("User-Agent", ""))

    async def body_of(request):
        if request.content_type != "application/json":
            raise Refused(415, "需要 JSON")
        try:
            b = await request.json()
        except ValueError:
            raise Refused(400, "请求格式不对") from None
        if not isinstance(b, dict):
            raise Refused(400, "请求格式不对")
        return b

    def page(name):
        async def h(request):
            return web.FileResponse(os.path.join(STATIC, name), headers={"Cache-Control": "no-cache",
                                                                       "Content-Type": "text/html; charset=utf-8"})
        return h

    async def static(request):
        name = request.match_info["name"]
        if name not in STATIC_FILES:
            raise web.HTTPNotFound()
        return web.FileResponse(os.path.join(STATIC, name), headers={"Cache-Control": "no-cache",
                                                                   "Content-Type": STATIC_FILES[name]})

    async def clip(request):
        if not rater_of(request):
            raise web.HTTPForbidden()
        name = request.match_info["name"]
        path = os.path.join(store.clips, name)
        if not CLIP_NAME.fullmatch(name) or not os.path.isfile(path):
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    async def join(request):
        if blocked(request):
            return err(429, "输错次数太多，请 10 分钟后再试")
        try:
            b = await body_of(request)
            r = store.join(str(b.get("code") or ""), b.get("name") or "", device_of(request))
        except Refused as e:
            if e.status == 403:
                failed(request)
            return err(e.status, e.message)
        resp = web.json_response({"ok": True, "resume": show_code(r["resume"])})
        resp.set_cookie(COOKIE, r["token"], max_age=180 * 86400, httponly=True, samesite="Lax", path="/")
        print(f"joined: rater {r['id']}", flush=True)
        return resp

    async def me(request):
        r = rater_of(request)
        return web.json_response({"joined": bool(r), "name": r["name"] if r else None,
                                  "resume": show_code(r["resume"]) if r else None})

    def with_rater(fn):
        async def h(request):
            r = rater_of(request)
            if not r:
                return err(401, "请先输入邀请码")
            try:
                return web.json_response(await fn(request, r))
            except Refused as e:
                return err(e.status, e.message)
        return h

    async def next_(request, r):
        return {"task": store.next(r["id"]), "progress": store.progress(r["id"])}

    async def vote(request, r):
        store.vote(r["id"], await body_of(request), device_of(request))
        return {"ok": True}

    async def skip(request, r):
        store.skip(r["id"], await body_of(request))
        return {"ok": True}

    async def progress(request, r):
        return store.progress(r["id"])

    async def admin(request):
        if blocked(request):
            return err(429, "输错次数太多，请 10 分钟后再试")
        if not same_secret(request.headers.get("X-Admin-Key", ""), store.admin_key):
            failed(request)
            return err(403, "管理密钥不对")
        return web.json_response(store.admin())

    app.router.add_get("/", page("index.html"))
    app.router.add_get("/admin", page("admin.html"))
    app.router.add_get("/static/{name}", static)
    app.router.add_get("/clip/{name}", clip)
    app.router.add_post("/api/join", join)
    app.router.add_get("/api/me", me)
    app.router.add_get("/api/next", with_rater(next_))
    app.router.add_post("/api/vote", with_rater(vote))
    app.router.add_post("/api/skip", with_rater(skip))
    app.router.add_get("/api/progress", with_rater(progress))
    app.router.add_get("/api/admin", admin)
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=18080)
    a = ap.parse_args(argv)
    store = Store(a.data)
    print(f"{len(store.pairs)} pairs, listening on {a.host}:{a.port}", flush=True)
    web.run_app(make_app(store), host=a.host, port=a.port, access_log=None, print=None)


if __name__ == "__main__":
    main()
