// lazy-wiki for pi and omp (same factory, no runtime imports from either host).
// Tool `lazy_wiki_start` runs the page server as a child of the session; browser requests
// (`LAZYWIKI <request>` on its stdout) reach the agent as user messages.
import { type ChildProcess, spawn } from "node:child_process";
import { readFileSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { basename, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const SCRIPT = fileURLToPath(new URL("../skills/lazy-wiki/scripts/lazy_wiki.py", import.meta.url));
// Same as default_root() in lazy_wiki.py; getcwd() there is the real path.
const defaultRoot = (cwd: string) => join(homedir(), ".lazy-wiki", realpathSync(cwd).replace(/[^A-Za-z0-9-]/g, "-"));
const link = (url: string) => `\x1b]8;;${url}\x07${url}\x1b]8;;\x07`; // omp drops OSC 8 from setStatus, so status lives in the widget
const widget = (url: string, last = "") => [`wiki ● ${link(url)}${last}`];

export default function (pi: ExtensionAPI) {
	let child: ChildProcess | undefined;
	let ready: Promise<{url: string; wake: string}> | undefined;

	// pi throws when streaming without deliverAs; omp queues instead of starting a turn when deliverAs is set while idle.
	const send = async (ctx: ExtensionContext, text: string) => {
		try {
			await pi.sendUserMessage(text, ctx.isIdle() ? undefined : { deliverAs: "followUp" });
		} catch (e) {
			ctx.ui.notify(`lazy-wiki: could not deliver request: ${e}`, "error");
		}
	};

	const stop = () => {
		const proc = child;
		child = ready = undefined;
		proc?.kill();
	};

	const start = (ctx: ExtensionContext, topic?: string) => {
		const { promise, resolve, reject } = Promise.withResolvers<{url: string; wake: string}>();
		const host = "setInterval" in ctx && typeof ctx.setInterval === "function" ? "omp" : "pi";
		const sessionId = ctx.sessionManager?.getSessionId?.();
		const proc = spawn("python3", [SCRIPT, "--notify-stdout", "--stream-stdin", "--agent", host,
			...(sessionId ? ["--session-id", sessionId] : []),
			...(topic ? ["--topic", topic] : [])], {
			cwd: ctx.cwd,
			stdio: ["pipe", "pipe", "pipe"],
		});
		proc.stdin?.on("error", () => {});
		child = proc;
		let url = "";
		let sent = 0;
		let lastErr = "";
		const show = (last = "") => {
			if (!ctx.hasUI) return;
			ctx.ui.setWidget("lazy-wiki", widget(url, last));
		};
		createInterface({ input: proc.stderr! }).on("line", (line) => {
			const m = /^lazy-wiki: url (\S+) .* wake (\S+) pid \d+$/.exec(line);
			if (!m) return void (lastErr = line);
			url = m[1];
			show();
			resolve({url, wake: m[2]});
		});
		createInterface({ input: proc.stdout! }).on("line", (line) => {
			if (!line.startsWith("LAZYWIKI ")) return;
			const [verb, path = ""] = line.slice(9).split(" ");
			show(` · request ${++sent}: ${verb} ${basename(path.replace(/:$/, ""))}`);
			void send(ctx, line);
		});
		const gone = (why: string) => {
			reject(new Error(why));
			if (child !== proc) return; // stop() already ran
			child = ready = undefined;
			if (ctx.hasUI) ctx.ui.setWidget("lazy-wiki", undefined);
		};
		proc.on("error", (e) => gone(String(e)));
		proc.on("exit", (code) => gone(`lazy_wiki.py exited (${code}): ${lastErr}`));
		return promise;
	};

	let lastPreview: { path: string; draft: string } | undefined;
	pi.on("message_update", (event, ctx) => {
		const input = child?.stdin;
		const update = event.assistantMessageEvent;
		if (!input?.writable || input.writableNeedDrain || update.type !== "toolcall_delta") return;
		const call = update.partial.content[update.contentIndex];
		if (call?.type !== "toolCall" || call.name !== "write") return;
		const { path, content } = call.arguments;
		if (typeof path !== "string" || typeof content !== "string" || !path.endsWith(".md")) return;
		const root = resolve(ctx.cwd, process.env.LAZY_WIKI_ROOT || defaultRoot(ctx.cwd));
		const target = resolve(ctx.cwd, path.startsWith("~/") ? join(homedir(), path.slice(2)) : path)
			.replace(/\/\.([A-Za-z0-9][A-Za-z0-9_-]*)\.draft-[a-f0-9]{16}\.md$/, "/$1.md");
		if (!target.startsWith(root + "/") || !content || content.length > 128 * 1024) return;
		if (lastPreview?.path === target && lastPreview.draft === content) return;
		lastPreview = { path: target, draft: content };
		input.write(JSON.stringify(lastPreview) + "\n");
	});

	pi.registerTool({
		name: "lazy_wiki_start",
		label: "lazy-wiki",
		description:
			"Start the lazy-wiki page server for this session (once) and open it in a browser. Returns the page URL. " +
			"Browser requests arrive in this chat by default. Choose an ACP session from the browser toolbar.",
		promptSnippet: "Start the lazy-wiki page server and open a topic in the browser",
		loadMode: "essential", // omp hides new extension tools behind tool search otherwise
		parameters: {
			type: "object",
			properties: { topic: { type: "string", description: "Topic dir under the lazy-wiki root to open (optional)" } },
		},
		async execute(_id: string, params: { topic?: string }, _signal: unknown, _onUpdate: unknown, ctx: ExtensionContext) {
			const {url, wake} = await (ready ??= start(ctx, params.topic));
			const page = params.topic ? `${url}${params.topic}/` : url;
			return {
				content: [{ type: "text", text: `lazy-wiki running: ${page}\n${wake === "acp" ? "Browser requests use ACP." : "Requests arrive as 'LAZYWIKI <request>' user messages."}` }],
				details: { url: page, wake },
			};
		},
	});

	pi.registerCommand("lazy-wiki", {
		description: "Answer a question as a lazy-wiki page (lazy-wiki skill)",
		handler: async (args: string, ctx: ExtensionContext) => send(ctx, `Use the lazy-wiki skill. ${args}`.trim()),
	});

	// Servers started elsewhere (a headless subagent, another shell) are found via the pidfile lazy_wiki.py writes.
	let timer: NodeJS.Timeout | undefined;
	let watched: string | undefined;
	pi.on("session_start", (_e, ctx: ExtensionContext) => {
		if (!ctx.hasUI) return;
		const pidfile = resolve(ctx.cwd, process.env.LAZY_WIKI_ROOT || defaultRoot(ctx.cwd), "server.pid");
		const poll = () => {
			if (child) return watched = undefined; // own child renders itself
			let url: string | undefined;
			try {
				const [pid, u] = readFileSync(pidfile, "utf8").split("\n");
				process.kill(Number(pid), 0);
				url = u;
			} catch {}
			if (url === watched) return;
			watched = url;
			ctx.ui.setWidget("lazy-wiki", url && widget(url));
		};
		clearInterval(timer);
		const host: { setInterval?: typeof setInterval } = ctx; // omp-only; its timers die with the session
		timer = (host.setInterval?.bind(ctx) ?? setInterval)(poll, 2000);
	});
	pi.on("session_shutdown", () => clearInterval(timer));

	pi.on("session_shutdown", stop);
}
