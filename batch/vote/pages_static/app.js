"use strict";
// Static blind vote (pages.py): no server. plan.js decides which pairs a person gets, in which order and on which
// side; the answers become a result file (txt) that the rater sends by chat (import_codes.py reads it).
// The page only knows clip file names; which clip is whose is not part of the site.

const ASPECTS = [
  ["overall", "整体", "如果只能留一个，你留哪个"],
  ["quality", "画面质量", "清晰度、美感、真实感、结构是否正常"],
  ["motion", "运动与物理", "动作自然、无闪烁跳变、符合物理"],
  ["prompt", "提示词遵循", "内容、动作、镜头是否照做；图生视频看是否忠于输入图"],
];
const SCALE = ["左明显好", "左略好", "差不多", "右略好", "右明显好"]; // slider -2 .. 2
const WATCHED = 0.85; // share of a clip that must have played before it counts as seen
const KEY_BASE = "blind-vote-v3";
let KEY = KEY_BASE; // one saved progress per link number, so people sharing a browser keep theirs

const $ = (id) => document.getElementById(id);
let DATA = null;
let S = null; // {v, sid, p, name, t0, build, entries: []}; the step shown is entries.length
let PLAN = []; // the person's steps (plan.js planOf)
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

function setProgress() {
  const at = Math.min(S.entries.length + 1, PLAN.length);
  $("prog").textContent = `${S.name}（${S.p} 号）· 第 ${at} / ${PLAN.length} 对`;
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

function go() {
  if (S.entries.length >= PLAN.length) { finished(); return; }
  setProgress();
  const { it, left, right } = sidesOf(DATA.items, PLAN[S.entries.length], S.entries);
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
  const { left, right } = sidesOf(DATA.items, PLAN[S.entries.length], S.entries);
  S.entries.push({ l: short(left), r: short(right), at: Math.round((shownAt - S.t0) / 1000), ...extra });
  save();
  go();
}

const totalOf = () => Math.max(PLAN.length, S.entries.length);

function fileName() {
  const name = S.name.replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 20);
  return `盲评结果_${S.p}号_${name}_${S.entries.length}对.txt`;
}

// The result file, as a download; its text also sits in a box (closed) for browsers that cannot save files.
function download() {
  const text = resultText(S, totalOf());
  $("resultText").value = text;
  const url = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/plain;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName();
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  $("saved").textContent = `已下载「${a.download}」（在浏览器的下载文件夹里），把这个文件用微信发给负责人。` +
    "没看到文件的话，点下面「下载不了？」复制文字发送。";
}

// All pairs done, or the rater stopped for now: the result file of everything so far.
function finished() {
  setProgress();
  const all = S.entries.length >= PLAN.length;
  $("doneTitle").textContent = all ? "全部评完，谢谢！" : "先下载已评的结果";
  $("doneSummary").textContent = all ? `一共 ${PLAN.length} 对。` :
    `已评 ${S.entries.length} / ${PLAN.length} 对。进度保存在这个浏览器里，以后用同一个链接打开可以接着评，评完再下载一次完整的。`;
  $("back").hidden = all;
  $("saved").textContent = "";
  $("resultText").value = resultText(S, totalOf());
  $("fallback").open = /MicroMessenger/i.test(navigator.userAgent); // (no downloads there)
  show("done");
}

// Whether the saved answers are the steps of the plan (same pairs, step by step).
function fits() {
  return S.entries.every((e, k) => {
    const it = PLAN[k] && DATA.items[PLAN[k].i];
    return it && keyOf(short(it.clips[0]), short(it.clips[1])) === keyOf(e.l, e.r);
  });
}

// Answers left by the earlier page (rounds, codes) under this link number: offered as a result file of their own.
function oldVersion() {
  let v2 = null;
  try { v2 = JSON.parse(localStorage.getItem(`blind-vote-v2:${P}`) || "null"); } catch (e) { return; }
  if (!v2 || !Array.isArray(v2.entries) || !v2.entries.length || !v2.sid) return;
  $("oldBox").hidden = false;
  $("oldText").textContent = `这个浏览器里还有旧版页面评的 ${v2.entries.length} 对。`;
  $("oldGo").addEventListener("click", () => {
    const text = resultText(v2, v2.entries.length);
    const url = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `盲评结果_${P}号_旧版_${v2.entries.length}对.txt`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  });
}

function start(name) {
  const id = new Uint8Array(6);
  crypto.getRandomValues(id);
  S = { v: 3, sid: [...id].map((b) => b.toString(16).padStart(2, "0")).join(""), p: P, name, t0: Date.now(),
    build: DATA.build, entries: [] };
  PLAN = planOf(DATA.groups, P, S.sid);
  save();
  go();
}

async function main() {
  window.addEventListener("hashchange", () => location.reload()); // another link number typed into an open tab
  buildSliders();
  if (window.innerWidth < 760) $("narrow").hidden = false;
  if (/MicroMessenger/i.test(navigator.userAgent)) $("wechat").hidden = false; // cannot save files there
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

  $("total").textContent = planOf(DATA.groups, P, "0".repeat(12)).length;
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
    record({ sec: Math.max(0, Math.round((Date.now() - shownAt) / 1000)),
      a: ASPECTS.map(([k]) => Number($(`s_${k}`).value)), why: $("reason").value.trim().slice(0, 300) });
  });

  $("skip").addEventListener("click", () => {
    if (!S || Date.now() - shownAt < 1000) return; // a double click must not skip the next pair unseen
    record({ skip: $("skipWhy").value });
  });

  $("finishEarly").addEventListener("click", finished);
  $("back").addEventListener("click", go);
  $("download").addEventListener("click", download);
  $("copyText").addEventListener("click", async () => {
    let ok = false;
    try {
      await navigator.clipboard.writeText($("resultText").value);
      ok = true;
    } catch (e) {
      $("resultText").focus();
      $("resultText").select();
      ok = !!(document.execCommand && document.execCommand("copy"));
    }
    $("copiedText").textContent = ok ? "已复制，去微信粘贴发送" : "自动复制失败：文字已选中，请手动复制";
  });
  window.addEventListener("storage", (ev) => {
    if (ev.key === KEY) location.reload(); // the page is open in another tab too: follow the newest state
  });

  oldVersion();
  const old = loadSaved();
  if (old && old.v === 3 && old.p === P && Array.isArray(old.entries)) {
    S = old;
    PLAN = planOf(DATA.groups, P, S.sid); // (the same steps again: drawn from the session id)
    if (!fits()) {
      // the site's pairs changed under the saved progress: what was done goes out as it is, nothing more on top
      PLAN = [];
      finished();
      $("prog").textContent = `${S.name}（${S.p} 号）`;
      $("doneTitle").textContent = "题目有更新";
      $("doneSummary").textContent = `已评 ${S.entries.length} 对：请下载结果发给负责人，再问一下怎么继续。`;
      return;
    }
    $("resumeText").textContent = `${S.name}，欢迎回来：已评 ${Math.min(S.entries.length, PLAN.length)} / ${PLAN.length} 对。`;
    $("resumeBox").hidden = false;
    $("joinForm").hidden = true;
    $("resumeGo").addEventListener("click", go);
  }
  show("join");
}

main();
