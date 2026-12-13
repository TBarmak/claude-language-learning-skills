#!/usr/bin/env python3
"""Step 1: read the input file, check duplicates, scrape dictionaries,
classify word vs phrase, add Tatoeba sentences, decide pictures, and write
the (small) list of tasks that need Claude.

Usage:
  prepare.py <input-file> --lang es|fr|pt [--decisions dupes_decisions.json]

Outputs in output/anki-cards/<input-stem>/:
  items.json     scraped data per line (cache; reruns resume)
  dupes.json     lines already in the deck (exit 2 until decisions are given)
  ai_tasks.json  what Claude must write into ai_results.json

Exit codes: 0 ok, 2 duplicates need decisions, 3 a source is blocking us,
4 a source failed its health check.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (EXIT_BLOCKED, EXIT_DUPES, EXIT_UNHEALTHY, ac, lang_cfg, load_json,
                    norm_headword, save_json, strip_html, work_dir)
from enrich import concreteness, image_term, is_noun_pos, tatoeba
from sources import LABELS, SourceBlocked, health_check, scrape

MIN_SENTENCES = 2      # fewer than this after dictionaries + Tatoeba -> Claude writes more
TARGET_SENTENCES = 3   # how many Claude should bring it up to
MAX_IMAGES = 3
HEADWORD_SOURCES = ("wordreference", "spanishdict", "michaelis", "linguee")


def read_lines(path):
    seen, out = set(), []
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if ln and not ln.startswith("#") and ln not in seen:
                seen.add(ln)
                out.append(ln)
    return out


def front_key(s):
    return " ".join(strip_html(s).lower().split())


def find_duplicates(lines, cfg):
    nids = ac("findNotes", query=f'"deck:{cfg["deck"]}"')
    index = {}
    for i in range(0, len(nids), 500):
        for n in ac("notesInfo", notes=nids[i:i + 500]):
            front = n["fields"].get("Front", {}).get("value", "")
            back = n["fields"].get("Back", {}).get("value", "")
            index.setdefault(front_key(front), []).append(
                {"nid": n["noteId"], "back_preview": strip_html(back)[:120]})
    return {ln: index[front_key(ln)] for ln in lines if front_key(ln) in index}


def clean_sentence(s):
    s = strip_html(s)
    for junk in ("ⓘEsta oración no es una traducción de la original.",
                 "ⓘEsta frase não é uma tradução da original.",
                 "ⓘCette phrase n'est pas une traduction de l'originale."):
        s = s.replace(junk, "")
    return s.strip()


def headwords(scraped):
    hw = set()
    for src in HEADWORD_SOURCES:
        for e in scraped.get(src, {}).get("entries", []):
            if e.get("word"):
                hw.add(norm_headword(e["word"]))
    return hw


def build_word(line, scraped, cfg):
    """Collapse raw scraper output into the fields the card needs."""
    senses, mono, sentences, expressions, links = [], [], [], [], []

    def add_sentences(lst):
        for s in lst or []:
            s = clean_sentence(s)
            if s and s not in sentences:
                sentences.append(s)

    for src, data in scraped.items():
        if data.get("found") and data.get("url"):
            links.append({"label": LABELS[src], "url": data["url"]})
        for e in data.get("entries", []):
            add_sentences(e.get("targetExampleSentences"))
            if src in ("wordreference", "spanishdict", "linguee") and e.get("translations"):
                senses.append({"src": src, "word": e.get("word", line), "pos": e.get("pos", ""),
                               "definition": strip_html(e.get("definition", "")),
                               "translations": [t for t in e["translations"]
                                                if t and t != "Translation Unavailable"]})
            elif src in ("larousse", "michaelis", "semanticar") and e.get("definition"):
                mono.append(e["definition"].strip())
            if e.get("expression") and e.get("expressionMeaning"):
                expressions.append({"expression": strip_html(e["expression"]),
                                    "meaning": strip_html(e["expressionMeaning"])})
    return {"senses": senses, "mono": mono, "sentences": sentences,
            "expressions": expressions, "links": links}


def image_candidates(word):
    """Distinct English terms for noun senses, with WordNet's verdict."""
    primary = [s for s in word["senses"] if s["src"] == "wordreference"] or word["senses"]
    out, seen = [], set()
    for s in primary:
        if not is_noun_pos(s["pos"]) or not s["translations"]:
            continue
        term = image_term(s["translations"][0])
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        out.append({"term": term, "verdict": concreteness(term)})
        if len(out) >= MAX_IMAGES:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--lang", required=True)
    ap.add_argument("--decisions", help="JSON {line: skip|update|add} for duplicates")
    ap.add_argument("--skip-health", action="store_true")
    args = ap.parse_args()

    code, cfg = lang_cfg(args.lang)
    wd = work_dir(args.input)
    lines = read_lines(args.input)
    if not lines:
        sys.exit(f"no expressions in {args.input}")
    print(f"{len(lines)} lines · {cfg['name']} · deck {cfg['deck']} · work dir {wd}")

    # --- Anki checks -------------------------------------------------------
    if cfg["deck"] not in ac("deckNames"):
        sys.exit(f"deck {cfg['deck']!r} not found in Anki")
    fields = ac("modelFieldNames", modelName=cfg["model"])
    if fields[:3] != ["Front", "Back", "Examples"]:
        sys.exit(f"note type {cfg['model']!r} has fields {fields}, expected Front/Back/Examples")

    # --- duplicates --------------------------------------------------------
    dupes = find_duplicates(lines, cfg)
    decisions = load_json(args.decisions, {}) if args.decisions else {}
    undecided = {ln: d for ln, d in dupes.items() if ln not in decisions}
    if undecided:
        path = os.path.join(wd, "dupes.json")
        save_json(path, undecided)
        print(f"\n{len(undecided)} line(s) already in {cfg['deck']}:")
        for ln, d in undecided.items():
            print(f"  · {ln}  →  {d[0]['back_preview'][:70]!r}" + (f" (+{len(d)-1} more)" if len(d) > 1 else ""))
        print(f"\nDetails: {path}. Ask the user skip/update/add per line, write "
              f"{{line: action}} to a JSON file and rerun with --decisions <file>.")
        sys.exit(EXIT_DUPES)

    # --- health check ------------------------------------------------------
    if not args.skip_health:
        bad = {s: r for s, r in health_check(cfg["sources"], cfg["health"], cfg["name"]).items() if r}
        if bad:
            for s, r in bad.items():
                print(f"✗ {LABELS[s]}: {r}")
            print("Source(s) unhealthy — stopping. Fix the scraper or wait if blocked.")
            sys.exit(EXIT_UNHEALTHY)
        print("✓ sources healthy: " + ", ".join(LABELS[s] for s in cfg["sources"]))

    # --- scrape / classify -------------------------------------------------
    items_path = os.path.join(wd, "items.json")
    items = load_json(items_path, {})
    meta = {"lang": code, "order": lines, "decisions": decisions, "dupes": dupes}
    for i, ln in enumerate(lines, 1):
        action = decisions.get(ln, "add")
        if action == "skip":
            items[ln] = {"kind": "skip"}
            continue
        if ln in items and items[ln].get("kind") in ("word", "phrase"):
            items[ln]["action"] = action
            continue  # cached from an earlier run
        try:
            scraped = {s: scrape(s, ln, cfg["name"]) for s in cfg["sources"]}
        except SourceBlocked as e:
            save_json(items_path, items)
            save_json(os.path.join(wd, "meta.json"), meta)
            print(f"[{i}/{len(lines)}] {ln}  ⛔ source blocked ({e}). Progress saved; rerun later to resume.")
            sys.exit(EXIT_BLOCKED)

        if norm_headword(ln) in headwords(scraped):
            word = build_word(ln, scraped, cfg)
            if len(word["sentences"]) < MIN_SENTENCES:
                for s in tatoeba(ln, cfg["tatoeba"]):
                    if s not in word["sentences"]:
                        word["sentences"].append(s)
                        word.setdefault("tatoeba", []).append(s)
            word["images"] = image_candidates(word)
            items[ln] = {"kind": "word", "action": action, **word}
            note = f"word · {len(word['senses'])} senses · {len(word['sentences'])} sentences"
            if word["images"]:
                note += " · img: " + ", ".join(f"{c['term']}({c['verdict']})" for c in word["images"])
        else:
            items[ln] = {"kind": "phrase", "action": action}
            note = "phrase (no dictionary entry)"
        if action != "add":
            note += f" · {action}"
        print(f"[{i}/{len(lines)}] {ln}  → {note}", flush=True)
        save_json(items_path, items)

    save_json(items_path, items)
    save_json(os.path.join(wd, "meta.json"), meta)

    # --- tasks for Claude --------------------------------------------------
    tasks = {"language": cfg["name"], "phrases": [], "sentences": [], "images": []}
    for ln in lines:
        it = items[ln]
        if it["kind"] == "phrase":
            tasks["phrases"].append(ln)
        elif it["kind"] == "word":
            if len(it["sentences"]) < MIN_SENTENCES:
                gloss = "; ".join(t for s in it["senses"][:3] for t in s["translations"][:1])
                tasks["sentences"].append({"word": ln, "gloss": gloss,
                                           "need": TARGET_SENTENCES - len(it["sentences"])})
            for c in it.get("images", []):
                if c["verdict"] == "unsure":
                    tasks["images"].append({"word": ln, "term": c["term"]})
    save_json(os.path.join(wd, "ai_tasks.json"), tasks)

    n = {k: sum(1 for ln in lines if items[ln]["kind"] == k) for k in ("word", "phrase", "skip")}
    print(f"\n── prepared ── words {n['word']} · phrases {n['phrase']} · skipped {n['skip']}")
    print(f"AI tasks: {len(tasks['phrases'])} phrase explanations · "
          f"{len(tasks['sentences'])} words need sentences · {len(tasks['images'])} picture calls")
    print(f"→ {os.path.join(wd, 'ai_tasks.json')}")


if __name__ == "__main__":
    main()
