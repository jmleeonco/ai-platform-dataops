// D-FIND: the 데이터셋 search box filters the rows as you type (the form still works without this script: Enter
// submits ?q=). Each word must appear in the row's search text as typed or without spaces/punctuation, so 'lnctv'
// finds 'LN CTV' and 'ccth' finds CC-Tumor-Heterogeneity. When the page came filtered by the server (?q=), typing
// asks the server again so a wider search is not limited to the rows already shown.
(function () {
  var box = document.getElementById("ds-q");
  var table = document.getElementById("ds-table");
  if (!box || !table) return;
  var count = document.getElementById("ds-count");
  var serverQ = box.getAttribute("data-server-q") || "";
  var rows = Array.prototype.slice.call(table.querySelectorAll("tr[data-q]"));
  var empty = document.getElementById("ds-empty");
  function collapse(s) { return s.toLowerCase().replace(/[^0-9a-z가-힣]/g, ""); }
  function apply() {
    var words = box.value.toLowerCase().split(/[\s_]+/).filter(Boolean);
    var whole = collapse(box.value);
    var n = 0;
    rows.forEach(function (tr) {
      var t = tr.getAttribute("data-q");
      var ok = words.every(function (w) { var c = collapse(w); return t.indexOf(w) >= 0 || (c && t.indexOf(c) >= 0); })
        || (whole && t.indexOf(whole) >= 0);           // same rule as dataset_status.matches
      tr.classList.toggle("ds-hide", !ok);
      if (ok) n++;
    });
    if (count) count.textContent = n + " / " + rows.length;
    var shown = document.getElementById("ds-shown");
    if (shown) shown.textContent = n;
    if (empty) empty.classList.toggle("ds-hide", n > 0);
    try {
      var u = new URL(window.location.href);
      if (box.value.trim()) u.searchParams.set("q", box.value.trim()); else u.searchParams.delete("q");
      window.history.replaceState(null, "", u.toString());
    } catch (e) { /* framed or old browser: the filter still works */ }
  }
  var timer = null;
  box.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (serverQ && box.form) { box.form.submit(); return; }   // the server filtered the page: ask it again
      apply();
    }, serverQ ? 400 : 80);
  });
  if (box.value && !serverQ) apply();
})();
