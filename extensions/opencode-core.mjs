import {existsSync} from "node:fs";
import {isAbsolute} from "node:path";

const targetOf = message => /^generate (.+?\.md)(?: \(|$)/.exec(message || "")?.[1];

// Queue browser requests until the originating OpenCode session is idle.
export function createQueue(client, directory, onError = () => {}) {
  const sessions = new Map();
  let closed = false;
  function schedule(id, entry) {
    if (closed || entry.timer || entry.waiting) return;
    entry.timer = setTimeout(() => { entry.timer = undefined; void idle(id); }, 2000);
    entry.timer.unref?.();
  }
  async function idle(id) {
    const entry = sessions.get(id);
    if (closed || !entry || entry.running || entry.waiting || !entry.messages.length) return;
    entry.running = true;
    try {
      const status = await client.session.status({query: {directory}});
      if (status.error) throw new Error(String(status.error));
      if (closed || sessions.get(id) !== entry) return;
      if (status.data?.[id]?.type && status.data[id].type !== "idle") return;
      while (entry.messages.length) {
        const target = targetOf(entry.messages[0]);
        if (!target || !isAbsolute(target) || !existsSync(target)) break;
        entry.messages.shift();
      }
      if (!entry.messages.length) return;
      entry.submitting = true;
      entry.idleDuringSubmission = false;
      const result = await client.session.promptAsync({
        path: {id}, query: {directory},
        body: {...entry.context, parts: [{type: "text", text: `LAZYWIKI ${entry.messages[0]}`}]},
      });
      if (result.error) throw new Error(String(result.error));
      entry.inflight = entry.messages.shift();
      entry.waiting = !entry.idleDuringSubmission;
      if (!entry.waiting) entry.inflight = undefined;
    } catch (error) {
      onError(id, error);
    } finally {
      entry.running = false;
      entry.submitting = false;
      if (!closed && sessions.get(id) === entry && entry.messages.length) schedule(id, entry);
    }
  }
  return {
    async enqueue(id, message, context) {
      if (closed) throw new Error("OpenCode wiki connection is closed");
      let entry = sessions.get(id);
      if (!entry) sessions.set(id, entry = {messages: [], running: false, context});
      const target = targetOf(message);
      if (target && [entry.inflight, ...entry.messages].some(existing => targetOf(existing) === target)) return;
      entry.messages.push(message);
      if (entry.waiting) schedule(id, entry);
      else await idle(id);
    },
    idle(id) {
      const entry = sessions.get(id);
      if (entry) {
        if (entry.submitting) entry.idleDuringSubmission = true;
        entry.waiting = false;
        entry.inflight = undefined;
      }
      return idle(id);
    },
    failed(id, error) {
      if (!sessions.has(id)) return;
      onError(id, error);
      return this.idle(id);
    },
    remove(id) {
      const entry = sessions.get(id);
      if (entry?.timer) clearTimeout(entry.timer);
      sessions.delete(id);
    },
    close() {
      closed = true;
      for (const entry of sessions.values()) if (entry.timer) clearTimeout(entry.timer);
      sessions.clear();
    },
  };
}
