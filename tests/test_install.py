import os
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[1] / "install.sh"


class Installer(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.log = self.home / "commands"
        self.env = {**os.environ, "HOME": str(self.home), "INSTALL_LOG": str(self.log),
                    "PATH": f"{self.home}:/usr/bin:/bin"}
        for name in ("uv", "pi", "omp"):
            path = self.home / name
            path.write_text(f'#!/bin/sh\nprintf "%s %s\\n" "{name}" "$*" >> "$INSTALL_LOG"\n')
            path.chmod(0o755)

    def install(self, *args):
        return subprocess.run(["bash", str(INSTALLER), *args], env=self.env, cwd=self.home, start_new_session=True,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False)

    def test_noninteractive_default_installs_only_the_cli(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn("uv tool install --upgrade lazy-wiki", calls)
        self.assertTrue(all(line.startswith("uv ") for line in calls), calls)

    def test_explicit_agent_and_acp_install_only_selected_components(self):
        result = self.install("--agent", "omp", "--acp")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn("uv tool install --upgrade lazy-wiki[acp]", calls)
        self.assertTrue(any(line.startswith("omp plugin install ") for line in calls))
        self.assertFalse(any(line.startswith("pi ") for line in calls))

    def test_invalid_selection_fails_before_installing_anything(self):
        result = self.install("--agent", "unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown agent", result.stderr)
        self.assertFalse(self.log.exists())

    def test_pi_updates_an_existing_ssh_install_in_place(self):
        pi = self.home / "pi"
        pi.write_text('#!/bin/sh\nprintf "pi %s\\n" "$*" >> "$INSTALL_LOG"\n'
                      '[ "$1" = list ] && printf "  git:git@github.com:kjocevicius/lazy-wiki\\n    /p\\n"\n'
                      'exit 0\n')
        result = self.install("--agent", "pi")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn("pi update git:git@github.com:kjocevicius/lazy-wiki", calls)
        self.assertFalse(any(line.startswith("pi install") for line in calls), calls)

    def test_codex_local_marketplace_is_not_upgraded(self):
        codex = self.home / "codex"
        codex.write_text('#!/bin/sh\nprintf "codex %s\\n" "$*" >> "$INSTALL_LOG"\n'
                         'case "$*" in\n'
                         '  "plugin marketplace list") printf "lazy-wiki  /path/to/checkout\\n" ;;\n'
                         '  "plugin marketplace upgrade lazy-wiki") exit 1 ;;\n'
                         'esac\n')
        codex.chmod(0o755)
        result = self.install("--agent", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("codex plugin add lazy-wiki@lazy-wiki", self.log.read_text())

    def test_opencode_skips_a_skill_manager_symlink(self):
        (self.home / "opencode").symlink_to(self.home / "pi")
        managed = self.home / "managed"
        managed.mkdir()
        (managed / "SKILL.md").write_text("managed\n")
        skills = self.home / ".config/opencode/skills"
        skills.mkdir(parents=True)
        (skills / "lazy-wiki").symlink_to(managed)
        self.env["XDG_CONFIG_HOME"] = str(self.home / ".config")
        result = self.install("--agent", "opencode")
        self.assertIn("agent setup failed for: opencode", result.stderr)
        self.assertEqual((managed / "SKILL.md").read_text(), "managed\n")
