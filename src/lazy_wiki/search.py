"""Rank saved pages by semantic similarity and word matches."""

import hashlib
import os
import re
import sqlite3
import stat
import threading
from contextlib import closing
from itertools import chain
from pathlib import Path

from .agent import log
from .pages import FOOTER, NAME, prose_ranges

MODEL = "BAAI/bge-small-en-v1.5"
MODEL_CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lazy-wiki" / "models"
BATCH_SIZE = 8
VECTOR_DB = Path.home() / ".lazy-wiki" / "vectors.sqlite3"
SNIPPET = 220
LIMIT = 20

_lock = threading.Lock()  # serialize model use between search and background warming
_model = None  # None: not loaded yet; False: unavailable


def page_files(store, topic=None):
    """Return regular wiki files and their metadata, plus whether the scan was incomplete."""
    files = {}
    incomplete = False
    try:
        topics = [store / topic] if topic else sorted(store.iterdir())
    except OSError:
        return files, True
    for folder in topics:
        try:
            if not NAME.fullmatch(folder.name) or not stat.S_ISDIR(folder.lstat().st_mode):
                continue
            paths = sorted(folder.iterdir())
        except OSError:
            incomplete = True
            continue
        for path in paths:
            if path.suffix != ".md" or not NAME.fullmatch(path.stem):
                continue
            try:
                info = path.lstat()
            except OSError:
                incomplete = True
                continue
            if stat.S_ISREG(info.st_mode):
                files[path] = info
    return files, incomplete


def collect(stores, topic=None):
    """Return ([(item, raw markdown, fallback title)], incomplete) for the requested scope."""
    if topic is not None and not NAME.fullmatch(topic):
        raise ValueError(f"Invalid topic: {topic}")
    pages, incomplete = [], False
    for key, store in stores:
        files, partial = page_files(store, topic)
        incomplete |= partial
        for path in files:
            try:
                raw = path.read_text(errors="replace")
            except OSError:
                incomplete = True
                continue
            pages.append(((key, path.parent.name, path), raw, path.stem))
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
    from fastembed import TextEmbedding

    try:
        _model = TextEmbedding(MODEL, cache_dir=str(MODEL_CACHE_DIR))
    except (OSError, RuntimeError, ValueError) as error:
        log(f"semantic search unavailable: {error}")
        _model = False

    return _model


def passage_vectors(model, texts):
    import numpy as np

    keys = [hashlib.sha256(text.encode()).digest() for text in texts]
    passages = dict(zip(keys, texts))
    vectors = {}

    VECTOR_DB.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(VECTOR_DB, timeout=1)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS vectors (
                    model TEXT,
                    hash BLOB,
                    vector BLOB NOT NULL,
                    PRIMARY KEY (model, hash)
                ) WITHOUT ROWID
            """)
            missing = {}
            for key, text in passages.items():
                row = db.execute(
                    "SELECT vector FROM vectors WHERE model = ? AND hash = ?", (MODEL, key)
                ).fetchone()
                if row is None:
                    missing[key] = text
                else:
                    vectors[key] = np.frombuffer(row[0], dtype="<f4")
            if missing:
                # Small batches limit padding and peak memory.
                embedded = model.embed(list(missing.values()), batch_size=BATCH_SIZE)
                fresh = dict(zip(missing, embedded, strict=True))
                db.executemany("INSERT OR IGNORE INTO vectors VALUES (?, ?, ?)",
                               ((MODEL, key, np.asarray(vector, dtype="<f4").tobytes())
                                for key, vector in fresh.items()))
                vectors.update(fresh)
    except sqlite3.Error as error:
        raise OSError(f"Could not use search cache {VECTOR_DB}: {error}") from error
    return [vectors[key] for key in keys]


def semantic_scores(query, texts):
    """Cosine similarity of each text to the query; None if semantic search is unavailable."""
    with _lock:
        model = embedder()
        if not model:
            return None
        vectors = passage_vectors(model, texts)
        query_vector = next(model.query_embed(query))
        return [float(vector @ query_vector) for vector in vectors]


def passage_texts(title, paragraphs):
    return [f"{title}\n{paragraph}" for paragraph in paragraphs]


def page_revisions(root):
    files, _ = page_files(root)
    return {path: (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
            for path, info in files.items()}


def warm_page(path):
    """Return False if the model is unavailable and polling should stop."""
    try:
        title, paragraphs, _ = page_parts(path.read_text(errors="replace"), path.stem)
        with _lock:
            model = embedder()
            if not model:
                return False
            passage_vectors(model, passage_texts(title, paragraphs))
    except (OSError, RuntimeError, ValueError) as error:
        log(f"could not warm search cache for {path}: {error}")
    return True


def warm_changes(root, stop):
    """Warm new and changed pages in the active wiki. Search fills other cache misses."""
    previous = page_revisions(root)
    while not stop.wait(2):
        current = page_revisions(root)
        for path, revision in current.items():
            if previous.get(path) != revision and not warm_page(path):
                return
        previous = current


def rank(query, pages):
    """`pages`: (item, raw markdown, fallback title). Returns ([(item, title, snippet)], semantic)."""
    if not pages:
        return [], False
    phrase = normalized(query)
    words = set(re.findall(r"\w+", phrase))
    parsed = [(item, *page_parts(raw, fallback)) for item, raw, fallback in pages]
    texts = [text for _, title, paragraphs, _ in parsed for text in passage_texts(title, paragraphs)]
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
