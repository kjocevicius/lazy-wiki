import os
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[1] / "install.sh"
INSTALL_GUIDE = INSTALLER.parent / "docs/install.md"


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
            path.write_text(f'#!/bin/sh\nprintf "%s %s\\n" "{name}" "$*" >> "$INSTALL_LOG"\n'
                            'if [ "$*" = "tool dir --bin" ]; then printf "%s\\n" "$HOME"; fi\n')
            path.chmod(0o755)

    def install(self, *args):
        return subprocess.run(["bash", str(INSTALLER), *args], env=self.env, cwd=self.home, start_new_session=True,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False)

    def stub(self, name, body):
        path = self.home / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return path

    def quick_install(self):
        self.env["TMPDIR"] = str(self.home)
        command = INSTALL_GUIDE.read_text().split("```bash\n", 1)[1].split("```", 1)[0]
        result = subprocess.run(["bash", "-c", command], env=self.env, cwd=self.home, start_new_session=True,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False)
        self.assertFalse(list(self.home.glob("tmp.*")))
        return result

    def test_quick_install_does_not_run_a_failed_download(self):
        self.stub("gh", "printf 'uv tool install unexpected\\n'\nexit 42")
        result = self.quick_install()
        self.assertEqual(result.returncode, 42, result.stderr)
        self.assertFalse(self.log.exists())

    def test_quick_install_runs_a_successful_download(self):
        self.env["INSTALLER_SOURCE"] = str(INSTALLER)
        self.stub("gh", 'cat "$INSTALLER_SOURCE"')
        result = self.quick_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("uv tool install --upgrade lazy-wiki @ git+", self.log.read_text())

    def test_noninteractive_default_installs_only_the_cli(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertTrue(any(line.startswith("uv tool install --upgrade lazy-wiki @ git+") for line in calls))
        self.assertTrue(all(line.startswith("uv ") for line in calls), calls)

    def test_explicit_agent_and_acp_install_only_selected_components(self):
        result = self.install("--agent", "omp", "--acp")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertTrue(any(line.startswith("uv tool install --upgrade lazy-wiki[acp] @ git+") for line in calls))
        self.assertTrue(any(line.startswith("omp plugin install ") for line in calls))
        self.assertFalse(any(line.startswith("pi ") for line in calls))

    def test_invalid_selection_fails_before_installing_anything(self):
        result = self.install("--agent", "unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown agent", result.stderr)
        self.assertFalse(self.log.exists())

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

    def existing_opencode_skill(self):
        self.stub("opencode", "")
        self.stub("git", 'for a; do d=$a; done\nmkdir -p "$d/skills/lazy-wiki"\n'
                  'echo new > "$d/skills/lazy-wiki/SKILL.md"')
        dest = self.home / ".config/opencode/skills/lazy-wiki"
        dest.mkdir(parents=True)
        (dest / ".lwiki-installer").touch()
        (dest / "SKILL.md").write_text("previous skill\n")
        (dest / "stale.py").touch()
        self.env["XDG_CONFIG_HOME"] = str(self.home / ".config")
        return dest

    def test_opencode_update_drops_files_removed_upstream(self):
        dest = self.existing_opencode_skill()
        result = self.install("--agent", "opencode")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), [".lwiki-installer", "SKILL.md"])

    def test_opencode_update_preserves_previous_skill_on_failure(self):
        dest = self.existing_opencode_skill()
        failures = {
            "cp": 'echo partial > "${3%/}/SKILL.md"\nexit 1',
            "mv": 'if [ "${1##*/}" = new ]; then exit 1; fi\nexec /bin/mv "$@"',
        }
        for name, body in failures.items():
            with self.subTest(command=name):
                stub = self.stub(name, body)
                result = self.install("--agent", "opencode")
                stub.unlink()
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn("agent setup failed for: opencode", result.stderr)
                self.assertEqual((dest / "SKILL.md").read_text(), "previous skill\n")
                self.assertTrue((dest / ".lwiki-installer").is_file())
        result = self.install("--agent", "opencode")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((dest / "SKILL.md").read_text(), "new\n")
