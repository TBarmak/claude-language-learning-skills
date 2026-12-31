#!/usr/bin/env python3
"""Step 3: merge scraped data + Claude's ai_results.json, fetch audio and
pictures, render Front/Back/Examples, write cards.json and preview.html.

Usage: build.py <input-file> [--rebuild <line> ...]

ai_results.json (written by Claude, next to ai_tasks.json):
  {"phrases":   {"<line>": {"explanation": "...", "examples": ["...", ...]}},
   "compare":   {"<line>": {"explanation": "...", "examples": ["...", ...]}},
   "sentences": {"<word>": ["...", ...]},
   "images":    {"<word>|<term>": true | false | "search term" | "https://image.url"}}
  An "images" entry overrides WordNet for that picture: false drops it, a
  string replaces it. After editing, rerun with --rebuild "<word>".

Exit codes: 0 ok, 1 ai_results missing/incomplete or with English in an example, 3 Forvo or Wikimedia blocking.
"""
import argparse
import hashlib
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from audio import ForvoUnavailable, get_audio
from common import EXIT_BLOCKED, ac, has_english, in_target_language, lang_cfg, load_json, save_json, slug, work_dir
from enrich import ImagesBlocked, download, find_image, native_image, same_sense

MAX_SENSES = 8
MAX_MONO = 4
MAX_EXPRESSIONS = 5
MAX_EXAMPLES = 6
MAX_SENTENCE_WORDS = 22
e = html.escape


def render_word(ln, it, audio_tag, images):
    parts = []
    senses = [s for s in it["senses"] if s["src"] == "wordreference"] or \
             [s for s in it["senses"] if s["src"] == "spanishdict"] or it["senses"]
    blocks = []
    for s in senses[:MAX_SENSES]:
        head = f"<b>{e(s['word'])}</b> <i>{e(s['pos'])}</i>"
        if s["definition"]:
            head += f" {e(s['definition'])}"
        blocks.append(head + "<br>" + e(", ".join(s["translations"])))
    if blocks:
        parts.append("<br><br>".join(blocks))
    linguee = [s for s in it["senses"] if s["src"] == "linguee"]
    if linguee and senses is not linguee and senses[0]["src"] != "linguee":
        parts.append("<i>Linguee:</i> " + "; ".join(
            e(", ".join(s["translations"][:4])) for s in linguee[:2]))
    if images:
        parts.append("".join(
            f'<div style="display:inline-block;text-align:center;margin:4px">'
            f'<img src="{e(f)}" style="max-height:160px"><br><small>{e(term)}</small></div>'
            for f, term in images))
    if audio_tag:
        parts.append(audio_tag)
    if it["mono"]:
        parts.append("<br>".join(f"{i}. {d}" for i, d in enumerate(it["mono"][:MAX_MONO], 1)))
    if it["expressions"]:
        parts.append("<br>".join(f"<b>{e(x['expression'])}</b> — {e(x['meaning'])}"
                                 for x in it["expressions"][:MAX_EXPRESSIONS]))
    if it["links"]:
        parts.append(" · ".join(f'<a href="{e(l["url"])}">{e(l["label"])}</a>' for l in it["links"]))
    return "<br><br>".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--rebuild", action="append", default=[],
                    help="re-render this line (repeatable), e.g. after changing ai_results.json")
    args = ap.parse_args()

    wd = work_dir(args.input)
    meta = load_json(os.path.join(wd, "meta.json"))
    items = load_json(os.path.join(wd, "items.json"))
    tasks = load_json(os.path.join(wd, "ai_tasks.json"))
    if not (meta and items and tasks):
        sys.exit("run prepare.py first")
    code, cfg = lang_cfg(meta["lang"])
    ai = load_json(os.path.join(wd, "ai_results.json"), {})

    missing = [p for p in tasks["phrases"] if p not in ai.get("phrases", {})]
    missing += [t["line"] for t in tasks.get("compare", []) if t["line"] not in ai.get("compare", {})]
    missing += [s["word"] for s in tasks["sentences"] if s["word"] not in ai.get("sentences", {})]
    missing += [f"{t['word']}|{t['term']}" for t in tasks["images"]
                if f"{t['word']}|{t['term']}" not in ai.get("images", {})]
    if missing:
        print(f"ai_results.json is missing {len(missing)} entries: {missing[:10]}")
        sys.exit(1)

    # Examples must be in the target language only, including Claude's own.
    foreign = [(k, s) for kind in ("phrases", "compare") for k, v in ai.get(kind, {}).items()
               for s in v["examples"] if s and has_english(s)]
    foreign += [(k, s) for k, v in ai.get("sentences", {}).items()
                for s in v if s and has_english(s)]
    if foreign:
        print(f"ai_results.json has {len(foreign)} example(s) that contain English; rewrite them in {cfg['name']}:")
        for k, s in foreign:
            print(f"  · {k}: {s}")
        sys.exit(1)

    media_dir = os.path.join(wd, "media")
    os.makedirs(media_dir, exist_ok=True)
    cards_path = os.path.join(wd, "cards.json")
    done = {c["line"]: c for c in load_json(cards_path, []) if c["line"] not in args.rebuild}
    stats = {"forvo": 0, "piper": 0, "say": 0, "cached": 0, "in_anki": 0, "images": 0}

    lines = [ln for ln in meta["order"] if items[ln]["kind"] != "skip"]
    for i, ln in enumerate(lines, 1):
        it = items[ln]
        if ln in done:
            continue
        media = []

        def audio_for(text):
            """[sound:...] tag for text, reusing a clip already in Anki's media."""
            # "pron_" marks clips fetched with the strict accent filter. Older
            # "pronunciation_" clips may be in the wrong language: never reuse them.
            fname = f"pron_{cfg['forvo_tag']}_{slug(text, 80)}.mp3"
            if ac("getMediaFilesNames", pattern=fname):
                src = "in_anki"
            else:
                try:
                    src = get_audio(text, cfg, os.path.join(media_dir, fname))
                except ForvoUnavailable as ex:
                    save_json(cards_path, list(done.values()))
                    print(f"[{i}/{len(lines)}] {ln}  ⛔ Forvo blocked ({ex}). Progress saved; "
                          f"rerun later to resume (no TTS used).")
                    sys.exit(EXIT_BLOCKED)
                if src:
                    media.append(fname)
            if src:
                stats[src] += 1
            return src, (f"[sound:{fname}]" if src else "")

        # --- audio: one clip per term for a comparison, else one for the line ---
        if it["kind"] == "compare":
            clips = [(t, *audio_for(t)) for t in it["terms"]]
            src = "+".join(sorted({c[1] for c in clips if c[1]})) or None
        else:
            src, audio_tag = audio_for(ln)

        if it["kind"] in ("phrase", "compare"):
            p = ai["phrases" if it["kind"] == "phrase" else "compare"][ln]
            back = e(p["explanation"]).replace("\n", "<br>")
            if it["kind"] == "compare":
                back += "<br><br>" + "<br>".join(f"<b>{e(t)}</b> {tag}" for t, _, tag in clips if tag)
            elif audio_tag:
                back += "<br><br>" + audio_tag
            examples = [x for x in p["examples"] if x][:MAX_EXAMPLES if it["kind"] == "compare" else 5]
            img_note = ""
        else:
            # --- pictures ---
            images = []
            native = False  # looked up lazily: (url, english_title) | None
            for c in it.get("images", []):
                override = ai.get("images", {}).get(f"{ln}|{c['term']}")
                want = override if override is not None else c["verdict"] == "yes"
                if not want:
                    continue
                try:
                    if isinstance(override, str) and override.startswith("http"):
                        url = override                     # user-supplied image URL
                    elif isinstance(override, str):
                        url = find_image(override)         # user-supplied search term
                    else:
                        # Prefer the target-language article for the word itself,
                        # but only if it is this sense (its English link matches).
                        if native is False:
                            native = native_image(ln, code)
                        if native and same_sense(c["term"], native[1]):
                            url, native = native[0], None  # use it once
                        else:
                            url = find_image(c["term"])
                except ImagesBlocked as ex:
                    save_json(cards_path, list(done.values()))
                    print(f"[{i}/{len(lines)}] {ln}  ⛔ Wikimedia blocked ({ex}). Progress saved; rerun later.")
                    sys.exit(EXIT_BLOCKED)
                if not url:
                    print(f"    ! no picture found for {c['term']!r}")
                    continue
                ext = os.path.splitext(url.split("?")[0])[1].lower()
                ext = ext if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp") else ".jpg"
                # URL hash in the name: a different source never reuses a stale file
                tag = hashlib.sha1(url.encode()).hexdigest()[:8]
                ifn = f"img_{code}_{slug(ln, 40)}_{slug(c['term'], 30)}_{tag}{ext}"
                if download(url, os.path.join(media_dir, ifn)):
                    images.append((ifn, c["term"]))
                    media.append(ifn)
                else:
                    print(f"    ! picture download failed for {c['term']!r}: {url}")
            stats["images"] += len(images)
            back = render_word(ln, it, audio_tag, images)
            examples = [x for x in it["sentences"] if len(x.split()) <= MAX_SENTENCE_WORDS
                        and in_target_language(x, code, ln)][:MAX_EXAMPLES]
            have = len(examples)
            for s in ai.get("sentences", {}).get(ln, []):
                if len(examples) < max(have, 0) + 5 and s not in examples:
                    examples.append(s)
            img_note = f" · {len(images)} img" if images else ""

        action = it.get("action", "add")
        card = {"line": ln, "kind": it["kind"], "action": action,
                "nid": (meta["dupes"].get(ln) or [{}])[0].get("nid") if action == "update" else None,
                "fields": {"Front": e(ln), "Back": back,
                           "Examples": "<br>".join(e(x) for x in examples)},
                "media": media, "audio": src}
        done[ln] = card
        save_json(cards_path, [done[l] for l in lines if l in done])
        print(f"[{i}/{len(lines)}] {ln}  ✓ {it['kind']} · audio {src or 'none'}"
              f" · {len(examples)} ex{img_note}" + (f" · {action}" if action != "add" else ""), flush=True)

    cards = [done[l] for l in lines if l in done]
    save_json(cards_path, cards)
    write_preview(wd, cards, cfg)
    print(f"\n── built {len(cards)} cards ── audio: forvo {stats['forvo']} · piper {stats['piper']} · "
          f"say {stats['say']} · reused {stats['in_anki'] + stats['cached']} · images {stats['images']}")
    print(f"→ preview: {os.path.abspath(os.path.join(wd, 'preview.html'))}")


def write_preview(wd, cards, cfg):
    def media(h):
        h = re.sub(r"\[sound:([^\]]+)\]", r'<audio controls src="media/\1"></audio>', h)
        return re.sub(r'<img src="([^"]+)"', r'<img src="media/\1"', h)
    rows = "".join(
        f"<tr><td><b>{c['fields']['Front']}</b><br><small>{c['kind']} · {c['action']}"
        f" · audio: {c['audio'] or 'none'}</small></td>"
        f"<td>{media(c['fields']['Back'])}</td><td>{c['fields']['Examples']}</td></tr>"
        for c in cards)
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Preview · {cfg['deck']}</title>
<style>body{{font:14px -apple-system,sans-serif;margin:20px}}table{{border-collapse:collapse;width:100%}}
td{{border:1px solid #ccc;padding:8px;vertical-align:top}}td:first-child{{width:14%}}td:nth-child(2){{width:52%}}
th{{background:#f4f4f4;padding:8px;text-align:left}}</style></head><body>
<h2>{len(cards)} cards → {cfg['deck']}</h2><table><tr><th>Front</th><th>Back</th><th>Examples</th></tr>{rows}</table></body></html>"""
    with open(os.path.join(wd, "preview.html"), "w", encoding="utf-8") as fh:
        fh.write(page)


if __name__ == "__main__":
    main()
