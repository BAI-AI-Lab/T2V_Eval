"use strict";
// Static blind vote (pages.py): no server. plan.js decides which pairs come in which round and on which side; the
// answers become a short result code per round that the rater sends by chat (import_codes.py reads it).
// The page only knows clip file names; which clip is whose is not part of the site.

const ASPECTS = [
  ["overall", "整体", "如果只能留一个，你留哪个"],
  ["quality", "画面质量", "清晰度、美感、真实感、结构是否正常"],
  ["motion", "运动与物理", "动作自然、无闪烁跳变、符合物理"],
  ["prompt", "提示词遵循", "内容、动作、镜头是否照做；图生视频看是否忠于输入图"],
];
const SCALE = ["左明显好", "左略好", "差不多", "右略好", "右明显好"]; // slider -2 .. 2
const WATCHED = 0.85; // share of a clip that must have played before it counts as seen
const SUGGESTED = 40; // pairs per person for every pair to get three raters
const KEY_BASE = "blind-vote-v2";
let KEY = KEY_BASE; // one saved progress per link number, so people sharing a browser keep theirs

const $ = (id) => document.getElementById(id);
let DATA = null;
let S = null; // {v, sid, p, name, t0, build, round, cur: [steps], pos, entries: [], sent}
let P = 0; // the person number of this link (#1, #2, ...)
let seen = { l: false, r: false };
let touched = {};
let shownAt = 0;
let storeOk = true;

function save() {
  try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) { storeOk = false; }
}
function loadSaved() {
  try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { storeOk = false; return null; }
}

function show(id) {
  for (const s of ["join", "task", "done"]) $(s).hidden = s !== id;
  $("noStore").hidden = storeOk;
  window.scrollTo(0, 0);
}

const voted = () => S.entries.filter((e) => e.a).length;

function setProgress() {
  if (!S) { $("prog").textContent = ""; return; }
  const inRound = S.cur.length ? ` · 本轮 ${Math.min(S.pos + 1, S.cur.length)}/${S.cur.length}` : "";
  $("prog").textContent = `${S.name}（${S.p} 号）· 第 ${S.round + 1} 轮${inRound} · 已评 ${voted()} 对`;
}

function buildSliders() {
  const box = $("questions");
  for (const [k, name, hint] of ASPECTS) {
    const row = document.createElement("div");
    row.className = "sl";
    const head = document.createElement("div");
    head.className = "sl-head";
    const b = document.createElement("b");
    b.textContent = name;
    const h = document.createElement("span");
    h.className = "hint";
    h.textContent = hint;
    const val = document.createElement("span");
    val.className = "sl-val";
    val.id = `v_${k}`;
    head.append(b, h, val);
    const inp = document.createElement("input");
    Object.assign(inp, { type: "range", min: "-2", max: "2", step: "1", value: "0", id: `s_${k}` });
    inp.setAttribute("aria-label", name);
    const ticks = document.createElement("div");
    ticks.className = "sl-ticks";
    for (const t of SCALE) {
      const s = document.createElement("span");
      s.textContent = t;
      ticks.append(s);
    }
    // a thumb resting in the middle is not an answer: each slider counts once clicked, dragged or moved with the keys,
    // even when that leaves it in the middle (which fires no input event). Tabbing past it, a scroll that starts on it
    // (pointercancel, no pointerup), or a drag from elsewhere that ends over it (no pointerdown on it) does not count.
    const touch = () => {
      touched[k] = true;
      inp.classList.remove("unset");
      val.textContent = SCALE[Number(inp.value) + 2];
      update();
    };
    let down = false;
    inp.addEventListener("pointerdown", () => { down = true; });
    inp.addEventListener("pointerup", () => {
      if (down) touch();
    });
    // (after the slider's own handler: a press on the slider released elsewhere does not stay armed)
    for (const ev of ["pointerup", "pointercancel"]) document.addEventListener(ev, () => { down = false; });
    for (const ev of ["click", "input", "change"]) inp.addEventListener(ev, touch);
    inp.addEventListener("keydown", (ev) => {
      if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"].includes(ev.key)) touch();
    });
    row.append(head, inp, ticks);
    box.append(row);
  }
}

function resetSliders() {
  touched = {};
  for (const [k] of ASPECTS) {
    const inp = $(`s_${k}`);
    inp.value = "0";
    inp.classList.add("unset");
    $(`v_${k}`).textContent = "";
  }
}

function playedShare(v) {
  if (!v.duration || !isFinite(v.duration)) return 0;
  let t = 0;
  for (let i = 0; i < v.played.length; i++) t += v.played.end(i) - v.played.start(i);
  return t / v.duration;
}

function checkSeen(side) {
  const v = side === "l" ? $("vl") : $("vr");
  if (!seen[side] && playedShare(v) >= WATCHED) {
    seen[side] = true;
    const cap = side === "l" ? $("sl") : $("sr");
    cap.textContent = "已看完";
    cap.classList.add("ok");
    update();
  }
}

function update() {
  const missing = ASPECTS.filter(([k]) => !touched[k]).map(([, name]) => name);
  const need = [];
  if (!seen.l || !seen.r) need.push("看完两个视频");
  if (missing.length) need.push(`拖动：${missing.join("、")}`);
  $("need").textContent = need.length ? `还需要${need.join("；")}` : "";
  $("submit").disabled = need.length > 0;
}

function playBoth() {
  for (const v of [$("vl"), $("vr")]) {
    v.currentTime = 0;
    v.play().catch(() => {});
  }
}

function sides(step) {
  const it = DATA.items[step.i];
  return { it, left: it.clips[step.flip], right: it.clips[1 - step.flip] };
}

function newRound() {
  S.cur = buildRound(DATA.groups, S, mulberry32(seedOf(`${S.sid}:${S.round}`)));
  S.pos = 0;
  save();
}

// The site was rebuilt (new sides or fewer pairs). Dealing the current round again would bring back the pairs just
// answered as repeats, so a round already started ends where it is (its code comes next) and the next round is dealt
// from the new site. Not saved here: a reload works it out the same way, and two open tabs with different copies of
// the site do not keep reloading each other.
function rebuilt() {
  S.build = DATA.build;
  if (S.pos === 0) {
    S.cur = buildRound(DATA.groups, S, mulberry32(seedOf(`${S.sid}:${S.round}`)));
  } else {
    S.cur = S.cur.slice(0, S.pos);
  }
}

function go() {
  if (S.cur.slice(S.pos).some((st) => !DATA.items[st.i])) rebuilt();
  if (!S.cur.length || S.pos >= S.cur.length) { roundDone(false); return; }
  setProgress();
  const { it, left, right } = sides(S.cur[S.pos]);
  seen = { l: false, r: false };
  $("voteForm").reset();
  resetSliders();
  $("skipBox").open = false;
  for (const c of [$("sl"), $("sr")]) {
    c.textContent = "还没看完";
    c.classList.remove("ok");
  }
  $("suite").textContent = it.suite;
  $("promptText").textContent = it.prompt;
  if (it.image) {
    $("img").src = it.image;
    $("imgBox").hidden = false;
  } else {
    $("img").removeAttribute("src");
    $("imgBox").hidden = true;
  }
  let ready = 0;
  for (const [v, src] of [[$("vl"), left], [$("vr"), right]]) {
    v.oncanplaythrough = () => {
      v.oncanplaythrough = null;
      if (++ready === 2) playBoth();
    };
    v.src = src;
    v.load();
  }
  shownAt = Date.now();
  update();
  show("task");
}

function record(extra) {
  const step = S.cur[S.pos];
  const { left, right } = sides(step);
  S.entries.push({ l: short(left), r: short(right), at: Math.round((shownAt - S.t0) / 1000), rep: step.rep,
    ...extra });
  S.pos++;
  save();
  go();
}

function showCode(from) {
  const pending = S.entries.length - from;
  $("codeBox").hidden = pending === 0;
  $("nothing").hidden = pending > 0;
  $("code").value = pending ? resultCode(S, from) : "";
  $("copied").textContent = "";
}

// Round finished (or the rater stopped early): the code of everything not copied yet, and the next round.
function roundDone(early) {
  setProgress();
  const left = S.cur.length - S.pos;
  $("doneTitle").textContent = left > 0 ? "先生成结果码" : `第 ${S.round + 1} 轮完成，谢谢！`;
  const n = voted();
  $("doneSummary").textContent = `${S.name} · 已评 ${n} 对` +
    (n < SUGGESTED ? `（建议评满 ${SUGGESTED} 对，每轮约 3 分钟）` : "，已经评满建议的数量，非常感谢！");
  showCode(S.sent || 0);
  $("back").hidden = !(early && left > 0);
  $("more").hidden = left > 0;
  show("done");
}

function start(name) {
  const id = new Uint8Array(6);
  crypto.getRandomValues(id);
  S = { v: 2, sid: [...id].map((b) => b.toString(16).padStart(2, "0")).join(""), p: P, name, t0: Date.now(),
    build: DATA.build, round: 0, cur: [], pos: 0, entries: [], sent: 0 };
  newRound();
  go();
}

async function main() {
  window.addEventListener("hashchange", () => location.reload()); // another link number typed into an open tab
  buildSliders();
  if (window.innerWidth < 760) $("narrow").hidden = false;
  const m = /^#(\d{1,2})(?!\d)/.exec(location.hash); // (a chat app may glue punctuation to the end of the link)
  P = m ? Number(m[1]) : 0;
  KEY = `${KEY_BASE}:${P}`;
  if (P < 1) {
    show("join");
    $("joinForm").hidden = true;
    $("joinErr").textContent = "链接不完整：请用负责人发给你的链接（末尾带 #编号，比如 #1）。";
    return;
  }
  try {
    const r = await fetch("pairs.json", { cache: "no-cache" });
    DATA = await r.json();
    DATA.items = DATA.groups.flat();
  } catch (e) {
    show("join");
    $("joinForm").hidden = true;
    $("joinErr").textContent = "题目没有加载出来，请刷新页面重试";
    return;
  }

  for (const [side, v] of [["l", $("vl")], ["r", $("vr")]]) {
    v.addEventListener("timeupdate", () => checkSeen(side));
    v.addEventListener("ended", () => checkSeen(side));
    v.addEventListener("error", () => {
      (side === "l" ? $("sl") : $("sr")).textContent = "视频加载失败，可以刷新页面重试，或者跳过这一对";
    });
  }
  $("replay").addEventListener("click", playBoth);

  $("joinForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (S) return; // progress saved for this link: only 继续 (the form is hidden then)
    const name = $("name").value.trim();
    if (!name) { $("joinErr").textContent = "请填名字"; return; }
    start(name);
  });

  $("voteForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    if ($("submit").disabled || !S) return;
    record({ sec: Math.round((Date.now() - shownAt) / 1000),
      a: ASPECTS.map(([k]) => Number($(`s_${k}`).value)), why: $("reason").value.trim().slice(0, 300) });
  });

  $("skip").addEventListener("click", () => {
    if (!S || Date.now() - shownAt < 1000) return; // a double click must not skip the next pair unseen
    record({ skip: $("skipWhy").value });
  });

  $("finishEarly").addEventListener("click", () => roundDone(true));
  $("back").addEventListener("click", go);
  $("more").addEventListener("click", () => {
    S.round++;
    newRound();
    go();
  });
  $("showAll").addEventListener("click", () => {
    showCode(0);
    $("copied").textContent = "这是全部记录的结果码（包括发过的，重复发没关系）";
  });
  $("copy").addEventListener("click", async () => {
    const code = $("code").value;
    const upTo = S.entries.length;
    let ok = false;
    try {
      await navigator.clipboard.writeText(code);
      ok = true;
    } catch (e) {
      $("code").focus();
      $("code").select();
      ok = !!(document.execCommand && document.execCommand("copy"));
    }
    if (ok) {
      S.sent = Math.max(S.sent || 0, upTo); // the next code starts after what was copied
      save();
    }
    $("copied").textContent = ok ? "已复制，去微信粘贴发送" : "自动复制失败：结果码已选中，请手动复制";
  });
  window.addEventListener("storage", (ev) => {
    if (ev.key === KEY) location.reload(); // the page is open in another tab too: follow the newest state
  });

  const old = loadSaved();
  if (old && old.v === 2 && old.p === P) {
    S = old;
    if (S.build !== DATA.build) rebuilt();
    $("resumeText").textContent = `${S.name}，欢迎回来：已评 ${voted()} 对。`;
    $("resumeBox").hidden = false;
    $("joinForm").hidden = true;
    $("resumeGo").addEventListener("click", go);
  }
  show("join");
}

main();
