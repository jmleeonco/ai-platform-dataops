// A-DO-SEARCH (U313): the dashboard's dataset search. Typing asks /find.json (the one dataset list, read only) and
// shows a short list; '/' anywhere on the page focuses the box; the query stays in the URL (?q=) so a reload or a
// shared link shows the same result. Without this script the form submits ?q= and the server renders the list.
(function () {
  var box = document.getElementById("dash-q");
  if (!box) return;
  var endpoint = box.getAttribute("data-endpoint");
  var root = box.getAttribute("data-root") || "";
  var results = document.getElementById("dash-results");
  var list = document.getElementById("dash-list");
  var count = document.getElementById("dash-count");
  var empty = document.getElementById("dash-empty");
  var seq = 0;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }
  function keepUrl(q) {
    try {
      var u = new URL(window.location.href);
      if (q) u.searchParams.set("q", q); else u.searchParams.delete("q");
      window.history.replaceState(null, "", u.toString());
    } catch (e) { /* framed or old browser: the search still works */ }
  }
  function render(data) {
    list.textContent = "";
    count.textContent = "";
    if (!data.q) { results.classList.add("ds-hide"); return; }
    results.classList.remove("ds-hide");
    if (data.error) { count.textContent = "관리 DB에 연결할 수 없습니다: " + data.error; empty.classList.add("ds-hide"); return; }
    count.appendChild(document.createTextNode(data.n + "개 찾음" +
      (data.n > data.hits.length ? " — 처음 " + data.hits.length + "개" : "") + " · "));
    var all = el("a", "", "데이터셋 목록에서 모두 보기 →");
    all.href = root + "/datasets?q=" + encodeURIComponent(data.q);
    count.appendChild(all);
    data.hits.forEach(function (h) {
      var li = el("li");
      var a = el("a", "dash-name", h.name);
      a.href = root + h.href;
      li.appendChild(a);
      li.appendChild(document.createTextNode(" "));
      li.appendChild(el("span", "badge", h.source));
      if (h.modality) { li.appendChild(document.createTextNode(" ")); li.appendChild(el("span", "small", h.modality)); }
      if (h.body) { li.appendChild(document.createTextNode(" ")); li.appendChild(el("span", "small muted", h.body)); }
      li.appendChild(document.createTextNode(" "));
      var st = el("span", "badge st-badge " + (h.status_cls || ""), h.stage_ko);
      st.title = h.status;
      li.appendChild(st);
      if (h.status_detail) { li.appendChild(document.createTextNode(" ")); li.appendChild(el("span", "small muted", h.status_detail)); }
      if (h.counts) li.appendChild(el("div", "small muted", h.counts));
      if (h.pid_form) {                                 // policy v1.0: the registered name and the PatientID form
        var p = el("div", "small");
        if (h.reg_name) { p.appendChild(document.createTextNode("데이터셋명 ")); p.appendChild(el("code", "", h.reg_name)); p.appendChild(document.createTextNode(" · ")); }
        p.appendChild(document.createTextNode("환자 ID "));
        p.appendChild(el("code", "", h.pid_form));
        li.appendChild(p);
      }
      list.appendChild(li);
    });
    empty.classList.toggle("ds-hide", data.hits.length > 0);
  }
  function ask() {
    var q = box.value.trim();
    keepUrl(q);
    if (!q) { render({ q: "", hits: [], n: 0 }); return; }
    var mine = ++seq;
    fetch(endpoint + "?q=" + encodeURIComponent(q), { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (data) { if (mine === seq) render(data); })
      .catch(function () { /* the form still submits */ });
  }
  var timer = null;
  box.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(ask, 150); });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target, tag = t && t.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
    e.preventDefault();
    box.focus();
    box.select();
  });
})();
