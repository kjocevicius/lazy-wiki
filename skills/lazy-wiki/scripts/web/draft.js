const status = document.getElementById("draft-status");
const preview = document.getElementById("draft-preview");
const retry = document.getElementById("draft-retry");
const permissionBox = document.getElementById("draft-permissions");
let previous;
let permissionIds = "";

function showPermissions(permissions) {
  const ids = permissions.map(request => request.id).join(",");
  if (ids === permissionIds) return;
  permissionIds = ids;
  permissionBox.replaceChildren();
  for (const {id, title, details, options} of permissions) {
    const request = document.createElement("section");
    const heading = document.createElement("p");
    heading.textContent = title || "Agent tool request";
    request.append(heading);
    if (details) {
      const input = document.createElement("pre");
      input.textContent = JSON.stringify(details, null, 2);
      request.append(input);
    }
    for (const [option, label] of [...Object.entries(options), ["", "Deny"]]) {
      const button = document.createElement("button");
      button.textContent = label;
      button.onclick = async () => {
        const body = new URLSearchParams({...permissionBox.dataset, request: id});
        if (option) body.set("option", option);
        try {
          const response = await fetch("/_permission", {method: "POST", body});
          if (response.ok || response.status === 409) request.remove();
        } catch {
          status.textContent = "Could not send your decision. Try again.";
        }
      };
      request.append(button);
    }
    permissionBox.append(request);
  }
}

async function watch() {
  try {
    const response = await fetch(location.pathname + "?draft", {cache: "no-store"});
    if (response.status === 409) {
      status.textContent = await response.text();
      return;
    }
    if (!response.ok) throw new Error("Could not check the draft.");
    const {state, draft, error, permissions} = await response.json();
    if (state === "ready") {
      sessionStorage.setItem(location.pathname, scrollY);
      location.reload();
      return;
    }
    showPermissions(permissions);
    status.textContent = error || (permissions.length ? "The agent needs permission." :
      draft ? "Draft · Generating" : "Generating…");
    if (draft !== previous) {
      const content = document.createElement("template");
      content.innerHTML = marked.parse(draft);
      content.content.querySelectorAll("a[href], img").forEach(element => {
        if (element.tagName === "IMG") element.replaceWith(element.alt);
        else element.removeAttribute("href");
      });
      preview.replaceChildren(content.content);
      preview.hidden = !draft;
      previous = draft;
    }
    if (state === "failed") {
      if (retry) retry.hidden = false;
      return;
    }
  } catch {
    status.textContent = "Reconnecting to the wiki…";
  }
  setTimeout(watch, 400);
}

watch();
