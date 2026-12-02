(() => {
  const controls = document.getElementById("session-controls");
  const select = document.getElementById("follow-ups");
  const status = document.getElementById("session-status");
  const initial = select.value;

  async function change(mode, sessionId = "") {
    select.disabled = true;
    try {
      const response = await fetch("/_session", {method: "POST",
        body: new URLSearchParams({token: controls.dataset.sessionToken, mode, session_id: sessionId})});
      if (!response.ok) throw new Error(await response.text());
      location.reload();
    } catch (error) {
      status.textContent = error.message;
      select.value = initial;
      select.disabled = false;
    }
  }

  select.addEventListener("change", () => {
    if (select.value !== "reuse" || controls.dataset.hasOrigin === "yes") return change(select.value);
    const id = prompt("Enter the original chat's session ID as recognized by its ACP adapter:")?.trim();
    if (id) return change("reuse", id);
    select.value = initial;
  });
})();
