"""Pronunciation audio: Forvo (human) -> Piper (neural TTS) -> macOS say.

Forvo blocking raises ForvoUnavailable so callers stop instead of silently
swapping human recordings for TTS. Only recordings from the language's own
accent sections (`forvo_regions`) count; anything else on the page is ignored.
"""
import base64
import os
import re
import subprocess
import time
import unicodedata
import urllib.parse

PIPER_PYTHON = os.environ.get(
    "PIPER_PYTHON", "/Users/taylor/Development/ai-language-tutor/venv/bin/python")
PIPER_VOICES = os.environ.get(
    "PIPER_VOICES", "/Users/taylor/Development/ai-language-tutor/voices")

FORVO_HEADERS = {"Referer": "https://www.google.com/", "Upgrade-Insecure-Requests": "1"}
FORVO_DELAY = float(os.environ.get("FORVO_DELAY", "1.2"))
FORVO_BLOCK_STATUSES = (403, 429, 503)
FORVO_MAX_WORDS = 4  # longer text is almost never on Forvo; go straight to TTS


class ForvoUnavailable(Exception):
    pass


def to_mp3(src, dst):
    r = subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-codec:a", "libmp3lame", "-qscale:a", "4", dst],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0


def forvo_queries(text):
    """Spellings to try on Forvo, best first: without punctuation, then (phrases
    only) also without accents, since "qué más pues" is filed as "que mas pues".
    Single words keep their accents, and ñ always stays: papá/papa and año/ano
    are different words. Non-Latin letters are left alone (Japanese が/か)."""
    plain = " ".join(re.sub(r"[¡!¿?.…,;:\"“”«»()]", " ", text).split())
    if not plain:
        return []
    if len(plain.split()) == 1:
        return [plain]
    bare = unicodedata.normalize("NFC", "".join(
        c for c in re.sub(r"([ñÑ]|[^\u0000-\u024f])|(.)", lambda m: m.group(1) or unicodedata.normalize("NFD", m.group(2)),
                          unicodedata.normalize("NFC", plain))
        if not unicodedata.combining(c)))
    return list(dict.fromkeys([plain, bare]))


def forvo(word, regions, dst):
    """True on success, False if Forvo has no recording in one of `regions`;
    raises ForvoUnavailable.

    A Forvo page lists every language that shares the spelling ("jaula" has
    Spanish and Portuguese sections), so other sections are never a fallback."""
    from bs4 import BeautifulSoup
    from curl_cffi import requests as cffi

    url = f"https://forvo.com/word/{'_'.join(word.split())}/"
    parts = list(urllib.parse.urlsplit(url))
    parts[2] = urllib.parse.quote(parts[2])
    url = urllib.parse.urlunsplit(parts)

    resp = None
    for attempt in range(4):
        time.sleep(FORVO_DELAY)
        try:
            resp = cffi.get(url, headers=FORVO_HEADERS, timeout=20, impersonate="chrome")
        except Exception as e:
            raise ForvoUnavailable(f"network error: {e}") from e
        if resp.status_code in FORVO_BLOCK_STATUSES:
            time.sleep(3 * (attempt + 1))
            continue
        break
    if resp is not None and resp.status_code in FORVO_BLOCK_STATUSES:
        raise ForvoUnavailable(f"HTTP {resp.status_code} after retries")
    if resp is None or not resp.ok:
        return False

    soup = BeautifulSoup(resp.content, "html.parser")
    by_region = {}
    for ul in soup.find_all("ul", class_="pronunciations-list"):
        for cls in ul.get("class", []):
            if cls.startswith("pronunciations-list-"):
                region = cls[len("pronunciations-list-"):]
                if region and ul.find("li"):
                    by_region.setdefault(region, ul)
    for region in regions:
        ul = by_region.get(region)
        if ul is None:
            continue
        try:
            onclick = ul.find_all("li")[0].find("div", {"class": "play"})["onclick"]
            path = base64.b64decode(onclick.split(",")[2].replace('"', "").encode()).decode()
            ogg = cffi.get("https://audio00.forvo.com/ogg/" + path, headers=FORVO_HEADERS,
                           timeout=20, impersonate="chrome")
        except Exception:
            continue
        if ogg.status_code in FORVO_BLOCK_STATUSES:
            raise ForvoUnavailable(f"HTTP {ogg.status_code} on audio file")
        if not ogg.ok or not ogg.content:
            continue
        tmp = dst + ".ogg"
        with open(tmp, "wb") as fh:
            fh.write(ogg.content)
        ok = to_mp3(tmp, dst)
        os.remove(tmp)
        if ok:
            return True
    return False


def piper(text, voice, dst):
    if not voice:
        return False
    onnx = os.path.join(PIPER_VOICES, voice + ".onnx")
    if not (os.path.exists(PIPER_PYTHON) and os.path.exists(onnx)):
        return False
    tmp = dst + ".wav"
    try:
        subprocess.run([PIPER_PYTHON, "-m", "piper", "-m", onnx, "-f", tmp], input=text.encode(),
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return to_mp3(tmp, dst)
    except Exception:
        return False
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def say(text, voice, dst):
    tmp = dst + ".aiff"
    try:
        subprocess.run(["say", "-v", voice, "-o", tmp, text], check=True)
        return to_mp3(tmp, dst)
    except Exception:
        return False
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def get_audio(text, cfg, dst):
    """Return the source used ('forvo'|'piper'|'say'|'cached') or None.
    Raises ForvoUnavailable on a Forvo block."""
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return "cached"
    for query in forvo_queries(text):
        if len(query.split()) <= FORVO_MAX_WORDS and forvo(query, cfg["forvo_regions"], dst):
            return "forvo"
    if piper(text, cfg["piper"], dst):
        return "piper"
    if say(text, cfg["say"], dst):
        return "say"
    return None
