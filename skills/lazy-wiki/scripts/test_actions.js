// Run with node; exercise the form through its submit handler without a browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(__dirname + "/web/actions.html", "utf8").split("<script>")[1].split("</script>")[0];
const input = {value: "How does this work?"};
const status = {textContent: ""};
const handlers = {};
const form = {q: input, addEventListener: (event, fn) => handlers[event] = fn};
const sel = {addEventListener() {}};
const document = {
  getElementById: id => ({ask: form, sel, "ask-status": status})[id],
  addEventListener() {}, querySelectorAll: () => [],
};
let response;
const context = {document, LW: {}, URLSearchParams, fetch: async () => response,
  location: {}, alert() {}, prompt() {}};
vm.runInNewContext(source, context);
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
  input.value = "A manual request";
  response = {ok: true, json: async () => ({manual: true, msg: "copy me", go: "/next"})};
  await submit();
  assert.equal(input.value, "A manual request");
  assert.match(status.textContent, /manual handoff/i);
  assert.equal(context.location.href, undefined);
})().catch(error => { console.error(error); process.exitCode = 1; });
