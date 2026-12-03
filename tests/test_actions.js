// Run with node; exercise the form through its submit handler without a browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(__dirname + "/../src/lazy_wiki/web/actions.html", "utf8").split("<script>")[1].split("</script>")[0];
const handoffSource = fs.readFileSync(__dirname + "/../src/lazy_wiki/web/handoff.html", "utf8").split("<script>")[1].split("</script>")[0];
const input = {value: "How does this work?"};
const status = {textContent: ""};
const handoff = {hidden: true};
const request = {value: "", select() {}};
const copy = {addEventListener() {}};
const close = {addEventListener() {}};
const page = {hidden: true};
const handoffStatus = {textContent: ""};
const recovery = {hidden: true}, recoveryText = {value: ""}, recoveryClear = {addEventListener() {}};
const events = {};
const article = {contains: node => node === "article"};
let selection = {toString: () => "chosen text", anchorNode: "article", focusNode: "article", rangeCount: 1};
const storage = new Map();
const sessionStorage = {getItem: key => storage.get(key) || null, setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key)};
const handlers = {};
const form = {q: input, addEventListener: (event, fn) => handlers[event] = fn};
const sel = {dataset: {}, addEventListener() {}};
const document = {
  getElementById: id => ({ask: form, sel, "ask-status": status, handoff, "handoff-request": request, "handoff-copy": copy, "handoff-close": close, "handoff-page": page, "handoff-status": handoffStatus, recovery, "recovery-text": recoveryText, "recovery-clear": recoveryClear})[id],
  addEventListener: (event, fn) => events[event] = fn, querySelectorAll: () => [], querySelector: selector => selector === "article" ? article : input,
};
let response;
const context = {document, LW: {}, URLSearchParams, fetch: async () => response,
  location: {pathname: "/t/"}, sessionStorage, window: {addEventListener() {}}, getSelection: () => selection, alert() {}, prompt() {}};
vm.createContext(context);
vm.runInContext(handoffSource, context);
vm.runInContext(source, context);
assert.ok(events.selectionchange, "keyboard selections update the Create page control");
events.selectionchange();
assert.equal(sel.dataset.text, "chosen text");
async function submit() {
  handlers.submit({preventDefault() {}, submitter: {value: "change"}});
  await new Promise(resolve => setImmediate(resolve));
}
(async () => {
  response = {ok: false, text: async () => "Unavailable"};
  await submit();
  assert.equal(input.value, "How does this work?", "failed requests retain the question");
  assert.match(status.textContent, /Unavailable/);
  response = {ok: true, json: async () => ({})};
  await submit();
  assert.equal(input.value, "", "successful requests clear the submitted question");
  assert.match(status.textContent, /submitted/i);
  input.value = "A change";
  response = {ok: true, json: async () => ({recovery: "[lazy-wiki] change page: A change"})};
  await submit();
  assert.equal(recovery.hidden, false);
  assert.match(recoveryText.value, /A change/);
  assert.match(sessionStorage.getItem("lazy-wiki-recovery:/t/"), /A change/);
  input.value = "A manual request";
  response = {ok: true, json: async () => ({manual: true, msg: "copy me", go: "/next"})};
  await submit();
  assert.equal(input.value, "A manual request");
  assert.match(status.textContent, /manual handoff/i);
  assert.equal(handoff.hidden, false);
  assert.equal(request.value, "copy me");
  assert.equal(JSON.parse(sessionStorage.getItem("lazy-wiki-handoff")).message, "copy me");
  assert.equal(context.location.href, undefined);
})().catch(error => { console.error(error); process.exitCode = 1; });
