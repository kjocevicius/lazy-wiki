"""Pure page logic: link parsing, page tree, format lint, and the edits behind the ask box."""

import re

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")


def links(md):
    """Same-folder page names a page links to, in order."""
    out = []
    for _, href in LINK.findall(md):
        name = href.removeprefix("./")
        if name.endswith(".md") and NAME.match(name := name.removesuffix(".md")) and name not in out:
            out.append(name)
    return out


def is_stub(topic_dir, page):
    """A missing page may be generated only if an existing page in the topic links to it."""
    return any(page in links(md.read_text(errors="replace")) for md in topic_dir.glob("*.md"))


def page_tree(topic_dir, current, gen):
    """Markdown list of written pages and the names in gen (requested, not written yet), nested under the page that first links to them."""
    lines, seen = [], set()

    def walk(name, depth):
        path = topic_dir / f"{name}.md"
        if name in seen or not (path.is_file() or name in gen):
            return
        seen.add(name)
        if not path.is_file():  # "#gen" makes the CSS add a spinner
            link = f"[{name}]({name}.md#gen)"
            return lines.append("  " * depth + (f"- **{link}**" if name == current else f"- {link}"))
        text = path.read_text(errors="replace")
        title = text.partition("\n")[0].lstrip("# ").replace("[", "").replace("]", "").strip() or name
        lines.append("  " * depth + (f"- **{title}**" if name == current else f"- [{title}]({name}.md)"))
        for child in links(text):
            walk(child, depth + 1)

    walk("index", 0)
    return "\n".join(lines)


def lint(md):
    """Page-format limit violations (see SKILL.md), shown as a banner on the page."""
    fence = False
    sec, counts, sections = None, {}, set()
    for line in md.splitlines():
        if line.startswith("```"):
            fence = not fence
        elif fence:
            continue
        elif line.startswith("## "):
            sec = line[3:].strip().lower()
            sections.add(sec)
        elif line.strip() and not line.startswith(("# ", "commit ")) and sec != "dig deeper":
            counts[sec] = counts.get(sec, 0) + 1
    out = [] if "answer" in sections else ["no ## Answer section"]
    for name, limit in (("answer", 5), ("details", 5), ("caveats", 4)):
        if counts.get(name, 0) > limit:
            out.append(f"{name.capitalize()}: {counts[name]} lines (max {limit})")
    if (total := sum(counts.values())) > 15:
        out.append(f"{total} text lines (max 15)")
    return out


def new_page_name(topic_dir, text):
    """Next free '<n>-<slug>' name in the topic, numbered after every written or linked page."""
    names = {p.stem for p in topic_dir.glob("*.md")}
    for md in topic_dir.glob("*.md"):
        names.update(links(md.read_text(errors="replace")))
    n = max((int(m[1]) for x in names if (m := re.match(r"(\d+)-", x))), default=0) + 1
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "page"
    return f"{n}-{slug}"


def link_selection(md, sel, href):
    """Turn the first occurrence of selected text (outside code fences) into a link; None if not found."""
    pattern = re.compile(r"\s+".join(map(re.escape, sel.split())))
    parts = re.split(r"(^```.*?^```[^\n]*$)", md, flags=re.S | re.M)  # odd indexes are fenced blocks
    for i in range(0, len(parts), 2):
        m = pattern.search(parts[i])
        if m and not re.search(r"[\[\]`]", m[0]):  # don't nest links or split inline code
            parts[i] = f"{parts[i][:m.start()]}[{m[0]}]({href}){parts[i][m.end():]}"
            return "".join(parts)
    return None


def add_dig_deeper(md, label, href):
    """Append a numbered link to the page's Dig deeper section (created if missing)."""
    lines = md.rstrip("\n").split("\n")
    if "## Dig deeper" not in lines:
        end = len(lines) - (lines[-1].startswith("commit ") if lines else 0)
        lines[end:end] = ["## Dig deeper", ""]
    start = lines.index("## Dig deeper") + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith(("## ", "commit "))), len(lines))
    while end > start and not lines[end - 1].strip():
        end -= 1
    n = sum(bool(re.match(r"\d+\. ", x)) for x in lines[start:end]) + 1
    lines[end:end] = [f"{n}. [{label}]({href})"] + ([""] if end < len(lines) and lines[end].strip() else [])
    return "\n".join(lines) + "\n"
