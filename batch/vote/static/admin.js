"use strict";
// Admin page: open /admin#k=<key from private/admin.txt>. The key stays in the fragment (never sent in a URL) and goes
// to the server in a header.

const $ = (id) => document.getElementById(id);
const ZH = { overall: "整体", quality: "画面质量", motion: "运动与物理", prompt: "提示词遵循" };
const SUITE = { t2v: "文生视频", i2v: "图生视频", all: "全部" };
const pct = (x) => (x === null || x === undefined ? "—" : `${Math.round(100 * x)}%`);

function key() {
  const m = location.hash.match(/k=([^&]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

function table(head, rows, numeric) {
  const t = document.createElement("table");
  const tr = t.insertRow();
  head.forEach((h, i) => {
    const th = document.createElement("th");
    th.textContent = h;
    if (numeric && numeric[i]) th.className = "n";
    tr.append(th);
  });
  for (const r of rows) {
    const row = t.insertRow();
    r.forEach((c, i) => {
      const td = row.insertCell();
      td.textContent = c;
      if (numeric && numeric[i]) td.className = "n";
    });
  }
  return t;
}

function render(d) {
  $("time").textContent = `更新于 ${new Date(d.time * 1000).toLocaleString("zh-CN")}`;
  const p = d.progress;
  const names = Object.entries(d.models).map(([s, m]) => `${SUITE[s] || s}：A = ${m.A.model}，B = ${m.B.model}`);
  const cov = Object.entries(d.coverage).map(([n, c]) => `${n} 票 ${c} 对`).join("，");
  const ov = $("overview");
  ov.replaceChildren();
  const h = document.createElement("h1");
  h.textContent = `${p.votes} 票 · ${p.raters} 人 · ${p.full}/${p.pairs} 对已有 ${p.min_raters} 票`;
  const p1 = document.createElement("p");
  p1.textContent = names.join("；");
  const p2 = document.createElement("p");
  p2.className = "hint";
  const skips = Object.entries(d.skips).map(([k, v]) => `${k} ${v}`).join("，");
  p2.textContent = `每对票数：${cov}。跳过：${skips || "无"}。`;
  ov.append(h, p1, p2);

  const rows = [];
  for (const s of ["t2v", "i2v", "all"]) {
    if (!d.summary[s]) continue;
    for (const k of Object.keys(ZH)) {
      const x = d.summary[s][k];
      rows.push([SUITE[s], ZH[k], x.votes, x.prompts, x.A, x.tie, x.B, pct(x.win_rate_b), x.mean.toFixed(2)]);
    }
  }
  $("summary").replaceChildren(table(["范围", "方面", "票数", "题数", "A 更好", "差不多", "B 更好", "B 胜率 ↑", "平均分（−2..2，B 方向）"],
    rows, [0, 0, 1, 1, 1, 1, 1, 1, 1]));

  const c = d.consistency, l = d.left, a = d.agreement;
  $("quality").replaceChildren(table(["指标", "数值", "说明"], [
    ["重复题一致率 ↑", `${pct(c.rate)}（${c.same}/${c.repeats}，相反 ${c.opposite}）`, "同一人再看同一对，整体结论相同"],
    ["选左边的比例", `${pct(l.rate)}（${l.left}/${l.votes}）`, "接近 50% 说明没有位置偏好"],
    ["评分人之间一致率 ↑", `${pct(a.rate)}（${a.same}/${a.comparisons}）`, "同一对任意两人整体结论相同"],
  ]));

  $("raters").replaceChildren(table(["#", "昵称", "票数", "跳过", "重复题一致", "选左边", "中位用时", "同一设备的其他人"],
    d.raters.map((r) => [r.rater, r.name || "—", r.votes, r.skips,
      r.consistency.repeats ? `${r.consistency.same}/${r.consistency.repeats}` : "—",
      pct(r.left.rate), r.median_seconds === null ? "—" : `${Math.round(r.median_seconds)} 秒`,
      r.same_device.length ? r.same_device.map((x) => `#${x}`).join(" ") : ""]),
    [1, 0, 1, 1, 1, 1, 1, 0]));

  $("reasons").replaceChildren(table(["对", "评分人", "整体（B 方向）", "理由"],
    d.reasons.slice().reverse().map((r) => [r.pair, r.rater, r.overall_b, r.reason])));
}

async function refresh() {
  try {
    const r = await fetch("api/admin", { headers: { "X-Admin-Key": key() }, cache: "no-store" });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.status);
    $("err").textContent = "";
    render(d);
  } catch (e) {
    $("err").textContent = `读取失败：${e.message}（地址要带 #k=管理密钥）`;
  }
}

refresh();
setInterval(refresh, 30000);
