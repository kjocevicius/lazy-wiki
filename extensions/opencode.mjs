// OpenCode plugin: one wiki server per session, with browser requests queued to that session.
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {z} from "zod";
import {createQueue} from "./opencode-core.mjs";

const script = fileURLToPath(new URL("../skills/lazy-wiki/scripts/lazy_wiki.py", import.meta.url));

export default async function lazyWiki({client, directory}) {
  const servers = new Map();
  const queue = createQueue(client, directory, (id, error) => {
    void client.app?.log({body: {service: "lazy-wiki", level: "error", message: `Request for ${id} failed: ${error}`}});
  });
  function stop(id) {
    const server = servers.get(id);
    servers.delete(id);
    queue.remove(id);
    server?.child.kill();
  }
  function dispose() { for (const id of servers.keys()) stop(id); queue.close(); }
  function start(id, cwd, topic, turn) {
    const child = spawn("python3", [script, "--notify-stdout", "--agent", "opencode", "--session-id", id, ...(topic ? ["--topic", topic] : [])], {cwd, stdio: ["ignore", "pipe", "pipe"]});
    let lastError = "";
    const cleanup = () => {
      if (servers.get(id)?.child === child) { servers.delete(id); queue.remove(id); }
    };
    const ready = new Promise((resolve, reject) => {
      const timer = setTimeout(() => { cleanup(); child.kill(); reject(new Error("lazy-wiki server did not start")); }, 15000);
      createInterface({input: child.stderr}).on("line", line => {
        const match = /^lazy-wiki: url (\S+) .* wake (\S+) pid \d+$/.exec(line);
        if (match) { clearTimeout(timer); resolve({url: match[1], wake: match[2]}); }
        else lastError = line;
      });
      child.once("error", error => { clearTimeout(timer); cleanup(); reject(error); });
      child.once("exit", code => {
        clearTimeout(timer);
        cleanup();
        reject(new Error(`lazy-wiki server exited (${code}): ${lastError}`));
      });
    });
    createInterface({input: child.stdout}).on("line", line => {
      if (servers.get(id)?.child === child && line.startsWith("LAZYWIKI ")) void queue.enqueue(id, line.slice(9), turn).catch(() => {});
    });
    return {child, ready};
  }
  return {
    tool: {
      lazy_wiki_start: {
        description: "Start the lazy-wiki server. Follow-ups arrive in this chat by default; the browser can switch to ACP.",
        args: {topic: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9_-]*$/).optional().describe("Topic directory to open")},
        async execute({topic}, context) {
          const id = context.sessionID;
          let server = servers.get(id);
          if (!server) {
            const message = await client.session.message({path: {id, messageID: context.messageID}, query: {directory: context.directory || directory}});
            const info = message.data?.info;
            if (message.error || !info?.providerID || !info?.modelID || !context.agent) throw new Error("Could not identify the originating OpenCode agent and model");
            server = start(id, context.directory || directory, topic, {agent: context.agent, model: {providerID: info.providerID, modelID: info.modelID}});
            servers.set(id, server);
          }
          const {url, wake} = await server.ready;
          return `lazy-wiki running: ${url}${topic ? `${topic}/` : ""}\n${wake === "acp" ? "Browser requests use ACP." : "Browser requests arrive in this session as LAZYWIKI messages."}`;
        },
      },
    },
    async event({event}) {
      if (event.type === "session.idle") await queue.idle(event.properties.sessionID);
      if (event.type === "session.error" && event.properties.sessionID) await queue.failed(event.properties.sessionID, event.properties.error);
      if (event.type === "session.deleted") stop(event.properties.info.id);
      if (event.type === "server.instance.disposed") dispose();
    },
    async dispose() { dispose(); },
  };
}
