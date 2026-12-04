// Filters on the prompt list; only one video plays at a time. Pages work without this script.
(function () {
  function pick(seg, btn) {
    seg.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", String(b === btn)); });
  }

  var filters = document.querySelectorAll("[data-filter]");
  function applyFilters() {
    var want = {};
    filters.forEach(function (seg) { want[seg.dataset.filter] = seg.querySelector('[aria-pressed="true"]').dataset.value; });
    document.querySelectorAll("#plist [data-suite]").forEach(function (el) {
      el.hidden = Object.keys(want).some(function (k) { return want[k] !== "all" && el.dataset[k] !== want[k]; });
    });
  }
  filters.forEach(function (seg) {
    seg.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (b) { pick(seg, b); applyFilters(); }
    });
  });

  // playing a video with controls pauses the others on the page
  var vids = document.querySelectorAll("video[controls]");
  vids.forEach(function (v) {
    v.addEventListener("play", function () {
      vids.forEach(function (o) { if (o !== v && !o.paused) o.pause(); });
    });
  });
})();
