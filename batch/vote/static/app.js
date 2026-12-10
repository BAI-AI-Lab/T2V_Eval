"use strict";
// Rater page of the blind vote (server.py). The page only knows "left" and "right"; which run is where stays on the
// server. Answers go back as -2 (left much better) .. 2 (right much better).

const ASPECTS = [
  ["overall", "整体", "如果只能留一个，你留哪个"],
  ["quality", "画面质量", "清晰度、美感、真实感、结构是否正常"],
  ["motion", "运动与物理", "动作自然、无闪烁跳变、符合物理"],
  ["prompt", "提示词遵循", "内容、动作、镜头是否照做；图生视频看是否忠于输入图"],
];
const SCALE = [[-2, "左明显好"], [-1, "左略好"], [0, "差不多"], [1, "右略好"], [2, "右明显好"]];
const WATCHED = 0.85; // share of a clip that must have played before it counts as seen

const $ = (id) => document.getElementById(id);
let task = null;
let seen = { l: false, r: false };

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, { credentials: "same-origin", cache: "no-store", ...opt });
  let data = {};
  try { data = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) {
    const err = new Error(data.error || `出错了（${r.status}），请刷新页面`);
    err.status = r.status;
    throw err;
  }
  return data;
}

let resume = null;

function show(id) {
  for (const s of ["join", "task", "done"]) $(s).hidden = s !== id;
  $("resumeBox").hidden = id === "join" || !resume;
  if (resume) $("resume").textContent = resume;
}

function setProgress(p) {
  if (!p) return;
  const mine = p.mine === undefined ? "" : `你已评 ${p.mine} 对 · `;
  $("prog").textContent = `${mine}全站 ${p.votes} 票 · ${p.full}/${p.pairs} 对已有 ${p.min_raters} 票`;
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
  const out = {};
  for (const [k] of ASPECTS) {
    const c = document.querySelector(`input[name="${k}"]:checked`);
    out[k] = c ? Number(c.value) : null;
  }
  return out;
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
  const missing = ASPECTS.filter(([k]) => a[k] === null).map(([, name]) => name);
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

function load(t) {
  task = t;
  seen = { l: false, r: false };
  $("voteForm").reset();
  $("voteErr").textContent = "";
  for (const c of [$("sl"), $("sr")]) {
    c.textContent = "还没看完";
    c.classList.remove("ok");
  }
  $("suite").textContent = t.suite;
  $("promptText").textContent = t.prompt;
  if (t.image) {
    $("img").src = t.image;
    $("imgBox").hidden = false;
  } else {
    $("img").removeAttribute("src");
    $("imgBox").hidden = true;
  }
  let ready = 0;
  for (const [v, src] of [[$("vl"), t.left], [$("vr"), t.right]]) {
    v.oncanplaythrough = () => {
      v.oncanplaythrough = null;
      if (++ready === 2) playBoth();
    };
    v.src = src;
    v.load();
  }
  update();
  show("task");
  window.scrollTo(0, 0);
}

async function next() {
  try {
    const r = await api("api/next");
    setProgress(r.progress);
    if (r.task) load(r.task);
    else show("done");
  } catch (e) {
    if (e.status === 401) show("join");
    else $("voteErr").textContent = e.message;
  }
}

async function start() {
  buildQuestions();
  if (window.innerWidth < 760) $("narrow").hidden = false;
  for (const [side, v] of [["l", $("vl")], ["r", $("vr")]]) {
    v.addEventListener("timeupdate", () => checkSeen(side));
    v.addEventListener("ended", () => checkSeen(side));
    v.addEventListener("error", () => {
      (side === "l" ? $("sl") : $("sr")).textContent = "视频加载失败，可以刷新页面重试，或者跳过这一对";
    });
  }
  $("replay").addEventListener("click", playBoth);

  $("joinForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    $("joinErr").textContent = "";
    try {
      const r = await api("api/join", { code: $("code").value, name: $("name").value });
      resume = r.resume;
      next();
    } catch (e) {
      $("joinErr").textContent = e.message;
    }
  });

  $("voteForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if ($("submit").disabled || !task) return;
    $("submit").disabled = true;
    try {
      await api("api/vote", {
        id: task.id, ...answers(), reason: $("reason").value,
        ended_left: seen.l, ended_right: seen.r,
        viewport_w: window.innerWidth, viewport_h: window.innerHeight,
      });
      next();
    } catch (e) {
      $("voteErr").textContent = e.message;
      update();
    }
  });

  $("skip").addEventListener("click", async () => {
    if (!task) return;
    try {
      await api("api/skip", { id: task.id, reason: $("skipWhy").value });
      next();
    } catch (e) {
      $("voteErr").textContent = e.message;
    }
  });

  try {
    const me = await api("api/me");
    resume = me.resume;
    if (me.joined) next();
    else show("join");
  } catch (e) {
    show("join");
    $("joinErr").textContent = e.message;
  }
}

start();
