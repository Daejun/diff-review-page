(function () {
  var d = document.documentElement;
  function openTo(id) {
    var el = document.getElementById(id);
    if (!el) return;
    for (var p = el.parentElement; p; p = p.parentElement) if (p.tagName === "DETAILS") p.open = true;
    var isLine = el.classList.contains("n");
    var show = isLine ? el.parentElement : el;
    d.dataset.hashTop = String(Math.round(show.getBoundingClientRect().top + window.scrollY));
    show.scrollIntoView({ block: isLine ? "center" : "start" });
    var old = document.querySelector(".hit");
    if (old) old.classList.remove("hit");
    if (isLine) show.classList.add("hit");
  }
  function onHash() { if (location.hash.length > 1) openTo(decodeURIComponent(location.hash.slice(1))); }
  window.addEventListener("hashchange", onHash);
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest('a[href^="#"]');
    if (a && a.getAttribute("href") === location.hash) onHash();
    if (e.target.className === "whole") {
      var f = e.target.closest("article").querySelectorAll("details.fold"), open = !f[0].open;
      f.forEach(function (x) { x.open = open; });
      e.target.textContent = open ? "접기" : "함수 전체";
    }
  });
  // numbers dr_shots.py reads: is the first code near the top, is there more code than prose
  function measure() {
    d.dataset.overflowX = String(d.scrollWidth > d.clientWidth);
    var first = document.querySelector("article .code");
    d.dataset.firstCode = first ? String(Math.round(first.getBoundingClientRect().top + window.scrollY)) : "";
    function chars(sel) {
      var n = 0;
      document.querySelectorAll(sel).forEach(function (x) { if (x.offsetParent) n += x.innerText.replace(/\s+/g, "").length; });
      return n;
    }
    d.dataset.codeChars = String(chars("article .code .s:not(.ctx.old)"));
    d.dataset.proseChars = String(chars(".bg, .role, .leaf, .index, article dl, .by, .lnote, #review > :not(details)"));
    d.dataset.pageHeight = String(d.scrollHeight);
  }
  onHash();
  measure();
  window.addEventListener("resize", measure);
})();
