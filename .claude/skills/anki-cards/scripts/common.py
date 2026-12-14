"""Shared helpers: language config, AnkiConnect, text normalization, paths."""
import json
import os
import re
import unicodedata
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Per-language config. `wr` / `sd` names are what the anki-lingo scrapers expect.
# `health` is a known-good word used to verify each source before a run.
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
        "tatoeba": "por", "forvo_tag": "pt_br", "forvo_regions": ["pt_br", "pt"],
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
