setInterval(async () => {
  if (document.hidden) return;  // background tabs catch up on the first tick after they're shown
  const r = await fetch(location.pathname + "?mtime").catch(() => null);
  if (!r?.ok || await r.text() === "__MTIME__") return;
  const typing = document.querySelector("#ask input, #topic-question")?.value;  // don't drop a half-written question
  if (!typing && !window.lwActionBusy && !sessionStorage.getItem("lazy-wiki-handoff")) { sessionStorage.setItem(location.pathname, scrollY); location.reload(); }
}, 2000);
