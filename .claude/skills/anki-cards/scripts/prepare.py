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

Exit codes: 0 ok, 2 duplicates need decisions, 3 some lines could not get
enough content because sources are blocking us, 4 a source failed its health check.

A blocked source (403/429/503/network) is dropped for the rest of the run and
the remaining sources carry on. A line only fails if what's left isn't enough
for a card: a word needs at least one translated sense, and a line can only be
called a phrase if at least one headword source actually answered. Failed lines
aren't cached, so a rerun retries just those.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (EXIT_BLOCKED, EXIT_DUPES, EXIT_UNHEALTHY, ac, in_target_language,
                    lang_cfg, load_json,
                    norm_headword, save_json, strip_html, word_stem, work_dir)
from enrich import concreteness, image_term, is_noun_pos, tatoeba
from sources import LABELS, SourceBlocked, health_check, scrape

MIN_SENTENCES = 2      # fewer than this after dictionaries + Tatoeba -> Claude writes more
TARGET_SENTENCES = 3   # how many Claude should bring it up to
MAX_IMAGES = 3
HEADWORD_SOURCES = ("wordreference", "spanishdict", "michaelis", "linguee")


NOTE_SEP = "::"
COMPARE_SEP = re.compile(r"\s+vs\.?\s+", re.I)   # "reír vs reírse" -> comparison card


def compare_terms(line):
    """['reír', 'reírse'] for 'reír vs reírse', else None."""
    terms = [t.strip() for t in COMPARE_SEP.split(line)]
    return terms if len(terms) >= 2 and all(terms) else None


def read_lines(path):
    """Return (lines, notes). `front :: note` puts only `front` on the card;
    the note is a private hint about the meaning, passed to Claude."""
    seen, out, notes = set(), [], {}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            ln = raw.strip()
            if not ln or ln.startswith("#"):
                continue
            note = ""
            if NOTE_SEP in ln:
                ln, note = (part.strip() for part in ln.split(NOTE_SEP, 1))
                if not ln:
                    continue
            if note:
                notes.setdefault(ln, note)
            if ln not in seen:
                seen.add(ln)
                out.append(ln)
    return out, notes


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


def build_word(line, scraped, code):
    """Collapse raw scraper output into the fields the card needs."""
    senses, mono, sentences, expressions, links = [], [], [], [], []
    stem = word_stem(line)

    def add_sentences(lst):
        for s in lst or []:
            s = clean_sentence(s)
            if s and s not in sentences and in_target_language(s, code, line):
                sentences.append(s)

    for src, data in scraped.items():
        if data.get("found") and data.get("url"):
            links.append({"label": LABELS[src], "url": data["url"]})
        for e in data.get("entries", []):
            add_sentences(e.get("targetExampleSentences"))
            # WordReference swaps the two columns on entries taken from its
            # English-to-X dictionary: the X sentence is then the "native" one.
            # Keep it only if it really uses the word.
            add_sentences(s for s in e.get("nativeExampleSentences") or [] if stem in s.lower())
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


def _labels(sources):
    return ", ".join(LABELS[s] for s in sources)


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
    lines, notes = read_lines(args.input)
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
    blocked = {}  # source -> reason; skipped for the rest of this run
    if not args.skip_health:
        bad = {s: r for s, r in health_check(cfg["sources"], cfg["health"], cfg["name"]).items() if r}
        for src in [s for s, r in bad.items() if r.startswith("blocked")]:
            blocked[src] = bad.pop(src)
            print(f"⚠ {LABELS[src]} {blocked[src]}; continuing without it")
        if bad:
            for s, r in bad.items():
                print(f"✗ {LABELS[s]}: {r}")
            print("Source(s) unhealthy — stopping. Fix the scraper or wait if blocked.")
            sys.exit(EXIT_UNHEALTHY)
        ok = [LABELS[s] for s in cfg["sources"] if s not in blocked]
        print("✓ sources healthy: " + (", ".join(ok) or "none"))

    # --- scrape / classify -------------------------------------------------
    items_path = os.path.join(wd, "items.json")
    items = load_json(items_path, {})
    meta = {"lang": code, "order": lines, "decisions": decisions, "dupes": dupes, "notes": notes}
    thin = {}  # line -> why it couldn't get enough content this run
    for i, ln in enumerate(lines, 1):
        action = decisions.get(ln, "add")
        if action == "skip":
            items[ln] = {"kind": "skip"}
            continue
        if ln in items and items[ln].get("kind") in ("word", "phrase", "compare"):
            items[ln]["action"] = action
            continue  # cached from an earlier run
        terms = compare_terms(ln)
        if terms:  # no dictionary lookup: Claude explains the difference
            items[ln] = {"kind": "compare", "action": action, "terms": terms}
            print(f"[{i}/{len(lines)}] {ln}  → compare ({' / '.join(terms)})"
                  + (f" · {action}" if action != "add" else ""), flush=True)
            save_json(items_path, items)
            continue
        scraped, missing = {}, []
        for src in cfg["sources"]:
            if src in blocked:
                missing.append(src)
                continue
            try:
                scraped[src] = scrape(src, ln, cfg["name"])
            except SourceBlocked as e:
                blocked[src] = str(e)
                missing.append(src)
                print(f"  ⚠ {LABELS[src]} blocked ({e}); continuing without it", flush=True)
        answered_hw = [s for s in HEADWORD_SOURCES if s in scraped]

        if norm_headword(ln) in headwords(scraped):
            word = build_word(ln, scraped, code)
            if missing and not word["senses"]:
                thin[ln] = "dictionary match but no translations without " + _labels(missing)
                print(f"[{i}/{len(lines)}] {ln}  ⏸ too thin ({thin[ln]})", flush=True)
                continue
            if len(word["sentences"]) < MIN_SENTENCES:
                for s in tatoeba(ln, cfg["tatoeba"]):
                    if s not in word["sentences"] and in_target_language(s, code, ln):
                        word["sentences"].append(s)
                        word.setdefault("tatoeba", []).append(s)
            word["images"] = image_candidates(word)
            items[ln] = {"kind": "word", "action": action, "missing": missing, **word}
            note = f"word · {len(word['senses'])} senses · {len(word['sentences'])} sentences"
            if word["images"]:
                note += " · img: " + ", ".join(f"{c['term']}({c['verdict']})" for c in word["images"])
        elif not answered_hw:
            thin[ln] = "can't tell word from phrase: no dictionary answered (" + _labels(missing) + " blocked)"
            print(f"[{i}/{len(lines)}] {ln}  ⏸ {thin[ln]}", flush=True)
            continue
        else:
            items[ln] = {"kind": "phrase", "action": action, "missing": missing}
            note = "phrase (no dictionary entry)"
        if missing:
            note += f" · without {_labels(missing)}"
        if action != "add":
            note += f" · {action}"
        print(f"[{i}/{len(lines)}] {ln}  → {note}", flush=True)
        save_json(items_path, items)

    save_json(items_path, items)
    save_json(os.path.join(wd, "meta.json"), meta)

    if thin:
        print(f"\n⛔ {len(thin)} line(s) need a blocked source to make a decent card:")
        for ln, why in thin.items():
            print(f"  · {ln}  ({why})")
        print("Blocked: " + "; ".join(f"{LABELS[s]}: {r}" for s, r in blocked.items()))
        print("Everything else is saved. Rerun later; only these lines will be retried.")
        sys.exit(EXIT_BLOCKED)
    if blocked:
        print("\nnote: finished without " + _labels(blocked) + " (blocked); all lines still had enough content")

    # --- tasks for Claude --------------------------------------------------
    tasks = {"language": cfg["name"], "phrases": [], "compare": [], "sentences": [], "images": [],
             "notes": {}}
    for ln in lines:
        it = items[ln]
        if it["kind"] == "phrase":
            tasks["phrases"].append(ln)
        elif it["kind"] == "compare":
            tasks["compare"].append({"line": ln, "terms": it["terms"]})
        elif it["kind"] == "word":
            if len(it["sentences"]) < MIN_SENTENCES:
                gloss = "; ".join(t for s in it["senses"][:3] for t in s["translations"][:1])
                tasks["sentences"].append({"word": ln, "gloss": gloss,
                                           "need": TARGET_SENTENCES - len(it["sentences"])})
            for c in it.get("images", []):
                if c["verdict"] == "unsure":
                    tasks["images"].append({"word": ln, "term": c["term"]})
    in_tasks = (set(tasks["phrases"]) | {t["line"] for t in tasks["compare"]}
                | {t["word"] for t in tasks["sentences"] + tasks["images"]})
    tasks["notes"] = {ln: n for ln, n in notes.items() if ln in in_tasks}
    save_json(os.path.join(wd, "ai_tasks.json"), tasks)

    n = {k: sum(1 for ln in lines if items[ln]["kind"] == k)
         for k in ("word", "phrase", "compare", "skip")}
    print(f"\n── prepared ── words {n['word']} · phrases {n['phrase']} · comparisons {n['compare']}"
          f" · skipped {n['skip']}")
    print(f"AI tasks: {len(tasks['phrases'])} phrase explanations · "
          f"{len(tasks['compare'])} comparisons · "
          f"{len(tasks['sentences'])} words need sentences · {len(tasks['images'])} picture calls")
    print(f"→ {os.path.join(wd, 'ai_tasks.json')}")


if __name__ == "__main__":
    main()
