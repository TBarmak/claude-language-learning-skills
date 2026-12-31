#!/usr/bin/env python3
"""Step 4: create/update the notes in Anki from cards.json (after the user
approved the preview). Idempotent: lines already pushed are skipped.

Usage: push.py <input-file> [--deck "Override Deck"]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import ac, lang_cfg, load_json, work_dir


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--deck", help="override target deck (e.g. for testing)")
    args = ap.parse_args()

    wd = work_dir(args.input)
    meta = load_json(os.path.join(wd, "meta.json"))
    cards = load_json(os.path.join(wd, "cards.json"))
    if not (meta and cards):
        sys.exit("run prepare.py and build.py first")
    _, cfg = lang_cfg(meta["lang"])
    deck = args.deck or cfg["deck"]
    if deck not in ac("deckNames"):
        sys.exit(f"deck {deck!r} not found in Anki")

    log_path = os.path.join(wd, "push_log.jsonl")
    pushed = set()
    if os.path.exists(log_path):
        with open(log_path, encoding="utf-8") as fh:
            pushed = {json.loads(l)["line"] for l in fh if l.strip()}

    media_dir = os.path.abspath(os.path.join(wd, "media"))
    counts = {"added": 0, "updated": 0, "already": 0, "failed": 0}
    with open(log_path, "a", encoding="utf-8") as log:
        for c in cards:
            ln = c["line"]
            if ln in pushed:
                counts["already"] += 1
                continue
            try:
                for f in c["media"]:
                    ac("storeMediaFile", filename=f, path=os.path.join(media_dir, f))
                if c["action"] == "update" and c.get("nid"):
                    old = ac("notesInfo", notes=[c["nid"]])[0]["fields"]
                    ac("updateNoteFields", note={"id": c["nid"], "fields": c["fields"]})
                    rec = {"line": ln, "op": "update", "nid": c["nid"],
                           "old": {k: v["value"] for k, v in old.items()}}
                    counts["updated"] += 1
                else:
                    nid = ac("addNote", note={
                        "deckName": deck, "modelName": cfg["model"], "fields": c["fields"],
                        "options": {"allowDuplicate": c["action"] == "add" and ln in meta["dupes"]},
                        "tags": ["anki-cards"]})
                    rec = {"line": ln, "op": "add", "nid": nid}
                    counts["added"] += 1
            except Exception as ex:
                counts["failed"] += 1
                print(f"✗ {ln}: {ex}")
                continue
            log.write(json.dumps(rec, ensure_ascii=False) + "\n")
            log.flush()
            print(f"✓ {rec['op']:6} {ln}")

    print(f"\n── pushed to {deck} ── added {counts['added']} · updated {counts['updated']} · "
          f"already done {counts['already']} · failed {counts['failed']}")
    print("New notes are tagged 'anki-cards'. Undo log (with old fields for updates): " + log_path)


if __name__ == "__main__":
    main()
