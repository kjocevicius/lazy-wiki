import type { Register } from 'claude-code'

// Reuses the Codex provider's server lookup so both agents agree on pid file and URL checks.
const PROBE = 'import sys;sys.path.insert(0,sys.argv[1]);import codex_status;print(codex_status.server_status(sys.argv[2]) or "")'

export const register: Register = on => {
  on('session.start', ($, e, next) => {
    const poll = async () => {
      try {
        const { stdout } = await $.process.run(
          ['python3', '-c', PROBE, `${$.plugin.root}/skills/lazy-wiki/scripts`, await $.session.cwd()])
        const url = stdout.trim()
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
