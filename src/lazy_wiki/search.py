"""Rank saved pages for a query: semantic with the optional `search` extra (fastembed), word match otherwise."""

import hashlib
import os
import re
import stat
import threading
from pathlib import Path

from .pages import NAME

MODEL = "BAAI/bge-small-en-v1.5"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lazy-wiki"
VECTORS = CACHE / f"vectors-{MODEL.replace('/', '_')}.npz"
SNIPPET = 220
LIMIT = 20

_lock = threading.Lock()  # one model and vector cache per server, shared by request threads
_model = None  # None: not loaded yet; False: fastembed not installed
_vectors = {}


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
    """Title and the paragraphs a snippet can show; blank lines and headings end a paragraph."""
    first, _, body = raw.partition("\n")
    paragraphs, lines = [], []
    for line in [*body.splitlines(), ""]:
        if line.strip() and not line.lstrip().startswith("#"):
            lines.append(line)
        elif lines:
            paragraphs.append(" ".join(visible("\n".join(lines)).split()))
            lines = []
    title = " ".join(visible(first).split()) or fallback
    return title, paragraphs or [title]


def word_score(query, text):
    """Share of query words in the text, plus 1 when the whole query appears."""
    words = set(re.findall(r"\w+", query.casefold()))
    found = words & set(re.findall(r"\w+", text.casefold()))
    return len(found) / max(len(words), 1) + (normalized(query) in normalized(text))


def snippet(query, text):
    if len(text) <= SNIPPET:
        return text
    folded = text.casefold()
    hits = [i for word in re.findall(r"\w+", query.casefold()) if (i := folded.find(word)) >= 0]
    start = max(0, min(hits, default=0) - SNIPPET // 4)
    start = text.rfind(" ", 0, start) + 1 if start else 0
    end = text.rfind(" ", start, start + SNIPPET)
    end = end if end > start else start + SNIPPET
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def embedder():
    global _model, _vectors
    if _model is None:
        try:
            import numpy as np
            from fastembed import TextEmbedding
        except ImportError:
            _model = False
        else:
            if VECTORS.exists():
                with np.load(VECTORS) as saved:
                    _vectors = dict(zip(saved["keys"].tolist(), saved["vectors"]))
            _model = TextEmbedding(MODEL, cache_dir=str(CACHE / "models"))  # default cache is a temp dir
    return _model


def semantic_scores(query, texts):
    """Cosine similarity of each text to the query; None without fastembed."""
    with _lock:
        model = embedder()
        if not model:
            return None
        import numpy as np
        keys = [hashlib.sha256(text.encode()).hexdigest() for text in texts]
        missing = {key: text for key, text in zip(keys, texts) if key not in _vectors}
        if missing:
            # Small batches pad less: 8 used 0.5 GB and 10 s on 343 paragraphs; the default 256 used 6 GB and 20 s.
            _vectors.update(zip(missing, model.embed(list(missing.values()), batch_size=8)))
            # shortcut: vectors of deleted or edited paragraphs stay cached; prune if the file grows large.
            CACHE.mkdir(parents=True, exist_ok=True)
            staged = VECTORS.with_suffix(".tmp.npz")  # atomic swap: several servers may share the cache
            np.savez(staged, keys=np.array(list(_vectors)), vectors=np.array(list(_vectors.values())))
            os.replace(staged, VECTORS)
        query_vector = next(model.query_embed(query))
        return [float(_vectors[key] @ query_vector) for key in keys]


def rank(query, pages):
    """`pages`: (item, raw markdown, fallback title). Returns ([(item, title, snippet)], semantic)."""
    parsed = [(item, *page_parts(raw, fallback)) for item, raw, fallback in pages]
    texts = [f"{title}\n{paragraph}" for _, title, paragraphs in parsed for paragraph in paragraphs]
    semantic = semantic_scores(query, texts) if texts else None
    scores = iter(semantic or [])
    best = []
    for item, title, paragraphs in parsed:
        title_score = word_score(query, title)
        # Word hits keep exact identifiers on top; semantic similarity finds other phrasings.
        score, paragraph = max((word_score(query, p) + title_score + (next(scores) if semantic else 0), p)
                               for p in paragraphs)
        if semantic or score > 0:
            best.append((score, item, title, snippet(query, paragraph)))
    best.sort(key=lambda result: -result[0])
    return [(item, title, text) for _, item, title, text in best[:LIMIT]], semantic is not None
