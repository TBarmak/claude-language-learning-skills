"""Uniform wrappers around the anki-lingo scrapers.

Each source returns {"entries": [...], "url": str, "found": bool}. A parse
error means "not found" (most scrapers crash on unknown words rather than
returning 404). A block / network error raises SourceBlocked.
"""
import time

from common import NATIVE
from scrapers.http_client import SourceBlocked  # noqa: F401  (re-exported)
from scrapers.larousse_fr import scrape_larousse
from scrapers.linguee import scrape_linguee
from scrapers.michaelis_br import scrape_michaelis
from scrapers.semanticar_br import scrape_semanticar
from scrapers.spanishdict import scrape_spanishdict
from scrapers.word_reference import scrape_word_reference

SCRAPE_DELAY = 0.4  # politeness delay between requests

LABELS = {
    "wordreference": "WordReference", "spanishdict": "SpanishDict",
    "larousse": "Larousse", "michaelis": "Michaelis", "semanticar": "Semanticar",
    "linguee": "Linguee",
}


def _call(source, word, lang_name):
    if source == "wordreference":
        return scrape_word_reference(word, lang_name, NATIVE)
    if source == "spanishdict":
        return scrape_spanishdict(word, lang_name)
    if source == "larousse":
        return scrape_larousse(word)
    if source == "michaelis":
        return scrape_michaelis(word)
    if source == "semanticar":
        return scrape_semanticar(word)
    if source == "linguee":
        return scrape_linguee(word, lang_name, NATIVE)
    raise ValueError(source)


def scrape(source, word, lang_name):
    time.sleep(SCRAPE_DELAY)
    try:
        res = _call(source, word, lang_name)
    except SourceBlocked:
        raise
    except Exception:
        return {"entries": [], "url": "", "found": False}
    entries, url, status = res[0], res[1], res[2]
    entries = entries or []
    return {"entries": entries, "url": url, "found": status == 200 and bool(entries)}


def health_check(sources, word, lang_name):
    """Return {source: None if healthy else reason}."""
    out = {}
    for s in sources:
        try:
            r = scrape(s, word, lang_name)
            out[s] = None if r["found"] else f"no entries for known word {word!r} (page layout changed?)"
        except SourceBlocked as e:
            out[s] = f"blocked: {e}"
    return out
