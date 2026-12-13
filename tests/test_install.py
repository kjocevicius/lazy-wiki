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
        (self.home / "bin").mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "INSTALL_LOG": str(self.log),
                    "PATH": f"{self.home}:/usr/bin:/bin"}
        for path in (self.home / "uv", self.home / "omp", self.home / "bin" / "lwiki"):
            path.write_text(f'#!/bin/sh\nprintf "%s %s\\n" "{path.name}" "$*" >> "$INSTALL_LOG"\n'
                            '[ "$*" = "tool dir --bin" ] && printf "%s\\n" "$HOME/bin"\nexit 0\n')
            path.chmod(0o755)

    def install(self, *args):
        return subprocess.run(["bash", str(INSTALLER), *args], env=self.env, cwd=self.home, start_new_session=True,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False)

    def test_noninteractive_default_installs_extras_without_agent_setup(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn("uv tool install --upgrade lazy-wiki[acp,search]", calls)
        self.assertFalse(any(line.startswith("lwiki ") for line in calls), calls)

    def test_selected_agents_are_set_up_by_the_installed_cli(self):
        result = self.install("--agent", "omp", "--minimal")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn("uv tool install --upgrade lazy-wiki", calls)
        self.assertIn("lwiki setup omp", calls)

    def test_invalid_selection_fails_before_installing_anything(self):
        result = self.install("--agent", "unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown agent", result.stderr)
        self.assertFalse(self.log.exists())
