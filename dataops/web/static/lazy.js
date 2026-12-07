// 데이터 열람 / 원본 테이블: a <details data-src data-body> is filled when it is first opened — fetch data-src and
// swap in the element with id data-body from that page (server-rendered and escaped, same origin). Nested ones
// work too (a case opens its series, a series its header): the toggle is caught on the document. Without the
// script the link inside opens the same URL.
(function () {
  document.addEventListener("toggle", function (ev) {
    var sec = ev.target;
    if (!sec.matches || !sec.matches("details[data-src][data-body]") || !sec.open || sec.dataset.loaded) return;
    var body = document.getElementById(sec.dataset.body);
    if (!body || body.dataset.filled) return;
    sec.dataset.loaded = "1";
    body.textContent = "읽는 중…";
    fetch(sec.dataset.src, { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
      .then(function (html) {
        var fresh = new DOMParser().parseFromString(html, "text/html").getElementById(sec.dataset.body);
        if (!fresh) throw new Error("내용을 찾지 못했습니다");
        var node = document.importNode(fresh, true);
        node.dataset.filled = "1";
        body.replaceWith(node);
        document.dispatchEvent(new CustomEvent("dv:filled", { detail: node }));
      })
      .catch(function (e) { delete sec.dataset.loaded; body.textContent = "읽지 못했습니다: " + e.message; });
  }, true);
})();
