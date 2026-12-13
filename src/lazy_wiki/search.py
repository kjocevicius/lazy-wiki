"""Rank saved pages for a query: semantic with the optional `search` extra (fastembed), word match otherwise."""

import hashlib
import os
import re
import sqlite3
import stat
import threading
from contextlib import closing, nullcontext
from itertools import chain
from pathlib import Path

from .agent import log
from .pages import FOOTER, NAME, prose_ranges

MODEL = "BAAI/bge-small-en-v1.5"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lazy-wiki"
VECTORS = CACHE / "vectors.sqlite3"
SNIPPET = 220
LIMIT = 20

_lock = threading.Lock()  # serialize model use between search and background warming
_model = None  # None: not loaded yet; False: unavailable


def collect(stores, topic=None):
    """Saved pages of `stores` ((key, store dir) pairs), or of one topic. Returns ([(item, raw, stem)], incomplete)."""
    if topic is not None and not NAME.fullmatch(topic):
        raise ValueError(f"Invalid topic: {topic}")
    pages, incomplete = [], False
    for key, store in stores:
        try:
            topics = [store / topic] if topic else sorted(store.iterdir())
        except OSError:
            incomplete = True
            continue
        for topic_dir in topics:
            try:
                if not stat.S_ISDIR(topic_dir.lstat().st_mode) or not NAME.fullmatch(topic_dir.name):
                    continue
                for path in sorted(topic_dir.iterdir()):
                    if path.suffix != ".md" or not NAME.fullmatch(path.stem):
                        continue
                    try:
                        if stat.S_ISREG(path.lstat().st_mode):
                            pages.append(((key, topic_dir.name, path), path.read_text(errors="replace"), path.stem))
                    except OSError:
                        incomplete = True
            except OSError:
                incomplete = True
    return pages, incomplete


def visible(text):
    text = re.sub(r"!?\[([^]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)
    text = re.sub(r"(?<!\w)(\*\*|__|\*|_)(\S(?:.*?\S)?)\1(?!\w)", r"\2", text)
    return text.replace("`", "")


def normalized(text):
    return " ".join(text.casefold().split())


def page_parts(raw, fallback):
    """Return the title, searchable passages, and first paragraph of the Answer section."""
    first, _, body = raw.partition("\n")
    body_lines = body.rstrip().splitlines()
    if body_lines and FOOTER.fullmatch(body_lines[-1]):
        body_lines.pop()
    headings = {i: body_lines[i][3:].strip().casefold()
                for start, end in prose_ranges(body_lines)
                for i in range(start, end) if body_lines[i].startswith("## ")}
    paragraphs, lines = [], []
    section = answer = ""
    for i, line in enumerate(chain(body_lines, ("",))):
        if line.strip() and not line.lstrip().startswith("#"):
            lines.append(line)
            continue
        if lines and section != "dig deeper":
            text = " ".join(visible("\n".join(lines)).split())
            if text:
                paragraphs.append(text)
                if section == "answer" and not answer:
                    answer = text
        lines.clear()
        section = headings.get(i, section)
    title = " ".join(visible(first).split()) or fallback
    return title, paragraphs or [title], answer


def word_score(words, phrase, text):
    """Share of query words in the text, plus 1 when the whole phrase appears."""
    text = normalized(text)
    found = words.intersection(re.findall(r"\w+", text))
    return len(found) / (len(words) or 1) + (phrase in text)


def snippet(query, text):
    if len(text) <= SNIPPET:
        return text
    folded = text.casefold()
    hits = [i for word in re.findall(r"\w+", query.casefold()) if (i := folded.find(word)) >= 0]
    start = max(0, min(hits, default=0) - SNIPPET // 4)
    start = text.rfind(" ", 0, start) + 1 if start else 0
    end = min(len(text), start + SNIPPET)
    if end < len(text) and (space := text.rfind(" ", start, end)) > start:
        end = space
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def embedder():
    global _model
    if _model is not None:
        return _model
    try:
        from fastembed import TextEmbedding
    except ImportError:
        _model = False
        return _model
    try:
        _model = TextEmbedding(MODEL, cache_dir=str(CACHE / "models"))
    except (OSError, RuntimeError, ValueError) as error:
        log(f"semantic search unavailable: {error}")
        _model = False
        return _model

    return _model


def passage_vectors(model, texts):
    import numpy as np

    keys = [hashlib.sha256(text.encode()).digest() for text in texts]
    missing = dict(zip(keys, texts))
    vectors = {}
    with closing_cache() as db:
        if db is not None:
            try:
                for key in missing:
                    row = db.execute("SELECT vector FROM vectors WHERE model = ? AND hash = ?", (MODEL, key)).fetchone()
                    if row is not None:
                        vectors[key] = np.frombuffer(row[0], dtype="<f4")
            except sqlite3.Error as error:
                log(f"could not read search cache {VECTORS}: {error}")
        missing = {key: text for key, text in missing.items() if key not in vectors}
        if missing:
            # Small batches limit padding and peak memory.
            fresh = dict(zip(missing, model.embed(list(missing.values()), batch_size=8), strict=True))
            vectors.update(fresh)
            if db is not None:
                try:
                    with db:
                        db.executemany("INSERT OR IGNORE INTO vectors VALUES (?, ?, ?)",
                                       ((MODEL, key, np.asarray(vector, dtype="<f4").tobytes())
                                        for key, vector in fresh.items()))
                except sqlite3.Error as error:
                    log(f"could not save search cache {VECTORS}: {error}")
    return [vectors[key] for key in keys]


def closing_cache():
    db = None
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(VECTORS, timeout=1)
        db.execute("CREATE TABLE IF NOT EXISTS vectors (model TEXT, hash BLOB, vector BLOB NOT NULL, "
                   "PRIMARY KEY (model, hash)) WITHOUT ROWID")
    except (OSError, sqlite3.Error) as error:
        if db is not None:
            db.close()
        log(f"could not open search cache {VECTORS}: {error}")
        return nullcontext()
    return closing(db)


def semantic_scores(query, texts):
    """Cosine similarity of each text to the query; None if semantic search is unavailable."""
    with _lock:
        model = embedder()
        if not model:
            return None
        vectors = passage_vectors(model, texts)
        query_vector = next(model.query_embed(query))
        return [float(vector @ query_vector) for vector in vectors]


def warm_changes(root, stop):
    """Precompute passages for pages created or changed while the viewer runs."""
    # shortcut: poll the active wiki only; search fills misses in other wikis and while offline.
    previous = None
    while not stop.is_set():
        current = {}
        for path in root.glob("*/*.md"):
            try:
                if (not NAME.fullmatch(path.parent.name) or not NAME.fullmatch(path.stem)
                        or not stat.S_ISDIR(path.parent.lstat().st_mode)):
                    continue
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                revision = (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
                current[path] = revision
                if previous is None or previous.get(path) == revision:
                    continue
                title, paragraphs, _ = page_parts(path.read_text(errors="replace"), path.stem)
                with _lock:
                    if not (model := embedder()):
                        return
                    passage_vectors(model, [f"{title}\n{paragraph}" for paragraph in paragraphs])
            except (OSError, RuntimeError, ValueError) as error:
                log(f"could not warm search cache for {path}: {error}")
        previous = current
        stop.wait(2)


def rank(query, pages):
    """`pages`: (item, raw markdown, fallback title). Returns ([(item, title, snippet)], semantic)."""
    if not pages:
        return [], False
    phrase = normalized(query)
    words = set(re.findall(r"\w+", phrase))
    parsed = [(item, *page_parts(raw, fallback)) for item, raw, fallback in pages]
    texts = [f"{title}\n{paragraph}" for _, title, paragraphs, _ in parsed for paragraph in paragraphs]
    semantic = semantic_scores(query, texts)
    scores = iter(semantic) if semantic is not None else None
    best = []
    for item, title, paragraphs, answer in parsed:
        # Rank with all searchable passages; preview the Answer unless another passage has better word hits.
        score, match = float("-inf"), paragraphs[0]
        best_words, preview = 0, answer
        for paragraph in paragraphs:
            words_score = word_score(words, phrase, paragraph)
            passage_score = words_score + (next(scores) if scores is not None else 0)
            if passage_score > score:
                score, match = passage_score, paragraph
            if words_score > best_words or (words_score == best_words and paragraph == answer):
                best_words, preview = words_score, paragraph
        score += word_score(words, phrase, title)
        if scores is not None or score > 0:
            best.append((score, item, title, preview or match))
    best.sort(key=lambda result: result[0], reverse=True)
    return [(item, title, snippet(query, paragraph)) for _, item, title, paragraph in best[:LIMIT]], scores is not None
