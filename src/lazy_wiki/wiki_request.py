"""Page requests shared by the browser, ACP writer, and pasted-request CLI."""

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PageRequest:
    path: Path
    kind: str = "generate"
    text: str = ""
    parent: str = ""

    @property
    def question(self):
        return f'Explain "{self.text}"' if self.kind == "explain" else self.text

    def message(self):
        if self.kind == "change":
            return f"change {self.path}: {self.text}"
        base = f"generate {self.path}"
        if self.kind == "ask":
            return f"{base} (question from {self.parent}: {self.text})"
        if self.kind == "explain":
            return f'{base} (explain "{self.text}" as used in {self.parent})'
        return base

    @classmethod
    def parse(cls, message):
        message = re.sub(r"^(?:\[lazy-wiki\]|LAZYWIKI)\s+", "", message.strip())
        match = re.fullmatch(r"(generate|change) (.+?\.md)(?=$|:| \((?:question from |explain ))(.*)", message, re.DOTALL)
        if not match:
            raise ValueError("Expected 'generate <path>' or 'change <path>: <instruction>'.")
        action, target, suffix = match.groups()
        path = Path(target)
        if action == "change":
            if suffix.startswith(":") and (text := suffix[1:].strip()):
                return cls(path, "change", text)
            raise ValueError("Expected a change instruction.")
        if not suffix:
            return cls(path)
        if ask := re.fullmatch(r" \(question from ([^/]+?\.md): (.+)\)", suffix, re.DOTALL):
            return cls(path, "ask", ask[2], ask[1])
        if explain := re.fullmatch(r' \(explain "(.+)" as used in ([^/]+?\.md)\)', suffix, re.DOTALL):
            return cls(path, "explain", explain[1], explain[2])
        raise ValueError("Invalid generate request suffix.")
