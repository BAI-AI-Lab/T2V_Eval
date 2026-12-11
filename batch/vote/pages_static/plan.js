"use strict";
// Pure parts of the static vote page, shared with the tests (node): which pairs a person gets, in which order and on
// which side, and the result file.
//
// Each person has their own link (#1, #2, ...). The pairs are split into two halves (the first and the second half of
// pairs.json's groups; a prompt's two samples sit in different halves). Persons 1-3 get half A, persons 4-6 half B
// (7-9 like 1-3, and so on), each in an order of their own, and a pair's sides alternate across the three. So when the
// six are done, every pair has three raters. A few pairs come back later with the sides swapped (a consistency check).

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
  if (!(p >= 1)) return { items, seq: shuffle(idx.flat(), mulberry32(seedOf(sid))), half: Math.ceil(items.length / 2) };
  const h = Math.floor(groups.length / 2);
  const a = idx.slice(0, h).flat(), b = idx.slice(h).flat();
  const first = Math.floor((p - 1) / 3) % 2 === 0 ? a : b;
  return { items, seq: first === a ? a.concat(b) : b.concat(a), half: first.length };
}

const BLOCK = 10; // new pairs between two repeats

// All the steps of person p: their half (the first half of their sequence) in blocks of BLOCK, each block in an order
// drawn from the session id, and from the second block on one pair of the block before again, in the second half of
// the block (so at least half a block after it). Step: {i, flip, rep}: item i, left clip = clips[flip]; rep >= 0: a
// repeat of step rep, shown with the sides of that step's answer swapped (see sidesOf).
function planOf(groups, p, sid) {
  const { seq, half } = sequence(groups, p, sid);
  const mine = seq.slice(0, half); // (the halves may differ in size)
  const rand = mulberry32(seedOf(`${sid}:plan`));
  const steps = [];
  for (let b = 0; b * BLOCK < mine.length; b++) {
    const block = shuffle(mine.slice(b * BLOCK, (b + 1) * BLOCK), rand)
      .map((i) => ({ i, flip: p >= 1 ? (i + p) % 2 : rand() < 0.5 ? 1 : 0, rep: -1 }));
    if (b > 0) {
      const prev = []; // the new pairs of the block before
      for (let k = steps.length - 1; k >= 0 && prev.length < BLOCK; k--) if (steps[k].rep < 0) prev.push(k);
      const o = prev[Math.floor(rand() * prev.length)];
      const half = Math.ceil(block.length / 2);
      block.splice(half + Math.floor(rand() * (block.length - half + 1)), 0,
        { i: steps[o].i, flip: 1 - steps[o].flip, rep: o });
    }
    steps.push(...block);
  }
  return steps;
}

// The left and right clip of a step: a repeat swaps the sides of the answer it repeats (as it was shown, whatever the
// plan says), a repeat of a skipped pair is shown as planned.
function sidesOf(items, step, entries) {
  const it = items[step.i];
  const o = step.rep >= 0 ? entries[step.rep] : null;
  const flip = o && o.a ? (short(it.clips[0]) === o.r ? 0 : 1) : step.flip;
  return { it, left: it.clips[flip], right: it.clips[1 - flip] };
}

const oneLine = (text) => String(text == null ? "" : text).replace(/[\t\n\v\f\r\x1c-\x1e\x85\u2028\u2029]+/g, " ").trim();

// The result file: a header line with the session (JSON), a line naming the columns, and one line per step. Fields
// are separated by tabs and none but the last (the reason) holds spaces, so the text still reads when a chat app
// turns the tabs into spaces. Answers -2 (left much better) .. 2 (right much better); "-" for none.
function resultText(S, total) {
  const head = { v: 3, sid: S.sid, p: S.p, name: oneLine(S.name), t0: S.t0, n: S.entries.length, of: total };
  const lines = [
    `#BV3 ${JSON.stringify(head)}`,
    `# 视频盲评结果（${S.p} 号），已评 ${S.entries.length}/${total} 对。打分 -2 左明显好 … 0 差不多 … 2 右明显好`,
    "# 步骤\t左\t右\t出现(秒)\t用时(秒)\t整体\t画面质量\t运动与物理\t提示词遵循\t跳过\t理由",
  ];
  S.entries.forEach((e, k) => {
    const a = e.a ? e.a.map(String) : ["-", "-", "-", "-"];
    lines.push([k, e.l, e.r, e.at, e.a ? e.sec : "-", ...a, e.a ? "-" : e.skip, oneLine(e.why)].join("\t"));
  });
  return lines.join("\n") + "\n";
}

if (typeof module !== "undefined") {
  module.exports = { BLOCK, mulberry32, seedOf, shuffle, short, keyOf, sequence, planOf, sidesOf, oneLine,
    resultText };
}
