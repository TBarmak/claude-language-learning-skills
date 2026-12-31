"""Shared helpers: language config, AnkiConnect, text normalization, paths."""
import json
import os
import re
import unicodedata
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Per-language config. `wr` / `sd` names are what the anki-lingo scrapers expect.
# `health` is a known-good word used to verify each source before a run.
# `forvo_regions` is a strict allowlist of Forvo accent sections, best first: a
# recording from any other section (another language or accent) is never used.
LANGS = {
    "es": {
        "name": "español", "deck": "Español", "model": "Español",
        "tatoeba": "spa", "forvo_tag": "es_es", "forvo_regions": ["es_latam", "es_es"],
        "piper": "es_ES-davefx-medium", "say": "Monica",
        "sources": ["wordreference", "spanishdict", "linguee"],
        "health": "hablar",
    },
    "fr": {
        "name": "français", "deck": "Français", "model": "Français",
        "tatoeba": "fra", "forvo_tag": "fr", "forvo_regions": ["fr"],
        "piper": "fr_FR-siwis-medium", "say": "Thomas",
        "sources": ["wordreference", "larousse", "linguee"],
        "health": "couteau",
    },
    "pt": {
        "name": "português", "deck": "Português", "model": "Português",
        "tatoeba": "por", "forvo_tag": "pt_br", "forvo_regions": ["pt_br"],
        "piper": "pt_BR-faber-medium", "say": "Luciana",
        "sources": ["wordreference", "michaelis", "semanticar", "linguee"],
        "health": "abacaxi",
    },
}
LANG_ALIASES = {"pt-br": "pt", "spanish": "es", "french": "fr", "portuguese": "pt",
                "español": "es", "français": "fr", "português": "pt"}

NATIVE = "english"

# Leading articles stripped before comparing input to a dictionary headword.
ARTICLES = re.compile(
    r"^(el|la|los|las|un|una|le|les|l'|l’|une|des|o|a|os|as|um|uma)\s*", re.I)

BLOCK_STATUSES = (403, 429, 503)

EXIT_DUPES = 2       # duplicates found, need user decisions
EXIT_BLOCKED = 3     # a source (scraper or Forvo) is rate-limiting / unreachable
EXIT_UNHEALTHY = 4   # a source failed its health check (scraper probably broken)


def lang_cfg(code):
    code = LANG_ALIASES.get(code.lower(), code.lower())
    if code not in LANGS:
        raise SystemExit(f"unknown language {code!r}; known: {', '.join(LANGS)}")
    return code, LANGS[code]


def ac(action, **params):
    req = json.dumps({"action": action, "version": 6, "params": params}).encode()
    try:
        r = json.load(urllib.request.urlopen("http://localhost:8765", req, timeout=60))
    except OSError as e:
        raise SystemExit(f"AnkiConnect unreachable ({e}). Is Anki open with AnkiConnect installed?")
    if r["error"]:
        raise RuntimeError(f"AnkiConnect {action}: {r['error']}")
    return r["result"]


def slug(text, maxlen=60):
    norm = unicodedata.normalize("NFKD", text)
    norm = "".join(c for c in norm if not unicodedata.combining(c)).lower()
    return (re.sub(r"[^a-z0-9]+", "_", norm).strip("_") or "x")[:maxlen]


def strip_html(s):
    s = re.sub(r"<br\s*/?>", " ", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    import html
    return re.sub(r"\s+", " ", html.unescape(s).replace("\xa0", " ")).strip()


# Common English words that are not words in Spanish, French or Portuguese
# (so no "a", "me", "do", "as", "on", "for", "has", "son"...). One is enough to
# reject an example sentence, which also catches quoted English.
ENGLISH = set("""
the and of is was were are been being be with without this that these those there
have had having you your yours they them their his her hers she we our its it
because would could should can't couldn't didn't doesn't isn't wasn't won't don't
i'm i'll i've it's he's she's what when where which who whose why how not nothing
from into out about after before between through under over by at any every each
much many most more very only just also then than while if my went goes going gone
get gets got make makes made making take takes took give gives gave good bad better
best new old people someone something always never again back down up off here
""".split())
# Words that show a sentence is in the target language.
TARGET_WORDS = {
    "es": set("""el la los las un una unos unas de del al en que y es son está están fue era ser
        con por para como más pero su sus se lo le les mi tu yo él ella este esta eso ese esa muy
        ya hay si cuando no nos han ha he""".split()),
    "fr": set("""le la les un une des du de au aux en que qui et est sont était être avec pour par
        dans sur ce cette ces il elle ils elles je tu nous vous son sa ses mon ma mes ne pas plus
        se si mais où y leur""".split()),
    "pt": set("""o os um uma uns umas de do da dos das em no na nos nas ao aos à às que e é são
        está foi era ser com por para pra como mais mas seu sua seus suas se ele ela eles elas eu
        você não já há quando meu minha este esta isso esse essa pelo pela muito tá""".split()),
}
TARGET_WORDS["es"] -= {"no", "he"}   # also English
TARGET_WORDS["pt"] -= {"do", "no"}


def _words(text):
    return set(re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text.lower().replace("’", "'")))


def has_english(sentence):
    return bool(_words(sentence) & ENGLISH)


def word_stem(line):
    """Rough stem: "negligenciado" -> "negligenciad", so inflections match."""
    w = norm_headword(line)
    return w[:max(4, len(w) - 2)]


def in_target_language(sentence, code, line):
    """False if a scraped example contains English, or has nothing that marks it
    as the target language (the card's own word, a function word, an accent)."""
    if has_english(sentence):
        return False
    text = sentence.lower().replace("’", "'")
    if word_stem(line) in text:
        return True
    words = _words(sentence)
    words |= {part for w in words for part in w.split("'")}
    return bool(words & TARGET_WORDS[code] or re.search(r"[áàâãäéèêëíîïóôõöúùûüçñœ¿¡]|\b[ldjnmtsc]'", text))


def norm_headword(s):
    """Normalize for word-vs-phrase matching: lowercase, drop [sth]/(..)
    placeholders, leading articles, punctuation and extra spaces."""
    s = strip_html(s).lower().replace("’", "'")
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", s)
    s = re.sub(r"[¡!¿?.,;:\"]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return ARTICLES.sub("", s).strip()


def work_dir(input_path):
    stem = os.path.splitext(os.path.basename(input_path))[0]
    d = os.path.join("output", "anki-cards", stem)
    os.makedirs(d, exist_ok=True)
    return d


def load_json(path, default=None):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
