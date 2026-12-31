---
name: anki-cards
description: This skill should be used when the user asks to "make Anki cards", "add these words to Anki", "create flashcards from this list", or provides a file of foreign-language words and phrases to study. One-stop flow for Spanish, French and Portuguese - scrapes dictionaries (WordReference, SpanishDict, Larousse, Michaelis, Semanticar, Linguee) for words, explains phrases with AI, adds Tatoeba/AI example sentences, Forvo/TTS audio and Wikimedia pictures for concrete nouns, previews, then creates the notes directly in Anki via AnkiConnect.
argument-hint: <word-list-file> [es|fr|pt]
---

# Anki Cards

Turn a file of words and phrases (one per line, one language) into finished
notes in the user's Anki deck. **Python does almost everything.** Claude's
part is small and specific:
- answer the duplicate question
- write `ai_results.json` from `ai_tasks.json`
- show the preview

A line can carry a private note about its meaning after `::`:

```text
manda salmos :: pra dizer que a pessoa precisa de apoio porque vai fazer algo difícil
```

Only the part before `::` becomes the card front, the audio and the duplicate
key. The note never appears on the card; it reaches Claude via `ai_tasks.json`
to guide the explanation, sentences and picture choices. If the user's file has
notes written another way (in parentheses, after `=`), suggest converting them
to `::` before running, so they stay off the cards.

A line with ` vs ` (or ` vs. `, any case) between terms is a **comparison**:

```text
reír vs reírse
mieux vs meilleur
por vs para vs pra
```

A comparison skips the dictionaries. Its card explains the difference between
the terms, has one audio clip per term, and keeps the line as written on the
front. A ` / ` does not trigger it; it stays an ordinary phrase. If the user
writes a contrast some other way (for example `ansioso de / ansioso pra` meaning
"what's the difference"), suggest rewriting it with `vs` before running.

Do **not** read `items.json` or `cards.json`, and do not print scraped content:
the scripts summarize what matters, and reading those files wastes tokens.

Paths below are relative to the repo root. Run each command as its own Bash
call. Set these variables:

```bash
PY=.claude/skills/anki-cards/.venv/bin/python
S=.claude/skills/anki-cards/scripts
```

Work files go in `output/anki-cards/<input-stem>/`, where `<input-stem>` is the
input file name without its extension. Every step can be resumed: after a stop,
rerun the same command.

## Step 0: Setup (idempotent)

```bash
.claude/skills/anki-cards/scripts/setup.sh
```

Anki must be open with AnkiConnect installed.

## Step 1: Language

Read the first ~10 lines of the input file. If the user didn't give the
language, identify it. Supported: `es` (Spanish → deck `Español`), `fr`
(French → `Français`), `pt` (Brazilian Portuguese → `Português`). For anything
else, stop and tell the user.

## Step 2: Prepare (deterministic)

```bash
$PY $S/prepare.py <input-file> --lang <code>
```

The script:
- checks the deck and note type
- finds lines already in the deck
- runs a health check on each dictionary
- scrapes every line and classifies it:
  - **word**: a dictionary returned a matching headword (this includes set
    expressions like `echar a perder`)
  - **phrase**: no dictionary had it
- adds Tatoeba sentences when dictionaries give fewer than 2
- decides which noun meanings get a picture (WordNet)

Exit codes:
- **2 (duplicates):** the script lists lines already in the deck, with a preview
  of each existing card. **Ask the user** what to do for each line:
  - `skip`
  - `update`: replace the existing note's fields
  - `add`: add a second note anyway

  The user may give one answer for all of them. Write the answers as
  `{"<line>": "skip|update|add"}` to `output/anki-cards/<stem>/decisions.json`
  and rerun with `--decisions output/anki-cards/<stem>/decisions.json`.
- **3 (blocked):** some lines couldn't get enough content because a site is
  rate-limiting or unreachable. If one source blocks, the script drops it for
  the rest of the run and carries on with the others (marked `⚠ … continuing
  without it`). A line fails only if what's left can't make a decent card: a
  word with no translated sense, or a line no headword dictionary answered, so
  word vs phrase can't be decided. The script lists the failed lines and the
  blocked sources. Tell the user. Don't work around it. Rerun later, and only
  those lines are retried.
- **4 (unhealthy):** a source returned nothing for a known-good word, so its
  scraper is probably broken by a site change. Tell the user and offer to fix
  the scraper in `scripts/scrapers/`. Use `--skip-health` only if the user says
  to.

## Step 3: AI tasks (the only token-heavy step)

Read `output/anki-cards/<stem>/ai_tasks.json`:

```json
{"language": "español",
 "phrases":   ["line", ...],
 "compare":   [{"line": "reír vs reírse", "terms": ["reír", "reírse"]}, ...],
 "sentences": [{"word": "...", "gloss": "English meaning(s)", "need": 2}, ...],
 "images":    [{"word": "...", "term": "English noun"}, ...],
 "notes":     {"line": "user's note on the meaning", ...}}
```

Write `output/anki-cards/<stem>/ai_results.json` in **one** Write call:

```json
{"phrases":   {"<line>": {"explanation": "...", "examples": ["s1", "s2", "s3", "s4", "s5"]}},
 "compare":   {"<line>": {"explanation": "...", "examples": ["s1", "s2", "s3", "s4", "s5", "s6"]}},
 "sentences": {"<word>": ["s1", "s2"]},
 "images":    {"<word>|<term>": true}}
```

**No English in examples, ever.** Every example sentence, yours or scraped, must
be entirely in the target language: no English sentences, translations, glosses
or quoted English phrases. The scripts drop scraped sentences that contain
English (WordReference sometimes puts the English side in the wrong column), and
`build.py` exits 1 and lists any sentence of yours that fails. Rewrite those; never
work around the check.

**phrases.** For each phrase, write an explanation **entirely in the target
language** (no English) covering:
1. meaning
2. register (formal / informal / colloquial / vulgar…)
3. frequency
4. specific regional use (e.g. "Usado principalmente no Brasil, especialmente
   no Sudeste")
5. connotation or cultural note

Then write 5 natural, varied example sentences in the target language. If you
are not confident about a phrase (obscure slang, an unclear regional
expression), WebSearch it first, e.g. `"{phrase}" español significado uso`. If
it is still unknown, write a short warning in the target language as the
explanation, e.g. `⚠️ Expresión no encontrada…`, with `"examples": []`.

**compare.** For each comparison, write an explanation **entirely in the target
language** that makes the difference usable. Start with a short meaning of each
term, then cover:
1. the rule or test for choosing one or the other (grammar, what each modifies
   or goes with)
2. any difference in register or region
3. the typical learner mistake, if there is one

Keep it tight. Use `\n` line breaks with one line per term or point, not one
long paragraph. Then write 6 example sentences in the target language that cover
every term, with at least 2 each, ideally as minimal pairs that show the
contrast. Don't label them in English.

**sentences.** For each word, write `need` natural sentences in the target
language that use the word in the meaning(s) given in `gloss`.

**images.** `true` only if a picture of the English `term` would clearly help
remember the word (a concrete, picturable thing). Otherwise `false`.

**notes.** A note is the user's own word on what the line means. Follow it:
explain and write sentences for that meaning. Don't mark it with a ⚠️ warning
because dictionaries or a search don't confirm it. Never quote the note
verbatim on the card. Use it as a guide and write the explanation in your own
words.

Keep it compact: no commentary, and don't echo the tasks back.

## Step 4: Build (deterministic)

```bash
$PY $S/build.py <input-file>
```

The script:
- fetches audio: Forvo first, but **only** a recording in the right language and
  accent (see "Audio rule"); otherwise AI audio (Piper, then macOS `say`). A
  `pron_…` clip already in Anki's media is reused
- fetches Wikimedia pictures, one per concrete meaning, up to 3. It first
  tries the target-language Wikipedia article for the word itself (es
  `Pantorrilla` can only be the leg, unlike English "calf"), but uses it only
  when that article's English counterpart matches the meaning ("Calf (leg)" ~
  "calf"). Otherwise it searches by the English term. A redirect to another
  topic or a disambiguation page never gets used.
- renders the cards
- writes `cards.json` and `preview.html`

**Audio rule (every language).** A Forvo page mixes all languages and accents
that share a spelling: `jaula` has Spanish and Portuguese recordings. Use a
Forvo clip only if it is filed under one of the language's `forvo_regions` in
`scripts/common.py`:

| Language | Accepted Forvo sections |
|---|---|
| `pt` | `pt_br` (Brazilian only, never Portugal or "other") |
| `es` | `es_latam`, then `es_es` |
| `fr` | `fr` |

Forvo is searched without punctuation. For phrases it is then retried without
accents (`¿qué más pues?` is filed as `que mas pues`). Single words keep their
accents, and `ñ` is never changed, because that would be a different word.

If none of them has a recording, generate the audio with AI in that language's
voice. Never fall back to another section, and never reuse older
`pronunciation_…` clips from Anki's media: they predate this rule and may be in
the wrong language.

Card layout:
- **Front:** the word or phrase
- **Back:** dictionary meanings with translations, Linguee line, pictures,
  audio, definitions in the target language, expressions, source links
- **Examples:** sentences in the target language only, **never any English**

Exit code 3 means Forvo or Wikimedia is rate-limiting. Progress is saved; tell
the user and stop. **Never** switch to TTS just because Forvo is blocking.

## Step 5: Preview → user approval

1. Open the preview: `open output/anki-cards/<stem>/preview.html`
2. Give a short summary from the build output: word and phrase counts, audio
   sources, pictures, and any `! no picture` warnings.
3. Ask the user to approve, or to point out fixes.

Fixes go in `ai_results.json`, followed by a rebuild of only those lines:
- **Picture:** set `"<word>|<term>"` to `false` (remove it), a different search
  term (`"modelling clay"`), or a direct image URL.
- **Phrase text or sentences:** edit the entry.

Then rebuild:

```bash
$PY $S/build.py <input-file> --rebuild "<line>" [--rebuild "<line2>"]
```

## Step 6: Push (only after the user approves)

```bash
$PY $S/push.py <input-file>
```

The script:
- uploads media
- adds notes to the deck with the `anki-cards` tag
- updates notes for lines the user marked `update`; the old fields go to
  `push_log.jsonl` so the change can be undone

It is idempotent. Report the counts.

## Notes

- The scrapers in `scripts/scrapers/` are copied from
  [anki-lingo](https://github.com/TBarmak/anki-lingo). `http_client.fetch` is
  changed to raise `SourceBlocked` on 403/429/503 or a network error, so a run
  stops instead of quietly producing thin cards.
- The Piper voices come from the local `ai-language-tutor` checkout. Override
  the location with the `PIPER_PYTHON` and `PIPER_VOICES` env vars.
- To add a language, add an entry to `LANGS` in `scripts/common.py`: deck, note
  type, Tatoeba code, Forvo regions (only sections in that language and the
  wanted accent), voices, sources and a health-check word.
