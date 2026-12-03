const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(__dirname + "/../src/lazy_wiki/web/search.js", "utf8");
const storage = new Map();
const sessionStorage = {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key)};
function page() {
  const handlers = {}, input = {value: "", addEventListener: (event, fn) => handlers[event] = fn};
  const form = {addEventListener: (event, fn) => handlers[event] = fn};
  vm.runInNewContext(source, {sessionStorage, location: {pathname: "/topic/"}, document: {getElementById: id => id === "search" ? form : input}});
  return {input, handlers};
}
const first = page();
first.input.value = "unfinished query";
first.handlers.input();
const reloaded = page();
assert.equal(reloaded.input.value, "unfinished query");
reloaded.handlers.submit();
assert.equal(page().input.value, "");
