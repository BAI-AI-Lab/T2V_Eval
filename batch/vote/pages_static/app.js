"use strict";
// Static blind vote (pages.py): no server; plan.js holds the order, sides and result code. The rater's group and seat fix which pairs they see, in which order and
// on which side; the answers become a result code that the rater sends back by chat (import_codes.py reads it).
// The page only knows clip file names; which clip is whose is not part of the site.

const ASPECTS = [
  ["overall", "整体", "如果只能留一个，你留哪个"],
  ["quality", "画面质量", "清晰度、美感、真实感、结构是否正常"],
  ["motion", "运动与物理", "动作自然、无闪烁跳变、符合物理"],
  ["prompt", "提示词遵循", "内容、动作、镜头是否照做；图生视频看是否忠于输入图"],
];
const SCALE = [[-2, "左明显好"], [-1, "左略好"], [0, "差不多"], [1, "右略好"], [2, "右明显好"]];
const WATCHED = 0.85; // share of a clip that must have played before it counts as seen
const SEATS = 6;
const KEY = "blind-vote-v1";

const $ = (id) => document.getElementById(id);
let DATA = null;
let S = null; // {v, sid, name, g, s, t0, build, pos, votes: [], skips: []}
let steps = [];
let seen = { l: false, r: false };
let shownAt = 0;
let storeOk = true;

function save() {
  try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) { storeOk = false; }
}
function loadSaved() {
  try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { storeOk = false; return null; }
}
function clearSaved() {
  try { localStorage.removeItem(KEY); } catch (e) { /* nothing saved */ }
}

const short = (path) => path.replace(/^c\//, "").replace(/\.mp4$/, "");

function sides(step) {
  const it = DATA.groups[S.g - 1][step.i];
  return { it, left: it.clips[step.flip], right: it.clips[1 - step.flip] };
}

function show(id) {
  for (const s of ["join", "task", "done"]) $(s).hidden = s !== id;
  $("noStore").hidden = storeOk;
}

function setProgress() {
  if (!S) { $("prog").textContent = ""; return; }
  const k = Math.min(S.pos + 1, steps.length);
  $("prog").textContent = `${S.name} · 第 ${S.g} 组 ${S.s} 号 · 第 ${k}/${steps.length} 对`;
}

function buildQuestions() {
  const box = $("questions");
  for (const [k, name, hint] of ASPECTS) {
    const fs = document.createElement("fieldset");
    fs.className = "q";
    const lg = document.createElement("legend");
    const b = document.createElement("b");
    b.textContent = name;
    const h = document.createElement("span");
    h.className = "hint";
    h.textContent = hint;
    lg.append(b, h);
    const opts = document.createElement("div");
    opts.className = "opts";
    for (const [v, label] of SCALE) {
      const id = `${k}_${v}`;
      const inp = document.createElement("input");
      Object.assign(inp, { type: "radio", name: k, value: String(v), id });
      const lab = document.createElement("label");
      lab.htmlFor = id;
      lab.textContent = label;
      if (v === 0) lab.className = "mid";
      opts.append(inp, lab);
    }
    fs.append(lg, opts);
    box.append(fs);
  }
  box.addEventListener("change", update);
}

function answers() {
  return ASPECTS.map(([k]) => {
    const c = document.querySelector(`input[name="${k}"]:checked`);
    return c ? Number(c.value) : null;
  });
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
  const a = answers();
  const missing = ASPECTS.filter((_, i) => a[i] === null).map(([, name]) => name);
  const need = [];
  if (!seen.l || !seen.r) need.push("看完两个视频");
  if (missing.length) need.push(`回答：${missing.join("、")}`);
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
  setProgress();
  if (S.pos >= steps.length) { finish(false); return; }
  const { it, left, right } = sides(steps[S.pos]);
  seen = { l: false, r: false };
  $("voteForm").reset();
  if ($("skipBox")) $("skipBox").open = false; // (an index.html cached from before has none)
  $("voteErr").textContent = "";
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
  window.scrollTo(0, 0);
}


function finish(early, stale) {
  setProgress();
  const left = steps.length - S.pos;
  $("doneTitle").textContent = stale ? "上次的结果码" : left > 0 ? "结果码（还没评完）" : "评完了，谢谢！";
  $("code").value = resultCode(S, S.n || steps.length);
  $("copied").textContent = "";
  $("doneSummary").textContent = `${S.name} · 第 ${S.g} 组 ${S.s} 号 · 已评 ${S.votes.length} 对` +
    (S.skips.length ? `，跳过 ${S.skips.length} 对` : "") + (left > 0 ? `，还剩 ${left} 对` : "");
  $("backBox").hidden = !(early && left > 0);
  if ($("freshBox")) $("freshBox").hidden = !stale;
  show("done");
  window.scrollTo(0, 0);
}

function start(name, g, s) {
  const id = new Uint8Array(6);
  crypto.getRandomValues(id);
  S = { v: 1, sid: [...id].map((b) => b.toString(16).padStart(2, "0")).join(""), name, g, s, t0: Date.now(),
    build: DATA.build, pos: 0, votes: [], skips: [] };
  steps = plan(DATA.groups[g - 1].length, g, s);
  S.n = steps.length;
  save();
  go();
}

async function main() {
  buildQuestions();
  if (window.innerWidth < 760) $("narrow").hidden = false;
  try {
    const r = await fetch("pairs.json", { cache: "no-cache" });
    DATA = await r.json();
  } catch (e) {
    show("join");
    $("joinErr").textContent = "题目没有加载出来，请刷新页面重试";
    return;
  }
  for (let g = 1; g <= DATA.groups.length; g++) $("group").append(new Option(`第 ${g} 组`, String(g)));
  if ($("perGroup")) $("perGroup").textContent = String(plan(DATA.groups[0].length, 1, 1).length);
  for (let s = 1; s <= SEATS; s++) $("seat").append(new Option(`${s} 号`, String(s)));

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
    const name = $("name").value.trim();
    if (!name) { $("joinErr").textContent = "请填名字"; return; }
    start(name, Number($("group").value), Number($("seat").value));
  });

  $("voteForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    if ($("submit").disabled || !S) return;
    const step = steps[S.pos];
    const { left, right } = sides(step);
    S.votes.push({ l: short(left), r: short(right), a: answers(), sec: Math.round((Date.now() - shownAt) / 1000),
      why: $("reason").value.trim().slice(0, 300), rep: step.rep, vw: window.innerWidth, vh: window.innerHeight });
    S.pos++;
    save();
    go();
  });

  $("skip").addEventListener("click", () => {
    if (!S || Date.now() - shownAt < 1000) return; // a double click must not skip the next pair unseen
    const step = steps[S.pos];
    const { left, right } = sides(step);
    S.skips.push({ l: short(left), r: short(right), why: $("skipWhy").value, rep: step.rep });
    S.pos++;
    save();
    go();
  });

  $("finishEarly").addEventListener("click", () => finish(true));
  if ($("fresh")) $("fresh").addEventListener("click", () => {
    if (!confirm("结果码已经发出去了吗？清掉以后就找不回来了。")) return;
    clearSaved();
    location.reload();
  });
  $("back").addEventListener("click", go);
  $("copy").addEventListener("click", async () => {
    const code = $("code").value;
    try {
      await navigator.clipboard.writeText(code);
      $("copied").textContent = "已复制，去微信粘贴发送";
    } catch (e) {
      $("code").focus();
      $("code").select();
      const ok = document.execCommand && document.execCommand("copy");
      $("copied").textContent = ok ? "已复制，去微信粘贴发送" : "自动复制失败：结果码已选中，请手动复制";
    }
  });

  const old = loadSaved();
  const stale = old && old.v === 1 && old.build !== DATA.build;
  if (old && old.v === 1 && (stale || DATA.groups[old.g - 1])) {
    S = old;
    if (stale) {
      // the site was rebuilt since: the saved progress belongs to other groups or sides, so it is sent as it is
      steps = new Array(S.pos);
      $("resumeText").textContent = `题目已经更新。上次的进度（${S.name}，第 ${S.g} 组 ${S.s} 号，已评 ${S.pos} 对）` +
        "请先生成结果码发给负责人，再清掉重新开始。";
      $("resumeGo").textContent = "生成上次的结果码";
      $("resumeGo").addEventListener("click", () => finish(false, true));
    } else {
      steps = plan(DATA.groups[S.g - 1].length, S.g, S.s);
      $("resumeText").textContent = `上次的进度：${S.name}，第 ${S.g} 组 ${S.s} 号，已评 ${S.votes.length + S.skips.length}/${steps.length} 对。`;
      $("resumeGo").addEventListener("click", go);
    }
    $("resumeBox").hidden = false;
    $("joinForm").hidden = true;
    $("restart").addEventListener("click", () => {
      if (!confirm("清掉上次的进度重新开始？没发出去的结果会丢失。")) return;
      clearSaved();
      S = null;
      $("resumeBox").hidden = true;
      $("joinForm").hidden = false;
    });
  }
  show("join");
}

main();
