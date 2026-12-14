---
name: anki-cloze
description: Work in progress, not usable yet. Placeholder for a future skill that creates Anki Cloze (fill-in-the-blank) cards. Do not use it for any request until this file has real instructions.
argument-hint: <input-file> [es|fr|pt]
---

# Anki Cloze (placeholder)

This skill is not built yet. If it gets invoked, tell the user it's still a
placeholder and stop.

## Goal

Create Anki **Cloze** notes (`{{c1::…}}` deletions) for language study, in the
same family as `anki-phrases` (and `anki-cards` on its branch).

## Open questions

- **Input:** a list of target words or phrases to build sentences around, or
  sentences the user already has with the gap marked?
- **Who writes the sentences:** Claude, Tatoeba, dictionary examples, or a mix?
- **What gets blanked:** the whole word or phrase, only the conjugated or
  inflected part, or several deletions per note (c1, c2…)?
- **Hint:** an English gloss, the infinitive or base form (`{{c1::fue::ir}}`),
  or none?
- **Note type and decks:** Anki's built-in `Cloze` type or a custom one with an
  extra field (audio, explanation)? The same decks as `anki-cards`
  (`Español` / `Français` / `Português`) or separate ones?
- **Audio:** the full sentence with Forvo, falling back to Piper or `say`, as in
  `anki-cards`?
- **Output:** create notes directly through AnkiConnect like `anki-cards`, or
  write a CSV like `anki-phrases`?
