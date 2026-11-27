setInterval(async () => {
  const r = await fetch(location.pathname + "?mtime").catch(() => null);
  const typing = document.querySelector("#ask input")?.value;  // don't drop a half-written question
  if (r?.ok && !typing && await r.text() !== "__MTIME__") { sessionStorage.setItem(location.pathname, scrollY); location.reload(); }
}, 2000);
