import { readFileSync, realpathSync } from 'node:fs'
import { homedir } from 'node:os'
import { join, resolve } from 'node:path'
import type { Register } from 'claude-code'

// Same lookup as codex_status.server_status(), in-process so the poll doesn't spawn python every 5 s.
const serverUrl = (cwd: string) => {
  const real = realpathSync(cwd)
  const env = process.env.LAZY_WIKI_ROOT
  const root = env ? resolve(real, env) : join(homedir(), '.lazy-wiki', real.replace(/[^A-Za-z0-9-]/g, '-'))
  const [pid, url] = readFileSync(join(root, 'server.pid'), 'utf8').split('\n')
  if (!(Number(pid) > 0) || !/^http:\/\/127\.0\.0\.1:\d+\/$/.test(url)) return undefined
  process.kill(Number(pid), 0) // throws if the server is gone
  return url
}

export const register: Register = on => {
  on('session.start', ($, e, next) => {
    const poll = async () => {
      try {
        const url = serverUrl(await $.session.cwd())
        $.ui.status(url ? `wiki ● ${url}` : undefined)
      } catch {
        $.ui.status(undefined)
      }
    }
    poll()
    $.clock.every(5000, poll)
    return next(e)
  })
}
