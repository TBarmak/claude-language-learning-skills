"""Deterministic enrichment: Tatoeba sentences, concrete-noun test, Wikimedia images."""
import os
import re
import time

import requests

from common import SKILL_DIR

UA = {"User-Agent": "anki-cards-skill/0.1 (personal flashcard study tool)"}

# ---------------------------------------------------------------- Tatoeba ---


def tatoeba(word, lang3, limit=3):
    """Exact-form sentences from Tatoeba (CC BY 2.0 FR). Shortest first."""
    try:
        r = requests.get(
            "https://tatoeba.org/en/api_v0/search",
            params={"from": lang3, "query": f"={word}", "orphans": "no",
                    "unapproved": "no", "sort": "relevance"},
            headers=UA, timeout=20)
        if not r.ok:
            return []
        texts = [x["text"] for x in r.json().get("results", [])]
    except Exception:
        return []
    texts = [t for t in texts if 3 <= len(t.split()) <= 20]
    return sorted(texts, key=len)[:limit]


# --------------------------------------------------- concrete-noun test ---

_wn = None
_PHYS = None


def _wordnet():
    global _wn, _PHYS
    if _wn is None:
        import nltk
        d = os.path.join(SKILL_DIR, ".nltk_data")
        if not os.path.exists(os.path.join(d, "corpora", "wordnet.zip")) and \
           not os.path.isdir(os.path.join(d, "corpora", "wordnet")):
            nltk.download("wordnet", download_dir=d, quiet=True)
        nltk.data.path.insert(0, d)
        from nltk.corpus import wordnet as wn
        _wn, _PHYS = wn, wn.synset("physical_entity.n.01")
    return _wn


def _is_physical(synset):
    hyp = set(synset.closure(lambda s: s.hypernyms() + s.instance_hypernyms()))
    return _PHYS in hyp


def concreteness(term):
    """'yes' | 'no' | 'unsure' for an English noun.
    First WordNet sense physical -> yes; none of the top 3 physical -> no;
    otherwise (mixed, or unknown multiword) -> unsure (Claude decides)."""
    wn = _wordnet()
    ss = wn.synsets(term.strip().replace(" ", "_"), pos=wn.NOUN)[:3]
    if not ss:
        return "unsure" if " " in term.strip() else "no"
    flags = [_is_physical(s) for s in ss]
    if flags[0]:
        return "yes"
    if not any(flags):
        return "no"
    return "unsure"


NOUN_POS = re.compile(r"^(n|nm|nf|nmf|nm ?\+ ?f|nm, ?nf|s|sm|sf|smf|sm ?\+ ?f|s2g)\b|noun", re.I)


def is_noun_pos(pos):
    return bool(NOUN_POS.search((pos or "").strip()))


def image_term(translation):
    """'blade, chiv' -> 'blade'; 'the dog' -> 'dog'; drop (notes) and [sth]."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", translation)
    t = t.split(",")[0].split(";")[0].split("/")[0]
    t = re.sub(r"^(a|an|the|to)\s+", "", t.strip(), flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


# --------------------------------------------------------------- images ---

WIKI = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"


class ImagesBlocked(Exception):
    """Wikimedia keeps rate-limiting us; stop rather than skip images silently."""


def _get(url, params):
    for attempt in range(4):
        time.sleep(1.0)
        try:
            r = requests.get(url, params={**params, "format": "json"}, headers=UA, timeout=20)
        except Exception as e:
            raise ImagesBlocked(f"network error: {e}") from e
        if r.status_code in (429, 503):
            wait = min(int(r.headers.get("retry-after", "10") or 10), 60)
            time.sleep(wait * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise ImagesBlocked(f"Wikimedia HTTP {r.status_code} after retries")


def _wiki_image(params, term=""):
    """First non-disambiguation page with a raster thumbnail. With `term`,
    only pages titled "Term" or starting with it ("Table (furniture)") count,
    so a search for "table" can't land on "Periodic table"."""
    pages = _get(WIKI, {"action": "query", "redirects": 1, "prop": "pageimages|pageprops",
                        "piprop": "thumbnail", "pithumbsize": 400, **params})
    pages = sorted(pages.get("query", {}).get("pages", {}).values(),
                   key=lambda p: p.get("index", 0))
    t = term.lower()
    for p in pages:
        title = p.get("title", "").lower()
        if t and not (title == t or title.startswith(t + " (")):
            continue
        if "disambiguation" in p.get("pageprops", {}):
            continue
        src = p.get("thumbnail", {}).get("source")
        if src and not src.lower().split("?")[0].endswith(".svg.png"):
            return src
    return None


def sense_hints(term):
    """WordNet parent categories of the term's physical senses, e.g.
    table -> ['furniture', ...], orange -> ['citrus', ...]."""
    wn = _wordnet()
    hints = []
    for s in wn.synsets(term.strip().replace(" ", "_"), pos=wn.NOUN)[:3]:
        if _is_physical(s):
            for h in s.hypernyms()[:1]:
                name = h.lemma_names()[0].replace("_", " ")
                if name not in hints:
                    hints.append(name)
    return hints


def find_image(term):
    """URL of a representative image for an English term, or None.
    Raises ImagesBlocked if Wikimedia keeps rate-limiting."""
    cap = term[:1].upper() + term[1:]
    try:
        hints = sense_hints(term)
        url = _wiki_image({"titles": cap})
        for h in hints[:2]:
            url = url or _wiki_image({"titles": f"{cap} ({h})"})
        if not url:
            q = f"{term} {hints[0]}" if hints else term
            url = _wiki_image({"generator": "search", "gsrsearch": q, "gsrlimit": 8}, term)
        return url or _commons_image(f"{term} {hints[0]}" if hints else term)
    except ImagesBlocked:
        raise
    except Exception:
        return None


NATIVE_ARTICLE = re.compile(
    r"^(?:(?:el|la|los|las|un|una|le|les|une|des|o|a|os|as|um|uma)\s+|l['’])", re.I)


def native_image(word, lang):
    """Picture from the target-language Wikipedia article for the word itself
    (es "Pantorrilla" can only be the leg, unlike the English "calf").
    Returns (url, english_title) or None. english_title is the article's
    English counterpart ("Calf (leg)"), so the caller can check that it is the
    same sense as the picture it would replace."""
    title = NATIVE_ARTICLE.sub("", word.strip()).strip()
    if not title:
        return None
    try:
        pages = _get(f"https://{lang}.wikipedia.org/w/api.php", {
            "action": "query", "redirects": 1, "titles": title[:1].upper() + title[1:],
            "prop": "pageimages|pageprops|langlinks", "piprop": "thumbnail",
            "pithumbsize": 400, "lllang": "en"})
    except ImagesBlocked:
        raise
    except Exception:
        return None  # odd response: fall back to the English-term search
    for p in pages.get("query", {}).get("pages", {}).values():
        if "missing" in p or "disambiguation" in p.get("pageprops", {}):
            continue
        src = p.get("thumbnail", {}).get("source")
        en = (p.get("langlinks") or [{}])[0].get("*")
        if src and en and not src.lower().split("?")[0].endswith(".svg.png"):
            return src, en
    return None


def same_sense(term, english_title):
    """'calf' matches 'Calf (leg)'; 'crowd' does not match 'Ochlocracy'."""
    t, e = term.lower().strip(), english_title.lower().strip()
    return e == t or e.startswith(t + " (")


def _commons_image(term):
    d = _get(COMMONS, {"action": "query", "generator": "search",
                       "gsrsearch": f"{term} filetype:bitmap", "gsrnamespace": 6,
                       "gsrlimit": 1, "prop": "imageinfo", "iiprop": "url",
                       "iiurlwidth": 400})
    for p in d.get("query", {}).get("pages", {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        return info.get("thumburl") or info.get("url")
    return None


def download(url, dst):
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return True
    try:
        r = requests.get(url, headers=UA, timeout=30)
        if not r.ok or not r.content:
            return False
        with open(dst, "wb") as fh:
            fh.write(r.content)
        return True
    except Exception:
        return False
