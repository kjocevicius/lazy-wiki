marked.use({renderer: {html: ({text}) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;")}});
const src = document.getElementById("md"), out = src && document.createElement("article");
if (src) {
  out.innerHTML = marked.parse(src.textContent);
  const stubs = JSON.parse(src.dataset.stubs || "{}");
  out.querySelectorAll("a[href]").forEach(link => {
    const match = /^(?:\.\/)?([A-Za-z0-9][A-Za-z0-9_-]*)\.md$/.exec(link.getAttribute("href"));
    if (match && Object.hasOwn(stubs, match[1])) {
      link.dataset.state = stubs[match[1]];
      link.setAttribute("aria-label", `${link.textContent} (${stubs[match[1]]})`);
    }
  });
  src.replaceWith(out);
}
const tree = document.getElementById("nav");  // page tree: sidebar on wide screens, below the page otherwise
if (tree) { const nav = document.createElement("nav"); nav.innerHTML = marked.parse(tree.textContent); tree.replaceWith(nav); }
const blocks = out?.querySelectorAll("code.language-mermaid");
if (blocks?.length) {
  try {
    const {default: mermaid} = await import("https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs");
    mermaid.initialize({startOnLoad: false, theme: "dark", securityLevel: "strict"});
    for (const code of blocks) {
      const div = document.createElement("div");
      div.className = "mermaid";
      div.textContent = code.textContent;
      code.parentElement.replaceWith(div);
    }
    await mermaid.run();
  } catch (e) { console.error("mermaid failed; blocks stay as code", e); }
}
const y = sessionStorage.getItem(location.pathname);  // set by the live reload below
if (y) { sessionStorage.removeItem(location.pathname); scrollTo(0, +y); }
