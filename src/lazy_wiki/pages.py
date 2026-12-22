"""Pure page logic: link parsing, page tree, format lint, and the edits behind the ask box."""

import hashlib
import os
import re
import tempfile

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
FOOTER = re.compile(r"commit ([a-f0-9]{4,64}|unavailable)\Z")
DEEP_LINK = re.compile(r"\s*(?:\d+\. |[-*] )?\[([^\]]+)\]\((stub|(?:\./)?[A-Za-z0-9][A-Za-z0-9_-]*\.md)\)\s*")
SECTION_ORDER = ["answer", "details", "caveats", "dig deeper"]


def checked_page(store, topic, page):
    if not (NAME.fullmatch(topic) and NAME.fullmatch(page)):
        return None
    path = store / topic / f"{page}.md"
    return path if path.resolve() == path else None


def topic_dirs(store):
    if not store.is_dir():
        return []
    return sorted((d for d in store.iterdir() if NAME.fullmatch(d.name) and not d.is_symlink() and d.is_dir()),
                  key=lambda d: (-d.stat().st_mtime_ns, d.name))


def topic_title(topic):
    index = checked_page(topic.parent, topic.name, "index")
    if index and index.is_file():
        with index.open(errors="replace") as file:
            return next((line[2:].strip() for line in file if line.startswith("# ")), None)
    return None


def links(md):
    """Same-folder page names a page links to, in order."""
    return list(dict.fromkeys(name for _, name in page_links(md)))


def page_links(md):
    lines = md.splitlines(keepends=True)
    for start, end in prose_ranges(lines):
        for label, href in LINK.findall("".join(lines[start:end])):
            name = href.removeprefix("./").removesuffix(".md")
            if href.endswith(".md") and NAME.fullmatch(name):
                yield label, name


def is_stub(topic_dir, page):
    """A missing page may be generated only if an existing page in the topic links to it."""
    return stub_source(topic_dir / f"{page}.md") is not None


def stub_source(path):
    """Return the first linking page and label, preferring the topic index."""
    for parent in sorted(path.parent.glob("*.md"), key=lambda p: (p.name != "index.md", p.name)):
        if parent == path or not NAME.fullmatch(parent.stem) or parent.is_symlink() or not parent.is_file():
            continue
        for label, name in page_links(parent.read_text(errors="replace")):
            if name == path.stem:
                return parent, label
    return None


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


def prose_ranges(lines):
    """Yield the half-open line ranges outside fenced code blocks."""
    fence = None
    start = 0
    for i, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\r\n"))
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
                start = i + 1
        elif marker:
            if start < i:
                yield start, i
            fence = marker[1]
    if not fence and start < len(lines):
        yield start, len(lines)


def visible_lines(md):
    lines = md.splitlines()
    for start, end in prose_ranges(lines):
        for i in range(start, end):
            line = lines[i]
            yield i, line


def lint(md, *, published=False, initial=False):
    """Page-format limit violations (see SKILL.md), shown as a banner on the page."""
    sec, counts, sections, deep, footers = None, {}, [], [], []
    lines = md.rstrip().splitlines()
    for i, line in visible_lines(md):
        if line.startswith("## "):
            sec = line[3:].strip().lower()
            sections.append(sec)
        elif line.startswith("commit "):
            footers.append(i)
        elif line.strip() and not line.startswith("# "):
            if sec == "dig deeper":
                deep.append(line)
            else:
                counts[sec] = counts.get(sec, 0) + 1
    out = [] if "answer" in sections else ["no ## Answer section"]
    for name, limit in (("answer", 5), ("details", 5), ("caveats", 4)):
        if counts.get(name, 0) > limit:
            out.append(f"{name.capitalize()}: {counts[name]} lines (max {limit})")
    if (total := sum(counts.values())) > 15:
        out.append(f"{total} text lines (max 15)")
    if published:
        if not lines or not re.fullmatch(r"# \S.*", lines[0]):
            out.append("page must start with a title")
        if sections != [name for name in SECTION_ORDER if name in sections] or sections[:1] != ["answer"]:
            out.append("invalid section order")
        if not counts.get("answer"):
            out.append("empty Answer")
        if initial and "details" not in sections:
            out.append("no ## Details section")
        if initial and not 2 <= len(deep) <= 4:
            out.append("Dig deeper must contain 2–4 links on a new page")
        if any(not (m := DEEP_LINK.fullmatch(line)) or m[2] == "stub" for line in deep):
            out.append("Dig deeper requires same-folder Markdown links")
        if footers != [len(lines) - 1] or not FOOTER.fullmatch(lines[-1]):
            out.append("missing or invalid commit footer")
    return out


def next_page_number(topic_dir, reserved=()):
    """Number after every written or linked page in the topic."""
    names = set(reserved)
    for md in topic_dir.glob("*.md"):
        names.add(md.stem)
        if NAME.fullmatch(md.stem) and md.is_file() and not md.is_symlink():
            names.update(links(md.read_text(errors="replace")))
    return max((int(m[1]) for x in names if (m := re.match(r"(\d+)-", x))), default=0) + 1


def numbered_page_name(n, text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "page"
    return f"{n}-{slug}"


def new_page_name(topic_dir, text):
    return numbered_page_name(next_page_number(topic_dir), text)


def page_revision(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


UNREADABLE = ("no ## Answer section", "empty Answer", "page must start with a title")


def publish(path, markdown, *, commit="unavailable", revision=None, strict=True):
    """Length limits never block (the viewer's banner offers a Fix); strict=False also keeps any readable page."""
    if path.resolve() != path:
        raise ValueError("The wiki page path changed during generation.")
    if revision is None and path.exists():
        return False  # The first completed writer owns the destination.
    if revision is not None:
        if not path.is_file() or page_revision(path) != revision:
            raise ValueError("The page changed while you were editing; use a fresh copy.")
        last = path.read_text().rstrip().splitlines()[-1:]
        if last and (footer := FOOTER.fullmatch(last[0])):
            commit = footer[1]
    lines = markdown.strip().splitlines()
    next_number = None
    deep = False
    for i, line in visible_lines(markdown.strip()):
        if line.startswith("## "):
            deep = line[3:].strip().lower() == "dig deeper"
        elif deep and (m := DEEP_LINK.fullmatch(line)) and m[2] == "stub":
            if next_number is None:
                next_number = next_page_number(path.parent, links(markdown))
            name = numbered_page_name(next_number, m[1])
            next_number += 1
            lines[i] = line[:m.start(2)] + name + ".md" + line[m.end(2):]
        if i == len(lines) - 1 and FOOTER.fullmatch(line):
            lines.pop()
    result = "\n".join(lines).rstrip() + f"\n\ncommit {commit}\n"
    soft = set(lint(result)) - set(UNREADABLE)  # line-count limits: the viewer warns, publishing doesn't reject
    issues = [i for i in lint(result, published=True, initial=revision is None) if i not in soft]
    if not strict:
        issues = [issue for issue in issues if issue in UNREADABLE]
    if issues:
        raise ValueError("Page does not follow the wiki format: " + "; ".join(issues))
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        staged = type(path)(file.name)
        file.write(result)
    try:
        if revision is not None:
            if path.resolve() != path or page_revision(path) != revision:
                raise ValueError("The page changed while you were editing; use a fresh copy.")
            os.replace(staged, path)
        else:
            try:
                os.link(staged, path)
            except FileExistsError:
                return False
    finally:
        staged.unlink(missing_ok=True)
    return True


def link_selection(md, sel, href):
    """Turn the first occurrence of selected text (outside code fences) into a link; None if not found."""
    pattern = re.compile(r"\s+".join(map(re.escape, sel.split())))
    lines = md.splitlines(keepends=True)
    for start, end in prose_ranges(lines):
        prose = "".join(lines[start:end])
        m = pattern.search(prose)
        if m and not re.search(r"[\[\]`]", m[0]):  # don't nest links or split inline code
            linked = f"{prose[:m.start()]}[{m[0]}]({href}){prose[m.end():]}"
            return "".join(lines[:start]) + linked + "".join(lines[end:])
    return None


def add_dig_deeper(md, label, href):
    """Append a numbered link to the page's Dig deeper section (created if missing)."""
    lines = md.rstrip("\n").split("\n")
    section = next((i for i, line in visible_lines(md) if line.rstrip().lower() == "## dig deeper"), None)
    if section is None:
        end = len(lines) - (lines[-1].startswith("commit ") if lines else 0)
        lines[end:end] = ["## Dig deeper", ""]
        section = end
    start = section + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith(("## ", "commit "))), len(lines))
    while end > start and not lines[end - 1].strip():
        end -= 1
    n = sum(bool(re.match(r"\d+\. ", x)) for x in lines[start:end]) + 1
    lines[end:end] = [f"{n}. [{label}]({href})"] + ([""] if end < len(lines) and lines[end].strip() else [])
    return "\n".join(lines) + "\n"
