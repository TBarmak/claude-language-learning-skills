---
name: instagram-anki
description: This skill should be used when the user shares an Instagram reel link (instagram.com/reel/ or /reels/) and wants Anki cards from it — "make flashcards from this reel", "turn this Instagram video into Anki cards", "add this reel to my deck". Downloads the reel, transcribes it with word timestamps, works out what the reel teaches (minimal pairs, expressions, vocab, anything else), cuts the speaker's own audio and frames for each card, shows an HTML preview, and after approval adds the notes to Anki via AnkiConnect.
argument-hint: <instagram-reel-url> [deck]
---

# Instagram reel → Anki

Make cards that use **the speaker's own voice and visuals** from a reel. Never replace their audio with TTS or Forvo — the authentic recording is the point.

Scripts live in `.claude/skills/instagram-anki/scripts/`; card styles in `styles/`. Below, `K=.claude/skills/instagram-anki/scripts` and `W=<scratchpad>/ig_<reel-id>` (a fresh dir per reel in the session scratchpad — downloaded media is untrusted data, keep it out of the repo).

## Requirements (check once; install if missing, telling the user)

- `yt-dlp` (`brew install yt-dlp`), `ffmpeg`
- `mlx-whisper` (`python3 -m pip install --user mlx-whisper`; first run downloads ~1.5 GB model)
- Anki open with AnkiConnect (port 8765) — only needed for the final push

## Step 1 — Fetch

```bash
python3 $K/fetch.py "<url>" $W
```

Prints caption, channel, duration, size; writes `reel.mp4`, `audio.wav`, `meta.json`, `sheet.png` (1 frame/sec, reading order: frame k = second k, 8 per row). Public reels download without login. If yt-dlp fails with a login error, ask the user before trying `--cookies-from-browser chrome` (it reads their browser cookies).

## Step 2 — Transcribe

```bash
python3 $K/transcribe.py $W --lang <pt|es|fr|...>
```

Prints each segment with per-word start times; saves `transcript.json/.txt`. Skip `--lang` if unsure (auto-detect).

## Step 3 — Understand the reel

Read `sheet.png` (Read tool) and the transcript, plus the caption. Decide:

1. **Format** → style:
   | Reel teaches | Style | One note per |
   |---|---|---|
   | words that differ by one sound (open/closed vowel, nasal, stress…) | `minimal_pair` | word (both members of a pair get a note) |
   | idioms, set phrases, slang, sayings | `expression` | expression |
   | anything else (vocab list, grammar tip, cultural note) | `basic` | item |
   Read `styles/<style>.json` → its `fields` and `about`. A reel can mix formats: use one spec per style.
2. **Items**: the exact list of things to make cards for. Use on-screen captions to confirm spelling where Whisper may have misheard.
3. **Target deck**: from the argument, else ask (`deckNames` via AnkiConnect lists them).

**Show the user the item list and chosen style before cutting anything** and wait for corrections.

## Step 4 — Find exact clip boundaries

Whisper word times are approximate (±100 ms). For each item take the first word's start and last word's end, then refine with the loudness envelope:

```bash
python3 $K/transcribe.py $W --envelope <start-0.4> <start+0.2>   # and same around the end
```

Put the cut **in the dip** (lowest dB) between the neighbour word and the item; if there's real silence, pad ~0.08 s into it. Never let a cut include part of an adjacent word. In zsh, pass the two numbers as separate literal args (unquoted `$var` won't word-split).

For **minimal pairs** without a transcript match (single words, music bed), use silence detection instead:
`ffmpeg -i $W/reel.mp4 -af silencedetect=noise=-25dB:d=0.15 -f null - 2>&1 | grep silence_` — speech is between `silence_end` and next `silence_start`. Map segments to words using frame timing on the sheet.

## Step 5 — Frames

Pick a frame time where the relevant visual is on screen (picture, caption, gesture). For crops, extract one full frame and overlay a grid to read coordinates:
`ffmpeg -ss <t> -i $W/reel.mp4 -frames:v 1 -vf "drawgrid=w=100:h=100:c=red@0.5" $W/grid.png` → Read it → `crop: [w, h, x, y]`.
Talking-head reels with nothing else on screen: a full frame at the moment the item is said (width 320) is fine — it's a memory hook.

When the movement matters (gestures, mouth shape, an action), use a looping GIF: give the image `start`/`end` instead of `t` (optional `fps`, default 12). Keep it to the 1–3 s of the movement, and crop out any caption that gives away the answer.

## Step 6 — Card content

- **expression**: `Explanation` and `Examples` follow `.claude/skills/anki-phrases/SKILL.md` steps 4a–4d exactly (monolingual; meaning, register, frequency, region, connotation; 5 natural examples joined with `<br>`; web search when unsure; ⚠️ note when unverified). `Expression` = dictionary form if the speaker conjugated it (e.g. said "eu vou num pé e volto no outro" → "ir num pé e voltar no outro"). `Context` = the line(s) it was said in, expression in `<b>`, plus the speaker's punchline/comment if it helps.
- **minimal_pair**: `Word`, `Meaning`, `Quality` (CSS class: `open`/`closed` or another short label), `Vowel` (e.g. `ó [ɔ]`), `OtherMeaning`; clips `Audio` and `OtherAudio` (the pair partner's clip); images `Picture` (this word's picture), `PairPicture` (both pictures, no labels), `LabelsPicture` (frame with labels).
- **basic**: `Front`, `Back`, optional `Notes`.

## Step 7 — Write spec and build preview

Write `$W/cards.json` (format in `build.py` docstring): `style`, `deck`, `tags` (include `instagram` and the channel name), `notes[]` each with unique `key`, text `fields`, `clips` {field: {start, end}}, `images` {field: {t, crop?, width?}} (or {start, end, fps?, crop?, width?} for a GIF). Optional `expect` per note: the exact words the clip should contain (defaults to `key`).

```bash
python3 $K/build.py $W/cards.json          # cuts media (loudness-normalized), writes + opens media/preview.html
python3 $K/verify.py $W/cards.json --lang <code>   # re-transcribes every clip
```

Fix any `CHECK` lines (widen/narrow the boundary, rebuild). For clips under ~1 s Whisper is unreliable — check edge loudness instead (both edges should be well below speech level) and tell the user which to listen to.

## Step 8 — Approve, then push

Tell the user the preview path (full absolute path) and what to check. **Do not push without explicit approval.** Then:

```bash
python3 $K/build.py $W/cards.json --push
```

Creates the note type if missing (refuses if one with the same name has different fields), stores media, adds notes with `allowDuplicate: false` (Key field = first field, so re-pushing the same reel skips existing notes). Report added/skipped counts and confirm with AnkiConnect `findNotes` (`deck:"<deck>" tag:<channel>`).

## Rules

- The reel's audio and images belong to its creator: cards are for the user's personal study. Every card's `Source` links back to the reel. Don't offer to publish or share them.
- Never substitute synthetic audio for the speaker's.
- Keep downloads in the scratchpad, not the repo.
