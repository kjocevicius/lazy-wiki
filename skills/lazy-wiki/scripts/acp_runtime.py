"""Select an ACP adapter and load its optional Python runtime."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from acp_writer import COMMANDS, Writer
from agent import log


def open_writer(args, host):
    setting = os.environ.get("LAZY_WIKI_ACP") or "auto"
    override = args.acp_command
    name = args.acp
    if not (override or name):
        if setting == "off":
            return None, ""
        override = os.environ.get("LAZY_WIKI_ACP_COMMAND")
        if not override:
            name = host if setting == "auto" else setting
            if not name:
                return None, ""
    automatic = not (override or args.acp or setting != "auto" or args.acp_completion_only)
    try:
        if not override and name not in COMMANDS:
            raise ValueError(f"unknown ACP adapter {name!r}; use a preset or LAZY_WIKI_ACP_COMMAND")
        command = shlex.split(override) if override else COMMANDS[name]
        if not command or not shutil.which(command[0]):
            raise ValueError(f"ACP command not found: {command[0] if command else '(empty)'}")
        try:
            return Writer(command, args.acp_completion_only), name or args.agent or Path(command[0]).name
        except ImportError as error:
            bootstrap_sdk()
            entry = shlex.quote(str(Path(__file__).with_name("acp_server.py")))
            raise ValueError(f"ACP SDK unavailable; use uv run --locked --script {entry} with the same options") from error
    except (OSError, ValueError, TypeError) as error:
        if not automatic:
            raise
        log(f"{error}; using the existing request transport")
        return None, ""


def bootstrap_sdk():
    uv = shutil.which("uv")
    if not uv or os.environ.get("_LAZY_WIKI_BOOTSTRAPPED"):
        return
    entry = Path(__file__).with_name("acp_server.py")
    try:
        result = subprocess.run([uv, "run", "--locked", "--script", str(entry), "--print-python"],
                                check=True, capture_output=True, text=True, timeout=8)
        python = Path(result.stdout.strip())
        if python.is_absolute() and python.is_file():
            # Keep the PID and streams owned by the originating extension or shell.
            os.execve(python, [str(python), *sys.argv], {**os.environ, "_LAZY_WIKI_BOOTSTRAPPED": "1"})
    except (OSError, subprocess.SubprocessError) as error:
        log(f"could not load the ACP runtime through uv: {error}")
