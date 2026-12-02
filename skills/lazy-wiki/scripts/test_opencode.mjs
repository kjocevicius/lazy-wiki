import assert from "node:assert/strict";
import {test} from "node:test";
import {mkdtemp, mkdir, writeFile, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createQueue} from "../../../extensions/opencode-core.mjs";
import plugin from "../../../extensions/opencode.mjs";

test("requests wait for the originating session and are delivered one at a time", async () => {
  let busy = true;
  const sent = [];
  const client = {session: {
    status: async () => ({data: busy ? {"session-1": {type: "busy"}} : {}}),
    promptAsync: async options => { sent.push(options); busy = true; return {}; },
  }};
  const queue = createQueue(client, "/workspace");
  await queue.enqueue("session-1", "generate first.md");
  await queue.enqueue("session-1", "generate second.md");
  assert.equal(sent.length, 0);
  busy = false;
  await queue.idle("session-1");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].path.id, "session-1");
  assert.equal(sent[0].body.parts[0].text, "LAZYWIKI generate first.md");
  busy = false;
  await queue.idle("session-1");
  assert.equal(sent[1].body.parts[0].text, "LAZYWIKI generate second.md");
});

test("failed delivery keeps the request queued for retry", async () => {
  let fail = true;
  const sent = [];
  const client = {session: {
    status: async () => ({data: {}}),
    promptAsync: async request => {
      if (fail) return {error: "disconnected"};
      sent.push(request);
      return {};
    },
  }};
  const queue = createQueue(client, "/workspace");
  await queue.enqueue("session-1", "change index.md: clarify");
  assert.equal(sent.length, 0);
  fail = false;
  await queue.idle("session-1");
  assert.equal(sent[0].body.parts[0].text, "LAZYWIKI change index.md: clarify");
});

test("an accepted turn that errors releases later requests without replaying it", async () => {
  const sent = [];
  const client = {session: {
    status: async () => ({data: {}}),
    promptAsync: async options => { sent.push(options.body.parts[0].text); return {}; },
  }};
  const queue = createQueue(client, "/workspace");
  await queue.enqueue("session-1", "change index.md: first");
  await queue.enqueue("session-1", "change index.md: second");
  await queue.failed("session-1", new Error("turn failed"));
  assert.deepEqual(sent, ["LAZYWIKI change index.md: first", "LAZYWIKI change index.md: second"]);
  queue.close();
});

test("a stopped session never delivers a request after a delayed status check", async () => {
  let release;
  const sent = [];
  const client = {session: {
    status: () => new Promise(resolve => { release = resolve; }),
    promptAsync: async options => { sent.push(options); return {}; },
  }};
  const queue = createQueue(client, "/workspace");
  const pending = queue.enqueue("session-1", "generate test.md");
  queue.remove("session-1");
  release({data: {}});
  await pending;
  assert.equal(sent.length, 0);
});

test("repeated generation requests for the same page are coalesced", async () => {
  const sent = [];
  let busy = true;
  const client = {session: {
    status: async () => ({data: busy ? {"session-1": {type: "busy"}} : {}}),
    promptAsync: async request => { sent.push(request); return {}; },
  }};
  const queue = createQueue(client, "/workspace");
  await queue.enqueue("session-1", "generate /wiki/page.md (question from index.md: Why?)");
  await queue.enqueue("session-1", "generate /wiki/page.md");
  busy = false;
  await queue.idle("session-1");
  await queue.idle("session-1");
  assert.equal(sent.length, 1);
  queue.close();
});

test("another request does not race the accepted turn before an idle event", async () => {
  const sent = [];
  const client = {session: {
    status: async () => ({data: {}}),
    promptAsync: async options => { sent.push(options); return {}; },
  }};
  const queue = createQueue(client, "/workspace");
  await queue.enqueue("session-1", "generate first.md");
  await queue.enqueue("session-1", "generate second.md");
  assert.equal(sent.length, 1);
  await new Promise(resolve => setTimeout(resolve, 2100));
  assert.equal(sent.length, 1, "timer must not bypass the idle event");
  await queue.idle("session-1");
  assert.equal(sent.length, 2);
  queue.close();
});

test("an idle event received before prompt acceptance does not stall the queue", async () => {
  let release;
  let first = true;
  const sent = [];
  const client = {session: {
    status: async () => ({data: {}}),
    promptAsync: async options => {
      sent.push(options);
      if (first) { first = false; return new Promise(resolve => { release = resolve; }); }
      return {};
    },
  }};
  const queue = createQueue(client, "/workspace");
  const pending = queue.enqueue("session-1", "generate first.md");
  await new Promise(resolve => setImmediate(resolve));
  await queue.enqueue("session-1", "generate second.md");
  await queue.idle("session-1");
  release({});
  await pending;
  await new Promise(resolve => setTimeout(resolve, 2100));
  assert.equal(sent.length, 2);
  queue.close();
});

test("a generation request is discarded if its page is already written", async () => {
  const dir = await mkdtemp(join(tmpdir(), "lazy-wiki-written-"));
  let busy = true;
  const sent = [];
  const client = {session: {
    status: async () => ({data: busy ? {s: {type: "busy"}} : {}}),
    promptAsync: async options => { sent.push(options); return {}; },
  }};
  const queue = createQueue(client, dir);
  try {
    await queue.enqueue("s", `generate ${join(dir, "page.md")}`);
    await writeFile(join(dir, "page.md"), "# Written\n");
    busy = false;
    await queue.idle("s");
    assert.equal(sent.length, 0);
  } finally { queue.close(); await rm(dir, {recursive: true, force: true}); }
});

test("the plugin starts a real wiki server and routes a stub request to its session", async () => {
  const dir = await mkdtemp(join(tmpdir(), "lazy-wiki-opencode-"));
  const root = join(dir, "wiki");
  await mkdir(join(root, "demo"), {recursive: true});
  await writeFile(join(root, "demo", "index.md"), "# Demo\n[more](more.md)\n");
  const oldRoot = process.env.LAZY_WIKI_ROOT, oldOpen = process.env.LAZY_WIKI_NO_OPEN, oldACP = process.env.LAZY_WIKI_ACP;
  process.env.LAZY_WIKI_ROOT = root;
  process.env.LAZY_WIKI_NO_OPEN = "1";
  process.env.LAZY_WIKI_ACP = "off";
  const sent = [];
  const client = {session: {
    status: async () => ({data: {}}),
    promptAsync: async options => { sent.push(options); return {}; },
    message: async () => ({data: {info: {role: "assistant", providerID: "provider", modelID: "model"}}}),
  }};
  const hooks = await plugin({client, directory: dir});
  try {
    const result = await hooks.tool.lazy_wiki_start.execute({topic: "demo"}, {sessionID: "test-session", messageID: "message", agent: "build", directory: dir});
    assert.match(result, /http:\/\/127\.0\.0\.1:\d+\/demo\//);
    const url = result.match(/http:\/\/127\.0\.0\.1:\d+\/demo\//)[0];
    const response = await fetch(url + "more.md");
    assert.equal(response.status, 202);
    for (let i = 0; i < 50 && !sent.length; i++) await new Promise(resolve => setTimeout(resolve, 20));
    assert.equal(sent[0].path.id, "test-session");
    assert.equal(sent[0].body.agent, "build");
    assert.deepEqual(sent[0].body.model, {providerID: "provider", modelID: "model"});
    assert.match(sent[0].body.parts[0].text, /^LAZYWIKI generate .*more\.md$/);
  } finally {
    await hooks.dispose();
    if (oldRoot === undefined) delete process.env.LAZY_WIKI_ROOT; else process.env.LAZY_WIKI_ROOT = oldRoot;
    if (oldOpen === undefined) delete process.env.LAZY_WIKI_NO_OPEN; else process.env.LAZY_WIKI_NO_OPEN = oldOpen;
    if (oldACP === undefined) delete process.env.LAZY_WIKI_ACP; else process.env.LAZY_WIKI_ACP = oldACP;
    await rm(dir, {recursive: true, force: true});
  }
});
