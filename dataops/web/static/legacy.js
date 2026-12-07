// DB 테이블 page: the 기존 DB section is read only when it is opened — fetch /tables?legacy=1 and swap in its
// #legacy-body (server-rendered and escaped, same origin). Without the script the section links to that URL.
(function () {
  var sec = document.getElementById("legacy"), body = document.getElementById("legacy-body");
  if (!sec || !body || sec.open) return;
  var done = false;
  sec.addEventListener("toggle", function () {
    if (!sec.open || done) return;
    done = true;
    body.innerHTML = "<p class=\"muted small\">읽는 중…</p>";
    fetch(body.dataset.src, { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
      .then(function (html) {
        var fresh = new DOMParser().parseFromString(html, "text/html").getElementById("legacy-body");
        if (!fresh) throw new Error("기존 DB 구역을 찾지 못했습니다");
        var node = document.importNode(fresh, true);
        body.replaceWith(node);
        body = node;
      })
      .catch(function (e) { done = false; body.textContent = "기존 DB를 읽지 못했습니다: " + e.message; });
  });
})();
