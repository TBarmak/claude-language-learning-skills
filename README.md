# Claude Language Learning Skills

[Claude Code](https://claude.com/claude-code) skills for building Anki flashcards. `anki-phrases` turns a plain text list of foreign expressions into an Anki-importable CSV; `anki-cards` (below) takes a mixed list of words and phrases and creates finished notes directly in Anki.

Cards are **monolingual**: every field is written in the target language, with no English. The goal is to stop translating in your head and start defining in the language you are learning.

For each expression, `anki-phrases` writes an explanation covering meaning, register, frequency, regional specificity, and connotation, plus five natural example sentences. Dictionaries rarely tell you that a phrase is common in São Paulo but confusing in Lisbon, which is exactly why this exists.

No scrapers, no backend, no API keys. One markdown file.

## Install

Copy the skill into a project, or into `~/.claude/skills/` to make it available everywhere:

```bash
git clone https://github.com/TBarmak/claude-language-learning-skills.git
cp -r claude-language-learning-skills/.claude/skills/* ~/.claude/skills/
```

## Use

```
/anki-phrases my_expressions.txt
```

Input is a plain text file, one expression per line. Blank lines and lines starting with `#` are ignored:

```
fazer vista grossa
dar uma mãozinha
# ainda não tenho certeza desta
chutar o balde
```

The language is detected from the list itself and printed back so you can confirm it. Output lands in `output/`.

## Output

Pipe-separated, no header row. Import into Anki with the field separator set to Pipe and "Allow HTML in fields" turned on.

```
fazer vista grossa|Fingir não ver algo, geralmente uma situação inconveniente ou ilegal. Registro informal. Expressão muito comum no Brasil, usada em todo o país.|O chefe fez vista grossa quando viu o funcionário chegar atrasado.<br>Ela fez vista grossa para os erros do irmão.<br>Às vezes é melhor fazer vista grossa do que criar confusão.
```

Columns: expression, explanation, examples. Example sentences are joined with `<br>` so they land in one field and render on one card.

## Design notes

A few things this skill does that are worth stealing for other generation skills:

- **Confidence gating.** The model assesses whether it actually knows an expression before writing about it. Low confidence triggers a web search in the target language first.
- **Fail loudly.** If an expression cannot be verified even after searching, the card is still written, carrying a visible warning instead of being silently dropped. A missing card you do not know about is worse than a card that admits it is unsure.
- **Self-validating output.** The format is fragile (a stray `|` shifts every column), so the skill checks its own rows against an explicit invariant before writing: exactly two pipes and four `<br>` per row.
- **Incremental visibility.** Expressions are processed one at a time with progress printed as it goes, so a long run can be watched and interrupted rather than blocking silently.
- **Nothing to approve.** The whole allowlist is three rules: `Bash(date:*)`, `WebSearch`, and `Write(output/**)`. Writing goes through the Write tool rather than shell redirection specifically so a long run does not stop to ask permission on every expression.

## anki-cards: words and phrases straight into Anki

```
/anki-cards my_list.txt es
```

`anki-cards` takes one file mixing words and phrases (Spanish, French or Brazilian Portuguese) and creates the notes directly in your Anki deck through [AnkiConnect](https://ankiweb.net/shared/info/2055492159). Python does most of the work; Claude only writes what needs judgment.

- **Word or phrase is decided by the dictionaries.** A line counts as a word if a dictionary has an entry for it (set expressions like `echar a perder` included). Words are scraped from WordReference, SpanishDict, Larousse, Michaelis, Semanticar and Linguee, using scrapers copied from Anki Lingo. Lines no dictionary has get the `anki-phrases` treatment: a monolingual explanation plus five example sentences.
- **Thin entries get topped up.** Words with fewer than two example sentences get more from [Tatoeba](https://tatoeba.org), and Claude writes the rest.
- **Audio** comes from Forvo, but only recordings in the right language and accent (Brazilian for Portuguese), with Piper/`say` TTS for everything else. If Forvo starts blocking, the run stops instead of quietly switching to AI audio.
- **Pictures for concrete nouns.** WordNet decides which nouns are picturable, Claude decides the borderline ones, and Wikimedia supplies one picture per meaning (up to three).
- **Preview first.** `preview.html` shows every card before anything is written to Anki. Duplicates already in the deck are raised for you to skip, update or add.
- **Resumable.** Each step caches its results, so a run interrupted by a rate limit picks up where it left off.

Setup: `.claude/skills/anki-cards/scripts/setup.sh` (needs `ffmpeg`, plus Anki open with AnkiConnect).

## Related

[Anki Lingo](https://github.com/TBarmak/anki-lingo) is the web app version of the same idea: React and Flask, with real scrapers instead of a model. Live at [anki.taylorbarmak.com](https://anki.taylorbarmak.com).
