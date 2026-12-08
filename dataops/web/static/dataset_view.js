// 데이터 열람: suggestions while typing a dataset name (/tables/find.json, built with textContent), filter boxes
// over the header and case lists (rows hidden client-side), and selects that apply at once.
(function () {
  function bindFilters(root) {
    root.querySelectorAll("input.dv-filter").forEach(function (box) {
      if (box.dataset.bound) return;
      box.dataset.bound = "1";
      box.addEventListener("input", function () {
        var target = document.getElementById(box.dataset.target);
        if (!target) return;
        var q = box.value.trim().toLowerCase();
        var items = target.querySelectorAll(box.dataset.items || "tbody tr");
        items.forEach(function (it) { it.hidden = !!q && it.textContent.toLowerCase().indexOf(q) < 0; });
      });
    });
  }
  bindFilters(document);
  document.addEventListener("dv:filled", function (e) { bindFilters(e.detail); });
  document.querySelectorAll("select.autosubmit").forEach(function (s) {
    s.addEventListener("change", function () { s.form.requestSubmit(); });
  });
  var q = document.getElementById("dv-q"), list = document.getElementById("dv-suggest-list");
  if (!q || !list || !q.dataset.endpoint) return;
  var timer = null, seq = 0;
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  q.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      var v = q.value.trim(), mine = ++seq;
      if (v.length < 2) { list.replaceChildren(); list.classList.add("ds-hide"); return; }
      fetch(q.dataset.endpoint + "?q=" + encodeURIComponent(v), { cache: "no-store" })
        .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
        .then(function (d) {
          if (mine !== seq) return;
          list.replaceChildren();
          (d.items || []).forEach(function (i) {
            var li = el("li"), a = el("a", null, i.name);
            a.href = i.href; li.appendChild(a);
            if (i.sub) { li.appendChild(document.createTextNode(" ")); li.appendChild(el("span", "sub", i.sub)); }
            list.appendChild(li);
          });
          if (!(d.items || []).length) list.appendChild(el("li", "muted", "맞는 데이터셋이 없습니다"));
          list.classList.remove("ds-hide");
        })
        .catch(function () { if (mine === seq) list.classList.add("ds-hide"); });
    }, 150);
  });
  document.addEventListener("keydown", function (e) {
    var t = e.target.tagName;
    if (e.key === "/" && t !== "INPUT" && t !== "TEXTAREA" && t !== "SELECT") { e.preventDefault(); q.focus(); }
  });
})();
// A-DO-ROIQ: 'select all' ticks the ROI rows the filter box leaves visible.
(function () {
  document.querySelectorAll("input.rq-all").forEach(function (all) {
    all.addEventListener("change", function () {
      var table = all.closest("table");
      table.querySelectorAll("tbody tr").forEach(function (tr) {
        var box = tr.querySelector('input[type="checkbox"][name="roi"]');
        if (box && !tr.hidden) box.checked = all.checked;
      });
    });
  });
})();
