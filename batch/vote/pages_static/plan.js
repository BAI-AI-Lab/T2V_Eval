"use strict";
// Pure parts of the static vote page, shared with the tests (node): which pairs a seat sees in which order and on
// which side, and the result code.

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// The steps of a group of n pairs for group g and seat s (both from 1): the pairs in a seat-specific order, pair i's
// second clip on the left when i + s is odd (so a pair's raters alternate sides), then one of the first n - 3 pairs
// again with the sides swapped (at least 3 pairs after its first showing).
function plan(n, g, s) {
  const r = mulberry32(g * 1000 + s);
  const order = [...Array(n).keys()];
  for (let i = n - 1; i > 0; i--) {
    const j = Math.floor(r() * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  const out = order.map((i) => ({ i, flip: (i + s) % 2, rep: 0 }));
  if (n >= 4) {
    const j = Math.floor(r() * (n - 3));
    out.push({ i: out[j].i, flip: 1 - out[j].flip, rep: 1 });
  }
  return out;
}

function b64url(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function resultCode(S, n) {
  const body = { v: 1, sid: S.sid, name: S.name, g: S.g, s: S.s, t0: S.t0, n, votes: S.votes, skips: S.skips };
  return "BV1-" + b64url(JSON.stringify(body));
}

if (typeof module !== "undefined") module.exports = { mulberry32, plan, b64url, resultCode };
