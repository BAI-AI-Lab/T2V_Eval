"use strict";
// Pure parts of the static vote page, shared with the tests (node): which pairs a person gets in which round and on
// which side, and the result code.
//
// Each person has their own link (#1, #2, ...). The pairs are split into two halves (the first and the second half of
// pairs.json's groups; a prompt's two samples sit in different halves). Persons 1-3 go through half A first, then half
// B; persons 4-6 half B first, then A (7-9 like 1-3, and so on). Persons of the same three see the same pairs in the
// same round, each in their own order, and a pair's first showings alternate sides across them. So when everyone does
// m pairs, about 2m pairs have three raters. A link without a number gets every pair in a random order.

const ROUND = 5; // new pairs per round
const REPEAT_EVERY = 2; // every second round adds one pair voted before, sides swapped

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function seedOf(text) {
  let h = 2166136261;
  for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return h >>> 0;
}

function shuffle(list, rand) {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

const short = (path) => path.replace(/^c\//, "").replace(/\.mp4$/, "");
const keyOf = (a, b) => [a, b].sort().join("|");

// The items of pairs.json as one list, and the order of new pairs for person p: within a group the two suites
// alternate, so a round mixes text-to-video and image-to-video.
function sequence(groups, p, sid) {
  const items = groups.flat();
  const idx = [];
  let at = 0;
  for (const g of groups) {
    const by = new Map();
    g.forEach((it, j) => {
      if (!by.has(it.suite)) by.set(it.suite, []);
      by.get(it.suite).push(at + j);
    });
    const lists = [...by.values()];
    const mixed = [];
    for (let k = 0; mixed.length < g.length; k++) for (const l of lists) if (k < l.length) mixed.push(l[k]);
    idx.push(mixed);
    at += g.length;
  }
  if (!(p >= 1)) return { items, seq: shuffle(idx.flat(), mulberry32(seedOf(sid))) };
  const h = Math.floor(groups.length / 2);
  const a = idx.slice(0, h).flat(), b = idx.slice(h).flat();
  return { items, seq: Math.floor((p - 1) / 3) % 2 === 0 ? a.concat(b) : b.concat(a) };
}

// The steps of round S.round: the next ROUND pairs of the person's sequence (around again once all are done), in an
// order of their own, plus every REPEAT_EVERY-th round one pair the person voted on at least 3 steps before. A pair
// the person has voted on comes back as a repeat (rep = that vote's step), with the sides swapped. Step: {i, flip,
// rep}: item i, left clip = clips[flip].
function buildRound(groups, S, rand) {
  const { items, seq } = sequence(groups, S.p, S.sid);
  const first = new Map(); // pair -> its first vote {k, l}
  const repeated = new Set();
  S.entries.forEach((e, k) => {
    const key = keyOf(e.l, e.r);
    if (e.a && !first.has(key)) first.set(key, { k, l: e.l });
    if (e.rep >= 0) repeated.add(e.rep);
  });
  const keyOfItem = (i) => keyOf(short(items[i].clips[0]), short(items[i].clips[1]));
  const swapped = (i, f) => ({ i, flip: short(items[i].clips[0]) === f.l ? 1 : 0, rep: f.k });
  const steps = [];
  for (let j = 0; j < ROUND && seq.length; j++) {
    const i = seq[(S.round * ROUND + j) % seq.length];
    const f = first.get(keyOfItem(i));
    if (f) steps.push(swapped(i, f));
    else steps.push({ i, flip: S.p >= 1 ? (i + S.p) % 2 : rand() < 0.5 ? 1 : 0, rep: -1 });
  }
  if (S.round % REPEAT_EVERY === REPEAT_EVERY - 1) {
    const here = new Set(steps.map((s) => keyOfItem(s.i)));
    const byKey = new Map(items.map((_, i) => [keyOfItem(i), i]));
    const pool = [...first.entries()].filter(([key, f]) => f.k <= S.entries.length - 3 && !repeated.has(f.k) &&
      !here.has(key) && byKey.has(key));
    if (pool.length) {
      const [key, f] = pool[Math.floor(rand() * pool.length)];
      steps.push(swapped(byKey.get(key), f));
    }
  }
  return shuffle(steps, rand);
}

function b64url(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// The result code of the entries from step `from` on. Vote: [left, right, at, sec, overall, quality, motion, prompt,
// rep, reason]; skip: [left, right, at, rep, why]; at = seconds from the session's start to the pair's showing.
function resultCode(S, from) {
  const e = S.entries.slice(from).map((x) => x.a ? [x.l, x.r, x.at, x.sec, ...x.a, x.rep, x.why] :
    [x.l, x.r, x.at, x.rep, x.skip]);
  const body = { v: 2, sid: S.sid, p: S.p, name: S.name, t0: S.t0, k: from, e };
  return "BV2-" + b64url(JSON.stringify(body));
}

if (typeof module !== "undefined") {
  module.exports = { ROUND, REPEAT_EVERY, mulberry32, seedOf, shuffle, short, keyOf, sequence, buildRound, b64url,
    resultCode };
}
