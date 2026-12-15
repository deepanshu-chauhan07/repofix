// Live updates: the server sends "changed" when a run moves; the page swaps in fresh HTML.
(function () {
  var box = document.getElementById("live");
  if (!box || !window.EventSource) return;
  var source = new EventSource(box.dataset.stream);
  function refresh() {
    return fetch(box.dataset.partial, { headers: { Accept: "text/html" } })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) { if (html !== null) box.innerHTML = html; });
  }
  source.addEventListener("changed", refresh);
  source.addEventListener("done", function () { source.close(); refresh(); });
})();
