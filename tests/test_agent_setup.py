import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.metadata import version
from pathlib import Path

LWIKI = [sys.executable, "-m", "lazy_wiki"]


class AgentSetup(unittest.TestCase):
    """`lwiki setup` against fake agent CLIs that log their arguments."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name).resolve()
        self.log = self.home / "commands"
        self.bundle = self.home / "data/lazy-wiki/integrations"
        self.env = {**os.environ, "HOME": str(self.home), "LOG": str(self.log), "PATH": f"{self.home}:/usr/bin:/bin",
                    "XDG_DATA_HOME": str(self.home / "data"), "XDG_CONFIG_HOME": str(self.home / "config")}

    def agent(self, name, listing="", fail=False):
        """A fake CLI whose `list` commands print `listing`."""
        path = self.home / name
        path.write_text(f'#!/bin/sh\nprintf "%s %s\\n" "{name}" "$*" >> "$LOG"\n'
                        f'case "$*" in *list) printf "%s\\n" "{listing}" ;; esac\nexit {int(fail)}\n')
        path.chmod(0o755)

    def setup_agents(self, *agents):
        result = subprocess.run([*LWIKI, "setup", *agents], env=self.env, capture_output=True, text=True,
                                timeout=20, check=False)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return result, [call for call in calls if not call.endswith("list")]

    def test_bundle_is_staged_with_the_package_version(self):
        result, _ = self.setup_agents("opencode")
        self.assertEqual(result.returncode, 0, result.stderr)
        for manifest in ("package.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
            self.assertEqual(json.loads((self.bundle / manifest).read_text())["version"], version("lazy-wiki"))
        skill = self.home / "config/opencode/skills/lazy-wiki/SKILL.md"
        self.assertEqual(skill.read_text(), (self.bundle / "skills/lazy-wiki/SKILL.md").read_text())

    def test_marketplaces_move_to_the_bundle_then_update_in_place(self):
        self.agent("claude", "lazy-wiki  git@github.com:kjocevicius/lazy-wiki")
        self.agent("codex", "lazy-wiki  /old/checkout")
        result, calls = self.setup_agents("claude", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [
            "claude plugin marketplace remove lazy-wiki", f"claude plugin marketplace add {self.bundle}",
            "claude plugin install lazy-wiki@lazy-wiki",
            "codex plugin marketplace remove lazy-wiki", f"codex plugin marketplace add {self.bundle}",
            "codex plugin add lazy-wiki@lazy-wiki"])
        self.agent("claude", f"lazy-wiki  {self.bundle}")
        self.agent("codex", f"lazy-wiki  {self.bundle}")
        result, calls = self.setup_agents("claude", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["claude plugin update lazy-wiki@lazy-wiki", "codex plugin add lazy-wiki@lazy-wiki"])

    def test_pi_installs_the_bundle_once(self):
        self.agent("pi")
        _, calls = self.setup_agents("pi")
        self.assertEqual(calls, [f"pi install {self.bundle}"])
        self.agent("pi", f"  {self.bundle}")
        _, calls = self.setup_agents("pi")
        self.assertEqual(calls, [])

    def test_one_failing_agent_does_not_stop_the_others(self):
        self.agent("omp", fail=True)
        self.agent("pi")
        result, calls = self.setup_agents("omp", "pi")
        self.assertEqual(result.returncode, 1)
        self.assertIn("agent setup failed for: omp", result.stderr)
        self.assertIn(f"pi install {self.bundle}", calls)

    def test_opencode_leaves_a_skill_manager_symlink_alone(self):
        managed = self.home / "managed"
        managed.mkdir()
        (managed / "SKILL.md").write_text("managed\n")
        (self.home / "config/opencode/skills").mkdir(parents=True)
        (self.home / "config/opencode/skills/lazy-wiki").symlink_to(managed)
        result, _ = self.setup_agents("opencode")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("managed elsewhere", result.stdout)
        self.assertEqual((managed / "SKILL.md").read_text(), "managed\n")
