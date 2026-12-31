#!/usr/bin/env python3
"""Re-transcribe every cut clip and compare with what the spec says it should contain.

Usage: verify.py <spec.json> [--lang pt]
For each note/clip prints: OK|CHECK  key  ->  what Whisper hears.
CHECK means the heard text doesn't contain the expected words (clipped start/end, or neighbour bleed).
Expected text = the note's "expect" field if present, else its key.
Whisper struggles on clips < ~1 s (single words); treat CHECK there as "listen yourself", not as failure.
"""
import json, os, re, sys, unicodedata

def norm(s):
    s = unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", s).split()

def main():
    spec_path = sys.argv[1]; lang = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else None
    wd = os.path.dirname(os.path.abspath(spec_path)); spec = json.load(open(spec_path))
    meta = json.load(open(os.path.join(wd, "meta.json")))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from build import slug
    import mlx_whisper
    rid = slug(meta["id"])
    for n in spec["notes"]:
        for field in n.get("clips", {}):
            p = os.path.join(wd, "media", f"ig_{rid}_{slug(n['key'])}_{slug(field)}.mp3")
            heard = mlx_whisper.transcribe(p, path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
                                           language=lang)["text"].strip()
            exp, got = norm(n.get("expect", n["key"])), norm(heard)
            ok = " ".join(exp) in " ".join(got)
            extra = len(got) - len(exp)
            flag = "OK   " if ok and extra <= 1 else "CHECK"
            print(f"{flag} {n['key']} [{field}] -> {heard!r}")

if __name__ == "__main__":
    main()
